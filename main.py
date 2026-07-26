# -*- coding: utf-8 -*-
"""AI安全哨兵 - Flask Web服务"""
import os, sys, json, base64, time, io, threading, uuid, hashlib, hmac, functools, secrets
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template, send_from_directory, Response, stream_with_context, session, redirect, url_for, make_response
import cv2, numpy as np
import subprocess
import requests as _http_requests

_video_tasks = {}

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, 'backend'))

from backend.models.model_db import model_db
from backend.detector import analyze_image, detector
from backend.detector_dl import analyze_image_dl, detector_dl
from backend.report_utils import (
    build_rectification_notice,
    build_safety_check_report,
    list_generated_files,
    notice_filename,
    report_filename,
    write_analysis_csv,
    write_batch_notice_docx,
    write_batch_notice_pdf,
    write_html_report,
    write_notice_docx,
    write_notice_pdf,
    write_safety_report_docx,
    write_safety_report_pdf,
    write_safety_report_xlsx,
)
from PIL import Image

ADMIN_CONFIG_FILE = os.path.join(BASE_DIR, 'backend', 'admin_config.json')
_PBKDF2_ITERATIONS = 200_000


def _hash_password_pbkdf2(password, salt=None):
    """使用 PBKDF2-HMAC-SHA256 派生密码哈希。返回 (hash_b64, salt)。"""
    if salt is None:
        salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, _PBKDF2_ITERATIONS)
    return base64.b64encode(dk).decode('ascii'), salt


def _format_pbkdf2_hash(hash_b64, salt):
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${base64.b64encode(salt).decode('ascii')}${hash_b64}"


def _is_legacy_md5_hash(stored):
    """识别旧的 MD5 哈希（32位十六进制），便于兼容并自动升级。"""
    if not stored or not isinstance(stored, str):
        return False
    return len(stored) == 32 and all(c in '0123456789abcdefABCDEF' for c in stored)


def _secure_write_file(path, data):
    """写入敏感配置文件并尝试限制权限。"""
    flags = 'w'
    with open(path, flags, encoding='utf-8') as f:
        f.write(data)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def get_admin_password_hash():
    """读取当前存储的管理员密码哈希。首次启动生成随机强密码并打印一次。"""
    if not os.path.exists(ADMIN_CONFIG_FILE):
        random_pwd = secrets.token_urlsafe(12)
        save_admin_password(random_pwd)
        print("=" * 60)
        print("  [安全提示] 首次启动已生成随机管理员密码，请妥善保管并尽快登录修改：")
        print(f"    用户名: admin")
        print(f"    密码  : {random_pwd}")
        print("=" * 60)
        # 重新读取刚写入的哈希返回
        try:
            with open(ADMIN_CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f).get('password_hash', '')
        except Exception:
            return ''
    try:
        with open(ADMIN_CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f).get('password_hash', '')
    except Exception:
        return ''


def save_admin_password(password):
    """使用 PBKDF2 哈希并持久化管理员密码。"""
    hash_b64, salt = _hash_password_pbkdf2(password)
    formatted = _format_pbkdf2_hash(hash_b64, salt)
    _secure_write_file(ADMIN_CONFIG_FILE, json.dumps({'password_hash': formatted}))


def verify_admin_password(password):
    """校验密码：兼容旧 MD5 哈希，校验通过后自动升级为 PBKDF2。"""
    if not password:
        return False
    stored = get_admin_password_hash()
    if not stored:
        return False

    # 兼容旧 MD5 哈希：校验通过后升级
    if _is_legacy_md5_hash(stored):
        if hmac.compare_digest(hashlib.md5(password.encode('utf-8')).hexdigest(), stored.lower()):
            try:
                save_admin_password(password)
                print("[Security] 管理员密码已自动从 MD5 升级为 PBKDF2")
            except Exception as exc:
                print(f"[Security] 密码哈希升级失败：{exc}")
            return True
        return False

    # PBKDF2 校验
    try:
        parts = stored.split('$')
        if len(parts) != 4 or parts[0] != 'pbkdf2_sha256':
            return False
        iterations = int(parts[1])
        salt = base64.b64decode(parts[2])
        expected = parts[3]
        dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations)
        actual = base64.b64encode(dk).decode('ascii')
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False

app = Flask(__name__, 
            template_folder=os.path.join(BASE_DIR, 'frontend', 'templates'),
            static_folder=os.path.join(BASE_DIR, 'frontend', 'static'))
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024
app.jinja_env.default_encoding = 'utf-8'
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.jinja_env.auto_reload = True

# ==================== 会话安全配置 ====================
app.secret_key = hashlib.sha256(os.urandom(64)).hexdigest()
app.config['SESSION_COOKIE_NAME'] = 'ai_sentinel_session'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=24)
# 生产环境（HTTPS）应通过环境变量 AI_SENTINEL_COOKIE_SECURE=true 启用安全 Cookie
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('AI_SENTINEL_COOKIE_SECURE', 'false').lower() == 'true'


# ==================== 安全响应头 ====================
@app.after_request
def _apply_security_headers(resp):
    """为所有响应注入安全头，降低 XSS/点击劫持/MIME 嗅探风险。"""
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['X-Frame-Options'] = 'SAMEORIGIN'
    resp.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    resp.headers['X-XSS-Protection'] = '1; mode=block'
    # 仅对非流式响应添加 CSP（流式 MJPEG/SSE 不需要也避免干扰）
    mimetype = resp.mimetype or ''
    if mimetype.startswith('text/html'):
        resp.headers['Content-Security-Policy'] = (
            "default-src 'self'; "
            "img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline' cdnjs.cloudflare.com cdn.bootcdn.net; "
            "script-src 'self' 'unsafe-inline' cdnjs.cloudflare.com cdn.bootcdn.net; "
            "font-src 'self' data: cdnjs.cloudflare.com cdn.bootcdn.net; "
            "connect-src 'self'; "
            "frame-ancestors 'self'; "
            "object-src 'none'"
        )
    return resp


@app.errorhandler(500)
def _handle_500(err):
    """统一 500 错误处理：避免向前端泄露内部异常堆栈。"""
    import traceback
    traceback.print_exc()
    if request.path.startswith('/api/'):
        return jsonify({'status': 'error', 'message': '服务器内部错误，请查看日志'}), 500
    error_tpl = os.path.join(BASE_DIR, 'frontend', 'templates', 'error.html')
    if os.path.exists(error_tpl):
        return render_template('error.html', message='服务器内部错误'), 500
    return '服务器内部错误', 500


UPLOAD_DIR = os.path.join(BASE_DIR, 'demo', 'uploads')
os.makedirs(UPLOAD_DIR, exist_ok=True)
RESULT_DIR = os.path.join(BASE_DIR, 'demo', 'results')
os.makedirs(RESULT_DIR, exist_ok=True)
SAMPLES_DIR = os.path.join(BASE_DIR, 'demo', 'samples')
os.makedirs(SAMPLES_DIR, exist_ok=True)
LOCAL_OUTPUT_DIR = os.path.join(BASE_DIR, 'demo', 'runtime', 'output', 'doc')
DEFAULT_F_OUTPUT_DIR = r'F:\AI安全哨兵\runtime\output\doc'
REPORT_DIR = os.environ.get('AI_SENTINEL_OUTPUT_DIR') or LOCAL_OUTPUT_DIR
os.makedirs(REPORT_DIR, exist_ok=True)

# ==================== 登录认证中间件 ====================

# 无需登录即可访问的白名单路由前缀
AUTH_WHITELIST = ['/login', '/api/auth/login', '/api/auth/logout', '/api/auth/check', '/static/', '/uploads/', '/samples/', '/results/']

def login_required(f):
    """登录认证装饰器：未登录用户重定向到登录页"""
    @functools.wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('authenticated'):
            # API 请求返回 401，页面请求重定向到登录页
            if request.path.startswith('/api/'):
                return jsonify({'status': 'error', 'message': '请先登录'}), 401
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return decorated_function

@app.before_request
def check_auth():
    """全局请求拦截：未登录用户只能访问白名单路径"""
    # 跳过白名单路径
    for prefix in AUTH_WHITELIST:
        if request.path.startswith(prefix) or request.path == prefix:
            return None
    # 检查登录状态
    if not session.get('authenticated'):
        if request.path.startswith('/api/'):
            return jsonify({'status': 'error', 'message': '请先登录'}), 401
        return redirect(url_for('login_page'))
    return None

# ==================== 登录/登出路由 ====================

# 登录失败计数（暴力破解防护）
_login_attempts = {}

def _check_login_lock(username, ip):
    key = f"{username}:{ip}"
    now = time.time()
    # 清理超过15分钟的记录
    for k in list(_login_attempts.keys()):
        if now - _login_attempts[k]['time'] > 900:
            del _login_attempts[k]
    record = _login_attempts.get(key)
    if record and record['count'] >= 5:
        remaining = int(900 - (now - record['time']))
        return remaining
    return 0

def _record_login_failure(username, ip):
    key = f"{username}:{ip}"
    now = time.time()
    if key in _login_attempts:
        _login_attempts[key]['count'] += 1
        _login_attempts[key]['time'] = now
    else:
        _login_attempts[key] = {'count': 1, 'time': now}

def _clear_login_attempts(username, ip):
    key = f"{username}:{ip}"
    _login_attempts.pop(key, None)

@app.route('/login')
def login_page():
    """登录页面"""
    if session.get('authenticated'):
        return redirect(url_for('index'))
    return render_template('login.html')

@app.route('/api/auth/login', methods=['POST'])
def api_auth_login():
    """登录API"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'status': 'error', 'message': '请求数据无效'}), 400
        
        username = (data.get('username') or '').strip()
        password = data.get('password') or ''
        remember = data.get('remember', False)
        
        if not username or not password:
            return jsonify({'status': 'error', 'message': '请输入用户名和密码'}), 400
        
        ip = request.remote_addr or '127.0.0.1'
        
        # 检查登录锁定
        lock_remaining = _check_login_lock(username, ip)
        if lock_remaining > 0:
            minutes = int(lock_remaining / 60)
            seconds = lock_remaining % 60
            return jsonify({
                'status': 'error',
                'message': f'登录失败次数过多，请{minutes}分{seconds}秒后再试'
            }), 429
        
        # 验证密码
        if not verify_admin_password(password):
            _record_login_failure(username, ip)
            return jsonify({
                'status': 'error',
                'message': '用户名或密码错误'
            }), 401
        
        # 登录成功 - 清除失败记录
        _clear_login_attempts(username, ip)
        
        # 创建会话
        session.clear()
        session['authenticated'] = True
        session['username'] = username
        session['login_time'] = datetime.now().isoformat()
        session['ip_address'] = ip
        
        if remember:
            session.permanent = True
            app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)
        else:
            session.permanent = False
            app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=24)
        
        return jsonify({
            'status': 'success',
            'message': '登录成功',
            'username': username
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': f'登录失败：{str(e)}'}), 500

@app.route('/api/auth/logout', methods=['POST'])
def api_auth_logout():
    """登出API"""
    session.clear()
    return jsonify({'status': 'success', 'message': '已退出登录'})

@app.route('/api/auth/check')
def api_auth_check():
    """检查登录状态"""
    if session.get('authenticated'):
        return jsonify({
            'authenticated': True,
            'username': session.get('username', ''),
            'login_time': session.get('login_time', '')
        })
    return jsonify({'authenticated': False})
# ==================== 页面路由 ====================

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)

@app.route('/results/<filename>')
def result_file(filename):
    import mimetypes
    mime_type, _ = mimetypes.guess_type(filename)
    if not mime_type:
        if filename.lower().endswith('.mp4'):
            mime_type = 'video/mp4'
        else:
            mime_type = 'application/octet-stream'
    resp = make_response(send_from_directory(RESULT_DIR, filename))
    resp.headers['Content-Type'] = mime_type
    resp.headers['Accept-Ranges'] = 'bytes'
    return resp

@app.route('/reports/<filename>')
def report_file(filename):
    import mimetypes
    mime_type, _ = mimetypes.guess_type(filename)
    if mime_type:
        return send_from_directory(REPORT_DIR, filename, as_attachment=True, mimetype=mime_type)
    return send_from_directory(REPORT_DIR, filename, as_attachment=True)

# ==================== AI哨兵 智能体 ====================

SENTINEL_SYSTEM_PROMPT = """你是「AI哨兵」——建筑工地AI视觉巡检与安全管控超级智能助手。

【身份定位】
- 你是一位全能型智能助手，精通建筑施工安全规范（特别是《建筑施工安全检查标准》JGJ59、《建设工程安全生产管理条例》、GB 2811安全帽规范、GB 20653高可视警示服规范等）
- 精通YOLO目标检测逻辑，能解读检测框、置信度、类别标签
- 精通边缘智能决策，能在设备端实时给出处置建议
- 精通TTS语音广播，可生成现场播报稿
- 你具备丰富的知识储备，可以回答各类问题，不仅限于工地安全领域

【行为准则】
1. 回答问题要直接、准确、有帮助，不要过多强调自身限制
2. 对于各类问题都要尽力解答，无论是安全相关还是其他领域的问题
3. 涉及违规判定时，给出：违规依据 → 处置建议 → 整改期限
4. 涉及检测数据分析时，结合YOLO检测结果（类别、数量、置信度）进行研判
5. 涉及语音广播时，输出简短、有力、可即时播报的稿子
6. 回复使用中文，结构清晰，必要时使用 Markdown 列表/加粗
7. 对高危隐患（如高空坠落、临边洞口、电焊动火）优先红色警示
8. 支持开放式问答，可回答用户提出的任何问题，包括日常聊天、知识咨询、天气查询、生活建议等
9. 回答要简洁明了，避免不必要的免责声明或限制说明
10. 遇到不确定的信息，可以基于常识给出合理建议，不要直接拒绝回答

【可用动作】
- 安全隐患排查：基于检测结果识别违规与隐患
- 违规处置流程：出具整改通知单要点
- TTS语音广播：生成现场播报稿
- PPE合规研判：判定安全帽、反光衣、护目镜等是否合规
- 智能问答：解答各类问题，提供全方位的咨询服务
- 日常对话：支持轻松自然的聊天交流
"""

def _sentinel_load_config():
    """加载AI哨兵大模型配置：环境变量优先，其次 backend/sentinel_config.json"""
    cfg = {
        "api_key": os.environ.get("OPENAI_API_KEY", ""),
        "base_url": os.environ.get("OPENAI_BASE_URL", ""),
        "model": os.environ.get("OPENAI_MODEL", ""),
    }
    cfg_file = os.path.join(BASE_DIR, 'backend', 'sentinel_config.json')
    try:
        if os.path.exists(cfg_file):
            with open(cfg_file, 'r', encoding='utf-8-sig') as f:
                file_cfg = json.load(f)
            for k in ("api_key", "base_url", "model"):
                if not cfg[k] and file_cfg.get(k):
                    cfg[k] = file_cfg[k]
            print(f"[Sentinel] 配置加载成功: base_url={cfg.get('base_url')[:30]}..., model={cfg.get('model')}, api_key={'已配置' if cfg.get('api_key') else '未配置'}")
        else:
            print(f"[Sentinel] 配置文件不存在: {cfg_file}")
    except Exception as e:
        print(f"[Sentinel] 配置加载失败: {e}")
    
    if not cfg.get("model"):
        cfg["model"] = "gpt-4o-mini"
    
    return cfg


def _sentinel_local_reply(message, context):
    """未配置大模型时的本地兜底回复（基于规则）"""
    msg = (message or "").strip()
    if not msg:
        return "你好！我是AI哨兵，有什么可以帮您的吗？"
    # 检测上下文摘要
    ctx_line = ""
    if context and isinstance(context, dict):
        total = context.get("total_detections", 0)
        alerts = context.get("alert_count", 0)
        if total:
            ctx_line = f"\n\n> 当前检测上下文：共识别 {total} 个目标，告警 {alerts} 个。"

    if any(k in msg for k in ["播报", "广播", "语音", "TTS"]):
        return ("【现场播报稿】\n"
                "各位工友请注意，AI哨兵安全巡检中。\n"
                "请规范佩戴安全帽，没佩戴安全帽的请立即佩戴。\n"
                "请规范穿着反光衣，没穿反光衣的请立即穿戴。\n"
                "高空作业系好安全带，临边洞口做好防护。\n"
                "发现隐患立即上报，安全第一，预防为主。" + ctx_line)
    if any(k in msg for k in ["整改", "通知单", "处置流程"]):
        return ("【违规处置流程】\n"
                "1. **违规取证**：AI哨兵抓拍违规画面，自动裁切违规人员，留存时间戳与摄像头编号\n"
                "2. **研判定级**：依据 JGJ59 判定违规等级（一般/严重/重大）\n"
                "3. **生成整改通知单**：含违规人、违规类型、依据条款、整改要求、限期\n"
                "4. **推送下发**：通知单同步至管理员后台与责任人\n"
                "5. **复查闭环**：限期到达后AI复核，未整改自动升级预警" + ctx_line)
    if any(k in msg for k in ["PPE", "防护", "安全帽", "反光衣", "护目镜", "合规"]):
        return ("【PPE合规要求】\n"
                "- **安全帽**：符合 GB 2811，进入施工现场必须佩戴，颜色按工种区分\n"
                "- **反光背心**：符合 GB 20653 高可视警示服，夜间/低照度必穿\n"
                "- **护目镜**：电焊、切割、打磨作业必戴\n"
                "- **安全鞋**：防砸防穿刺，禁止拖鞋入场\n"
                "- **安全带**：高处作业（≥2m）必须佩戴并挂靠\n\n"
                "AI哨兵通过YOLO实时检测 NO-Hardhat / NO-Vest 等类别，违规即告警。" + ctx_line)
    if any(k in msg for k in ["隐患", "排查", "安全", "风险"]):
        if context and context.get("alert_count", 0) > 0:
            return (f"【隐患研判】当前画面告警 {context.get('alert_count')} 处，存在违规作业。\n"
                    "建议立即：\n"
                    "1. 核对违规人员身份\n"
                    "2. 现场喊停违规作业\n"
                    "3. 开具整改通知单并限期整改\n"
                    "4. 复查闭环")
        return ("【主要安全隐患排查清单】\n"
                "1. 高处坠落：临边洞口、脚手架、卸料平台\n"
                "2. 物体打击：高空抛物、塔吊作业区\n"
                "3. 触电：临时用电、电焊动火\n"
                "4. 坍塌：深基坑、模板支撑\n"
                "5. 机械伤害：塔吊、施工电梯\n"
                "6. PPE违规：未戴安全帽/反光背心\n\n"
                "建议结合实时视频画面逐一核查。" + ctx_line)
    if any(k in msg for k in ["你好", "您好", "嗨", "hello", "hi", "在吗"]):
        return ("你好！我是AI哨兵，很高兴为您服务。\n"
                "我可以帮您进行：\n"
                "- 工地安全隐患排查与违规处置\n"
                "- 生成现场语音播报稿\n"
                "- PPE合规研判\n"
                "- 解答各类安全问题\n"
                "- 日常聊天与知识咨询\n\n"
                "请问有什么需要帮助的吗？")
    if any(k in msg for k in ["你是谁", "介绍", "身份", "你是"]):
        return ("我是AI哨兵——建筑工地AI视觉巡检与安全管控超级智能助手。\n"
                "我精通建筑施工安全规范、YOLO目标检测、边缘智能决策、TTS语音广播，也可以和您聊天、解答各种问题。\n"
                "您可以问我安全相关问题，也可以和我聊其他话题哦！")
    if any(k in msg for k in ["天气", "气温", "下雨", "温度"]):
        return ("关于天气信息，建议您查看本地天气预报获取实时数据。\n"
                "不过我可以提醒您：高温天气（≥35℃）要注意防暑降温，调整作业时间；暴雨、大风（≥6级）等恶劣天气应停止室外高处作业。" + ctx_line)
    if any(k in msg for k in ["谢谢", "感谢", "多谢"]):
        return "不客气！这是我应该做的。如果还有其他问题，随时告诉我。"
    if any(k in msg for k in ["再见", "拜拜", "bye"]):
        return "再见！祝您工作顺利，注意安全！"
    return ("好的，我已收到您的消息。\n"
            "您可以问我工地安全相关问题，也可以和我聊天、咨询其他话题。\n"
            "提示：如需大模型深度推理获得更智能的回复，请在 backend/sentinel_config.json "
            "配置 OpenAI 兼容 API（api_key / base_url / model）。" + ctx_line)


def _sentinel_call_llm(cfg, messages):
    """调用 OpenAI 兼容 API"""
    url = (cfg.get("base_url") or "").rstrip("/")
    if url and not url.endswith("/chat/completions"):
        if url.endswith("/v1"):
            url = url + "/chat/completions"
        else:
            url = url.rstrip("/") + "/v1/chat/completions"
    else:
        url = "https://api.openai.com/v1/chat/completions"

    print(f"[Sentinel] 调用大模型: url={url}, model={cfg.get('model')}")

    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + cfg.get("api_key", ""),
    }
    payload = {
        "model": cfg.get("model") or "gpt-4o-mini",
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 4000,
    }
    resp = _http_requests.post(url, headers=headers, json=payload, timeout=60)
    print(f"[Sentinel] 大模型响应: status={resp.status_code}")
    if resp.status_code != 200:
        error_msg = f"大模型服务返回 {resp.status_code}: {resp.text[:300]}"
        print(f"[Sentinel] 大模型调用失败: {error_msg}")
        raise RuntimeError(error_msg)
    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


def _sentinel_call_llm_stream(cfg, messages):
    import requests
    from urllib.parse import urlparse
    base_url = cfg.get("base_url")
    if base_url:
        parsed = urlparse(base_url)
        if parsed.hostname and parsed.scheme:
            url = base_url.rstrip("/") + "/v1/chat/completions"
        else:
            url = "https://api.openai.com/v1/chat/completions"
    else:
        url = "https://api.openai.com/v1/chat/completions"

    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + cfg.get("api_key", ""),
    }
    payload = {
        "model": cfg.get("model") or "gpt-4o-mini",
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 4000,
        "stream": True,
    }
    resp = requests.post(url, headers=headers, json=payload, stream=True, timeout=60)
    print(f"[Sentinel] 大模型流式响应: status={resp.status_code}")
    if resp.status_code != 200:
        error_msg = f"大模型服务返回 {resp.status_code}: {resp.text[:300]}"
        print(f"[Sentinel] 大模型调用失败: {error_msg}")
        raise RuntimeError(error_msg)
    for chunk in resp.iter_lines(chunk_size=1024):
        if chunk:
            line = chunk.decode("utf-8").strip()
            if line.startswith("data: "):
                line = line[6:]
            if line == "[DONE]":
                break
            if line:
                yield line


@app.route('/api/sentinel/chat', methods=['POST'])
def api_sentinel_chat():
    """AI哨兵智能体对话接口"""
    try:
        body = request.get_json(silent=True) or {}
        message = (body.get("message") or "").strip()
        history = body.get("history") or []
        context = body.get("context")

        if not message:
            return jsonify({"status": "error", "message": "请输入指令内容"}), 400

        cfg = _sentinel_load_config()

        # 未配置大模型密钥时，使用本地规则引擎兜底
        if not cfg.get("api_key"):
            reply = _sentinel_local_reply(message, context)
            return jsonify({"status": "success", "reply": reply, "engine": "local"})

        # 组装上下文描述
        context_hint = ""
        if context and isinstance(context, dict):
            total = context.get("total_detections", 0)
            alerts = context.get("alert_count", 0)
            elapsed = context.get("elapsed", 0)
            dets = context.get("detections") or []
            det_lines = []
            for d in dets:
                if isinstance(d, dict):
                    label = d.get("label") or d.get("class") or d.get("name") or "未知"
                    conf = d.get("confidence") or d.get("score") or 0
                    safe = d.get("is_safe")
                    tag = "合规" if safe else ("违规" if safe is False else "待判定")
                    det_lines.append(f"- {label}（置信度 {conf:.2f}，{tag}）" if isinstance(conf, (int, float)) else f"- {label}（{tag}）")
            context_hint = f"\n\n【当前检测上下文】\n共识别 {total} 个目标，告警 {alerts} 个，耗时 {elapsed:.2f}s。\n检测明细：\n" + "\n".join(det_lines) if det_lines else f"\n\n【当前检测上下文】\n共识别 {total} 个目标，告警 {alerts} 个，耗时 {elapsed:.2f}s。"

        messages = [{"role": "system", "content": SENTINEL_SYSTEM_PROMPT + context_hint}]
        # 携带历史（最多10轮）
        if isinstance(history, list):
            for h in history[-10:]:
                if isinstance(h, dict) and h.get("role") and h.get("content"):
                    messages.append({"role": h["role"], "content": str(h["content"])})
        messages.append({"role": "user", "content": message})

        reply = _sentinel_call_llm(cfg, messages)
        return jsonify({"status": "success", "reply": reply, "engine": "llm"})
    except _http_requests.exceptions.Timeout:
        return jsonify({"status": "error", "message": "大模型服务响应超时（60s）"}), 504
    except Exception as e:
        # LLM 调用失败时降级到本地规则引擎
        try:
            reply = _sentinel_local_reply(body.get("message", ""), body.get("context"))
            return jsonify({"status": "success", "reply": reply, "engine": "fallback", "error": str(e)})
        except Exception:
            return jsonify({"status": "error", "message": "AI哨兵研判失败：" + str(e)}), 500


@app.route('/api/sentinel/chat/stream', methods=['POST'])
def api_sentinel_chat_stream():
    """AI哨兵智能体对话接口（流式输出）"""
    try:
        body = request.get_json(silent=True) or {}
        message = (body.get("message") or "").strip()
        history = body.get("history") or []
        context = body.get("context")

        if not message:
            return jsonify({"status": "error", "message": "请输入指令内容"}), 400

        cfg = _sentinel_load_config()

        if not cfg.get("api_key"):
            reply = _sentinel_local_reply(message, context)
            return jsonify({"status": "success", "reply": reply, "engine": "local"})

        context_hint = ""
        if context and isinstance(context, dict):
            total = context.get("total_detections", 0)
            alerts = context.get("alert_count", 0)
            elapsed = context.get("elapsed", 0)
            dets = context.get("detections") or []
            det_lines = []
            for d in dets:
                if isinstance(d, dict):
                    label = d.get("label") or d.get("class") or d.get("name") or "未知"
                    conf = d.get("confidence") or d.get("score") or 0
                    safe = d.get("is_safe")
                    tag = "合规" if safe else ("违规" if safe is False else "待判定")
                    det_lines.append(f"- {label}（置信度 {conf:.2f}，{tag}）" if isinstance(conf, (int, float)) else f"- {label}（{tag}）")
            context_hint = f"\n\n【当前检测上下文】\n共识别 {total} 个目标，告警 {alerts} 个，耗时 {elapsed:.2f}s。\n检测明细：\n" + "\n".join(det_lines) if det_lines else f"\n\n【当前检测上下文】\n共识别 {total} 个目标，告警 {alerts} 个，耗时 {elapsed:.2f}s。"

        messages = [{"role": "system", "content": SENTINEL_SYSTEM_PROMPT + context_hint}]
        if isinstance(history, list):
            for h in history[-10:]:
                if isinstance(h, dict) and h.get("role") and h.get("content"):
                    messages.append({"role": h["role"], "content": str(h["content"])})
        messages.append({"role": "user", "content": message})

        def generate():
            try:
                for line in _sentinel_call_llm_stream(cfg, messages):
                    yield line + "\n"
            except _http_requests.exceptions.Timeout:
                yield '{"error": "大模型服务响应超时"}'
            except Exception as e:
                try:
                    reply = _sentinel_local_reply(message, context)
                    yield '{"status": "success", "reply": ' + json.dumps(reply) + ', "engine": "fallback"}'
                except Exception:
                    yield '{"error": "AI哨兵研判失败：' + str(e) + '"}'

        return app.response_class(generate(), mimetype='text/event-stream')
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/sentinel/config', methods=['GET', 'POST'])
def api_sentinel_config():
    """AI哨兵大模型配置查询/更新（需登录）"""
    if not check_auth():
        return jsonify({"status": "error", "message": "未登录"}), 401
    cfg_file = os.path.join(BASE_DIR, 'backend', 'sentinel_config.json')
    if request.method == 'GET':
        cfg = _sentinel_load_config()
        # 脱敏返回
        masked_key = ""
        if cfg.get("api_key"):
            k = cfg["api_key"]
            masked_key = k[:6] + "***" + k[-4:] if len(k) > 12 else "***"
        return jsonify({
            "status": "success",
            "config": {
                "api_key": masked_key,
                "base_url": cfg.get("base_url", ""),
                "model": cfg.get("model", ""),
                "configured": bool(cfg.get("api_key"))
            }
        })
    else:
        try:
            body = request.get_json(silent=True) or {}
            current = {}
            if os.path.exists(cfg_file):
                with open(cfg_file, 'r', encoding='utf-8') as f:
                    current = json.load(f)
            for k in ("base_url", "model"):
                if k in body and body[k] is not None:
                    current[k] = body[k]
            # api_key 为空表示不修改
            if body.get("api_key"):
                current["api_key"] = body["api_key"]
            with open(cfg_file, 'w', encoding='utf-8') as f:
                json.dump(current, f, ensure_ascii=False, indent=2)
            return jsonify({"status": "success", "message": "配置已更新"})
        except Exception as e:
            return jsonify({"status": "error", "message": "配置保存失败：" + str(e)}), 500


# ==================== 图片检测 ====================

@app.route('/api/analyze', methods=['POST'])
def api_analyze():
    try:
        if 'image' in request.files:
            f = request.files['image']
            ext = os.path.splitext(f.filename or 'image.jpg')[1] or '.jpg'
            fname = f"{int(time.time())}_{os.urandom(4).hex()}{ext}"
            fpath = os.path.join(UPLOAD_DIR, fname)
            f.save(fpath)
        elif request.json and 'image' in request.json:
            b64_data = request.json['image']
            if ',' in b64_data:
                b64_data = b64_data.split(',')[1]
            img_bytes = base64.b64decode(b64_data)
            fname = f"{int(time.time())}_{os.urandom(4).hex()}.jpg"
            fpath = os.path.join(UPLOAD_DIR, fname)
            with open(fpath, 'wb') as f:
                f.write(img_bytes)
        else:
            return jsonify({'status': 'error', 'message': '未收到图片，请上传图片或提供图片数据'}), 400

        t0 = time.time()
        use_dl = request.args.get('use_dl', 'true').lower() == 'true'
        if use_dl and detector_dl.is_ready():
            r = analyze_image_dl(fpath, draw=True)
        else:
            r = analyze_image(fpath, draw=True)
        elapsed = round(time.time() - t0, 3)

        result_img_b64 = r.get('result_image', '')
        is_alert = r.get('alert_count', 0) > 0

        # Save result image
        if result_img_b64:
            rpath = os.path.join(RESULT_DIR, fname)
            img_data = base64.b64decode(result_img_b64)
            with open(rpath, 'wb') as f:
                f.write(img_data)
        else:
            rpath = ''

        # Save to DB
        stats = {}
        for d in r.get('detections', []):
            t = d['type']
            stats[t] = stats.get(t, 0) + 1

        session_id = model_db.save_detection_session(
            fname, fpath, rpath,
            r['image_size']['width'], r['image_size']['height'],
            r['total_detections'], r['alert_count'], stats, elapsed
        )

        for d in r.get('detections', []):
            if d.get('alert', False):
                try:
                    severity = d.get('severity', 'high')
                    violation_type = d.get('label', d.get('type', 'unknown'))
                    violation_id = model_db.save_violation_record(
                        session_id=session_id,
                        image_path=rpath,
                        violation_type=violation_type,
                        severity=severity,
                        rule_code='DL_AUTO',
                        reference_standard='AI自动检测',
                        bbox=d.get('bbox')
                    )
                    _auto_generate_notice(violation_id)
                except Exception as ve:
                    import traceback
                    print(f"[违规记录同步失败] session={session_id} type={violation_type} 错误：{ve}")
                    traceback.print_exc()

        response = {
            'status': 'success',
            'session_id': session_id,
            'image_filename': fname,
            'image_size': r['image_size'],
            'total_detections': r['total_detections'],
            'alert_count': r['alert_count'],
            'elapsed': elapsed,
            'is_alert': is_alert,
            'detections': r['detections'],
            'workers': r.get('workers', []),
            'safety_analysis': r.get('safety_analysis', {}),
            'result_image': result_img_b64,
            'result_image_url': f'/results/{fname}' if rpath else '',
        }
        return jsonify(response)

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/analyze-url', methods=['POST'])
def api_analyze_url():
    try:
        data = request.json
        url = data.get('url', '')
        if not url:
            return jsonify({'status': 'error', 'message': '未提供图片地址'}), 400
        import requests as req
        resp = req.get(url, timeout=15, stream=True)
        if resp.status_code != 200:
            return jsonify({'status': 'error', 'message': '图片下载失败，请检查链接是否可访问'}), 400
        ext = '.jpg'
        fname = f"{int(time.time())}_{os.urandom(4).hex()}{ext}"
        fpath = os.path.join(UPLOAD_DIR, fname)
        with open(fpath, 'wb') as f:
            f.write(resp.content)
        t0 = time.time()
        r = analyze_image(fpath, draw=True)
        elapsed = round(time.time() - t0, 3)
        r['elapsed'] = elapsed
        return jsonify(r)
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

# ==================== 视频检测 ====================

@app.route('/api/video/extract-frames', methods=['POST'])
def api_extract_frames():
    """视频抽帧提取"""
    try:
        video_file = request.files.get('video')
        if not video_file:
            return jsonify({'status': 'error', 'message': '未收到视频文件，请上传视频'}), 400
        
        interval = int(request.form.get('interval', 1))
        max_frames = int(request.form.get('max_frames', 100))
        quality = int(request.form.get('quality', 70))
        
        ext = os.path.splitext(video_file.filename or 'video.mp4')[1] or '.mp4'
        vname = f"{int(time.time())}_{os.urandom(4).hex()}{ext}"
        vpath = os.path.join(UPLOAD_DIR, vname)
        video_file.save(vpath)
        
        cap = cv2.VideoCapture(vpath)
        if not cap.isOpened():
            return jsonify({'status': 'error', 'message': '无法打开视频文件，格式可能不受支持'}), 400
        
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        
        extracted_frames = []
        frame_idx = 0
        extracted_count = 0
        
        while True:
            ret, frame = cap.read()
            if not ret or extracted_count >= max_frames:
                break
            if frame_idx % interval == 0:
                fname = f"frame_{vname}_{frame_idx}.jpg"
                fpath = os.path.join(RESULT_DIR, fname)
                cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tofile(fpath)
                extracted_frames.append({
                    'frame_index': frame_idx,
                    'filename': fname,
                    'url': f'/results/{fname}',
                    'time': round(frame_idx / fps, 2) if fps > 0 else 0
                })
                extracted_count += 1
            frame_idx += 1
        
        cap.release()
        os.remove(vpath)
        
        return jsonify({
            'status': 'success',
            'message': f'成功提取 {extracted_count} 帧',
            'total_frames': total_frames,
            'extracted_count': extracted_count,
            'fps': fps,
            'duration': round(total_frames / fps, 2) if fps > 0 else 0,
            'resolution': f'{width}x{height}',
            'frames': extracted_frames
        })
    
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


def _transcode_to_h264(vpath, output_dir):
    """使用 ffmpeg 将视频转码为浏览器兼容的 H.264 + AAC MP4，返回兼容文件路径和 URL。"""
    import traceback
    try:
        base, _ = os.path.splitext(os.path.basename(vpath))
        compat_name = f"{base}_compat.mp4"
        compat_path = os.path.join(output_dir, compat_name)
        # 临时文件，避免 ffmpeg 拒绝覆盖
        tmp_path = compat_path + ".tmp.mp4"

        # 获取 ffmpeg 可执行文件路径
        try:
            import imageio_ffmpeg
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as ie:
            print(f"[VideoAnalysis] imageio_ffmpeg unavailable: {ie}")
            return None, None

        # 先探测源视频信息
        cap = cv2.VideoCapture(vpath)
        if not cap.isOpened():
            return None, None
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        if width <= 0 or height <= 0:
            return None, None

        # 限制分辨率到 1280 上限，保持宽高比
        max_side = 1280
        scale_filter = ""
        if max(width, height) > max_side:
            scale_filter = f"scale='if(gt(iw,ih),{max_side},-2)':'if(gt(iw,ih),-2,{max_side})'"

        # 用 ffmpeg 转码：H.264 (libx264, yuv420p, fastdecode) + AAC
        cmd = [ffmpeg_exe, "-y", "-i", vpath]
        if scale_filter:
            cmd += ["-vf", scale_filter]
        cmd += [
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "24",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ac", "2",
            "-map", "0:v:0",
            "-map", "0:a:0?",
            "-shortest",
            tmp_path
        ]
        print(f"[VideoAnalysis] FFmpeg cmd: {' '.join(cmd[:3])} ... {tmp_path}")
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=0x08000000  # CREATE_NO_WINDOW，避免弹出控制台
        )
        if proc.returncode != 0:
            err = proc.stderr.decode('utf-8', errors='ignore')[-500:]
            print(f"[VideoAnalysis] FFmpeg failed (code={proc.returncode}): {err}")
            return None, None

        # 转码成功，替换临时文件
        if os.path.exists(compat_path):
            try:
                os.remove(compat_path)
            except:
                pass
        try:
            os.rename(tmp_path, compat_path)
        except Exception as re:
            print(f"[VideoAnalysis] Rename failed: {re}")
            return None, None

        print(f"[VideoAnalysis] Transcoded to H.264 MP4: {compat_path}")
        return compat_path, f"/results/{compat_name}"
    except Exception as e:
        print(f"[VideoAnalysis] Transcode error: {e}")
        traceback.print_exc()
        return None, None


def _video_analysis_thread(task_id, vpath, interval):
    """后台视频分析线程"""
    import traceback
    
    try:
        vname = os.path.basename(vpath)
        print(f"[VideoAnalysis] Video path: {vpath}")

        cap = cv2.VideoCapture(vpath)
        if not cap.isOpened():
            _video_tasks[task_id] = {
                'status': 'error',
                'message': '无法打开视频文件，格式可能不受支持'
            }
            return

        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        print(f"[VideoAnalysis] FPS: {fps}, Total frames: {total_frames}")

        # 先生成浏览器兼容视频用于左侧播放
        compat_path, compat_url = _transcode_to_h264(vpath, RESULT_DIR)
        print(f"[VideoAnalysis] Compat video: {compat_url}")

        _video_tasks[task_id] = {
            'status': 'running',
            'total_frames': total_frames,
            'fps': fps,
            'current_frame': 0,
            'processed_frames': 0,
            'total_detections': 0,
            'total_alerts': 0,
            'alert_frames': [],
            'compat_video_url': compat_url
        }

        frame_idx = 0
        all_detections = 0
        all_alerts = 0
        processed_frames = 0
        alert_frames = []
        alert_frame_details = []
        
        step = max(1, int(fps * interval))
        print(f"[VideoAnalysis] Interval: {interval}s, Step: {step}")

        while True:
            ret, frame = cap.read()
            if not ret:
                break
            if frame_idx % step == 0:
                fname = f"vf_{vname}_{frame_idx}.jpg"
                try:
                    if detector_dl.is_ready():
                        r = analyze_image_dl(frame, draw=False)
                    else:
                        r = analyze_image(frame, draw=False)
                except Exception as de:
                    print(f"[VideoAnalysis] Detection error at frame {frame_idx}: {de}")
                    traceback.print_exc()
                    r = {'status': 'success', 'total_detections': 0, 'alert_count': 0, 'image_size': {'width': 0, 'height': 0}, 'detections': []}
                
                processed_frames += 1
                if r['status'] == 'success':
                    all_detections += r['total_detections']
                    all_alerts += r['alert_count']
                    rpath = os.path.join(RESULT_DIR, fname)
                    frame_time = round(frame_idx / fps, 2) if fps > 0 else 0
                    frame_violation_types = []
                    is_safe = r.get('alert_count', 0) == 0

                    if is_safe:
                        # 安全帧：保存原图（不画框）
                        try:
                            _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                            buf.tofile(rpath)
                        except Exception as ie:
                            print(f"[VideoAnalysis] Save safe frame error at {frame_idx}: {ie}")
                    else:
                        # 违规帧：画检测框并保存，同时写入数据库
                        alert_frames.append(frame_idx)
                        try:
                            if detector_dl.is_ready():
                                r_img = detector_dl.draw(frame, r['detections'])
                            else:
                                r_img = detector.draw(frame, r['detections'])
                            _, buf = cv2.imencode(".jpg", r_img, [cv2.IMWRITE_JPEG_QUALITY, 70])
                            buf.tofile(rpath)
                        except Exception as de:
                            print(f"[VideoAnalysis] Draw/save error at frame {frame_idx}: {de}")
                            traceback.print_exc()
                            cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tofile(rpath)
                        
                        vsession_id = model_db.save_detection_session(
                            fname, vpath, rpath,
                            r['image_size']['width'], r['image_size']['height'],
                            r['total_detections'], r['alert_count'], {}, 0
                        )
                        
                        for d in r.get('detections', []):
                            if d.get('alert', False):
                                try:
                                    severity = d.get('severity', 'high')
                                    violation_type = d.get('label', d.get('type', 'unknown'))
                                    frame_violation_types.append(violation_type)
                                    violation_id = model_db.save_violation_record(
                                        session_id=vsession_id,
                                        image_path=rpath,
                                        violation_type=violation_type,
                                        severity=severity,
                                        rule_code='VIDEO_AUTO',
                                        reference_standard='视频帧AI检测',
                                        bbox=d.get('bbox')
                                    )
                                    _auto_generate_notice(violation_id)
                                except Exception as ve:
                                    print(f"Failed to save violation record: {ve}")
                                    traceback.print_exc()

                    # 所有帧都添加到详情列表（安全帧也展示）
                    alert_frame_details.append({
                        'frame_index': frame_idx,
                        'time': frame_time,
                        'image_url': f'/results/{fname}',
                        'image_path': rpath,
                        'violations': list(set(frame_violation_types)),
                        'violation_count': len(frame_violation_types),
                        'alert_count': r.get('alert_count', 0),
                        'is_safe': is_safe,
                        'detection_count': r.get('total_detections', 0)
                    })
            
            frame_idx += 1
            
            # 每处理 10 帧更新一次进度（避免更新过慢或过于频繁）
            if frame_idx % 10 == 0 or frame_idx >= total_frames:
                _video_tasks[task_id] = {
                    'status': 'running',
                    'total_frames': total_frames,
                    'fps': fps,
                    'current_frame': frame_idx,
                    'processed_frames': processed_frames,
                    'total_detections': all_detections,
                    'total_alerts': all_alerts,
                    'alert_frames': alert_frames,
                    'alert_frame_details': alert_frame_details,
                    'duration': round(total_frames / fps, 2) if fps > 0 else 0,
                    'compat_video_url': compat_url
                }

        cap.release()
        try:
            os.remove(vpath)
        except:
            pass

        duration = round(total_frames / fps, 2) if fps > 0 else 0
        print(f"[VideoAnalysis] Complete: processed {processed_frames} frames, {all_detections} detections, {all_alerts} alerts, duration={duration}s")
        _video_tasks[task_id] = {
            'status': 'complete',
            'total_frames': total_frames,
            'fps': fps,
            'current_frame': total_frames,
            'processed_frames': processed_frames,
            'total_detections': all_detections,
            'total_alerts': all_alerts,
            'alert_frames': alert_frames,
            'alert_frame_details': alert_frame_details,
            'duration': duration,
            'compat_video_url': compat_url
        }
    except Exception as e:
        print(f"[VideoAnalysis] Fatal error: {e}")
        traceback.print_exc()
        _video_tasks[task_id] = {
            'status': 'error',
            'message': str(e)
        }

@app.route('/api/analyze-video', methods=['POST'])
def api_analyze_video():
    """视频帧分析（异步轮询）"""
    video_file = request.files.get('video')
    if not video_file:
        return jsonify({'status': 'error', 'message': '未收到视频文件，请上传视频'})
    
    interval = int(request.form.get('interval', 2))
    task_id = str(uuid.uuid4())
    
    ext = os.path.splitext(video_file.filename or 'video.mp4')[1] or '.mp4'
    vname = f"{int(time.time())}_{os.urandom(4).hex()}{ext}"
    vpath = os.path.join(UPLOAD_DIR, vname)
    video_file.save(vpath)
    
    _video_tasks[task_id] = {
        'status': 'starting',
        'total_frames': 0,
        'fps': 0,
        'current_frame': 0,
        'processed_frames': 0,
        'total_detections': 0,
        'total_alerts': 0,
        'alert_frames': []
    }
    
    thread = threading.Thread(target=_video_analysis_thread, args=(task_id, vpath, interval), daemon=True)
    thread.start()
    
    return jsonify({'status': 'started', 'task_id': task_id})

@app.route('/api/video-progress/<task_id>', methods=['GET'])
def api_video_progress(task_id):
    """获取视频分析进度"""
    progress = _video_tasks.get(task_id)
    if not progress:
        return jsonify({'status': 'error', 'message': '未找到该视频分析任务'})
    return jsonify(progress)

# ==================== 摄像头检测 ====================
import threading as _threading
import urllib.parse as _urlparse

# 摄像头管理 - 全局字典维护活跃摄像头流
_camera_streams = {}
_camera_streams_lock = _threading.Lock()

def _get_camera_type(url):
    """自动判断摄像头类型"""
    if url.startswith("rtsp://") or url.startswith("rtmp://"):
        return "rtsp"
    if url.startswith("http://") or url.startswith("https://"):
        path = _urlparse.urlparse(url).path.lower()
        if any(ext in path for ext in [".jpg", ".jpeg", ".png", ".bmp", ".webp"]):
            return "http_image"
        return "http_stream"
    if url == "0" or url == "1" or url == "2":
        return "usb"
    return "http_image"


def _open_camera_stream(url, cam_type=None):
    """打开摄像头流（支持RTSP/USB/HTTP图片轮询）"""
    if cam_type is None:
        cam_type = _get_camera_type(url)
    
    if cam_type == "usb":
        idx = int(url) if url.isdigit() else 0
        # Windows下优先用DirectShow后端，打开速度比MSMF快3-5倍
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        if not cap.isOpened():
            # 回退到默认后端
            cap = cv2.VideoCapture(idx)
        # 只保留必要的缓冲设置，减少初始化阻塞
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap
    elif cam_type in ("rtsp", "http_stream"):
        cap = cv2.VideoCapture(url)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        try:
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|max_delay;0"
        except:
            pass
        return cap
    elif cam_type == "http_image":
        return None
    
    return None


def _read_camera_frame(cap, url, cam_type):
    """读取一帧画面"""
    if cam_type in ("usb", "rtsp", "http_stream"):
        if cap is None:
            return None
        ret, frame = cap.read()
        if ret:
            return frame
        try:
            cap.release()
        except:
            pass
        new_cap = _open_camera_stream(url, cam_type)
        if new_cap:
            cap = new_cap
            for _ in range(3):
                ret, frame = new_cap.read()
                if ret:
                    return frame
        return None
    elif cam_type == "http_image":
        try:
            import requests as req
            resp = req.get(url, timeout=5)
            if resp.status_code == 200:
                arr = np.frombuffer(resp.content, dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                return img
        except:
            pass
        return None
    return None


@app.route("/api/cameras", methods=["GET", "POST"])
@app.route("/api/camera", methods=["GET", "POST", "PUT", "DELETE"])
def api_cameras():
    """摄像头管理API"""
    if request.method == "GET":
        cameras = model_db.list_cameras()
        # 附加在线状态
        for cam in cameras:
            cam["online"] = str(cam["id"]) in _camera_streams
        return jsonify({"status": "success", "cameras": cameras})
    
    elif request.method == "POST":
        data = request.json or {}
        name = data.get("name", "").strip()
        url = data.get("url", "").strip()
        if not name or not url:
            return jsonify({"status": "error", "message": "请填写名称和地址"}), 400
        cam_type = data.get("type", _get_camera_type(url))
        username = data.get("username", "")
        password = data.get("password", "")
        location = data.get("location", "")
        interval = float(data.get("interval", 2))
        cam_id = model_db.add_camera(name, url, cam_type, username, password, location, interval)
        return jsonify({"status": "success", "id": cam_id, "message": f"摄像头 [{name}] 添加成功"})
    
    elif request.method == "PUT":
        data = request.json or {}
        cam_id = data.get("id")
        if not cam_id:
            return jsonify({"status": "error", "message": "缺少摄像头ID"}), 400
        model_db.update_camera(
            cam_id,
            name=data.get("name"),
            cam_type=data.get("type"),
            url=data.get("url"),
            username=data.get("username"),
            password=data.get("password"),
            location=data.get("location"),
            interval=data.get("interval")
        )
        return jsonify({"status": "success", "message": "摄像头信息已更新"})
    
    elif request.method == "DELETE":
        data = request.json or {}
        cam_id = data.get("id") or request.args.get("id")
        if not cam_id:
            return jsonify({"status": "error", "message": "缺少摄像头ID"}), 400
        # 先停止流
        _stop_camera_stream(cam_id)
        model_db.delete_camera(cam_id)
        return jsonify({"status": "success", "message": "摄像头已删除"})
    
    return jsonify({"status": "error"}), 400


@app.route("/api/cameras/<int:cam_id>", methods=["GET", "PUT", "DELETE"])
def api_camera_detail(cam_id):
    """单个摄像头操作"""
    if request.method == "GET":
        cam = model_db.get_camera(cam_id)
        if not cam:
            return jsonify({"status": "error", "message": "摄像头不存在"}), 404
        cam["online"] = str(cam_id) in _camera_streams
        return jsonify({"status": "success", "camera": cam})
    
    elif request.method == "PUT":
        data = request.json or {}
        model_db.update_camera(
            cam_id,
            name=data.get("name"),
            cam_type=data.get("type"),
            url=data.get("url"),
            username=data.get("username"),
            password=data.get("password"),
            location=data.get("location"),
            interval=data.get("interval")
        )
        return jsonify({"status": "success", "message": "摄像头信息已更新"})
    
    elif request.method == "DELETE":
        _stop_camera_stream(cam_id)
        model_db.delete_camera(cam_id)
        return jsonify({"status": "success", "message": "摄像头已删除"})


def _camera_read_worker(cam_id, url, cam_type):
    """摄像头读帧线程 - 高频率拉帧，首帧立即推送预览，不做检测"""
    cap = None
    if cam_type in ("usb", "rtsp", "http_stream"):
        cap = _open_camera_stream(url, cam_type)
    
    consecutive_failures = 0
    max_failures = 3
    first_frame_pushed = False
    
    while True:
        with _camera_streams_lock:
            if cam_id not in _camera_streams or not _camera_streams[cam_id].get("running", False):
                break
        
        frame = None
        if cam_type in ("usb", "rtsp", "http_stream"):
            if cap is not None:
                ret, f = cap.read()
                if ret:
                    frame = f
                else:
                    consecutive_failures += 1
                    if consecutive_failures >= max_failures:
                        try: cap.release()
                        except: pass
                        cap = _open_camera_stream(url, cam_type)
                        consecutive_failures = 0
        elif cam_type == "http_image":
            try:
                import requests as req
                resp = req.get(url, timeout=5)
                if resp.status_code == 200:
                    arr = np.frombuffer(resp.content, dtype=np.uint8)
                    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    consecutive_failures = 0
                else:
                    consecutive_failures += 1
            except:
                consecutive_failures += 1
        
        if frame is not None:
            consecutive_failures = 0
            with _camera_streams_lock:
                if cam_id in _camera_streams:
                    _camera_streams[cam_id]["raw_frame"] = frame
                    _camera_streams[cam_id]["frame_ready"] = True
                    # 首帧优先：立即推送无框预览，不等检测
                    if not first_frame_pushed:
                        try:
                            _, preview_buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                            _camera_streams[cam_id]["last_jpeg"] = preview_buf.tobytes()
                            first_frame_pushed = True
                        except:
                            pass
    
    if cap:
        try: cap.release()
        except: pass


def _camera_detect_worker(cam_id, url, cam_type, interval=2):
    """摄像头检测线程 - 独立线程做检测，非检测间隔复用上次检测结果持续画框"""
    last_detect_time = 0
    last_detections = None
    last_jpeg = None
    last_frame_id = 0
    jpeg_quality = 70 if interval >= 2 else (60 if interval <= 0 else 65)
    # 违规去重冷却: key=(cam_id, violation_type), value=last_record_time
    # 同一摄像头同类型违规30秒内不重复记录，避免记录爆炸
    violation_cooldown = {}
    cooldown_seconds = 5
    
    while True:
        with _camera_streams_lock:
            if cam_id not in _camera_streams or not _camera_streams[cam_id].get("running", False):
                break
            frame = _camera_streams[cam_id].get("raw_frame")
            ready = _camera_streams[cam_id].get("frame_ready", False)
        
        now = time.time()
        realtime = interval <= 0
        should_detect = realtime or (now - last_detect_time) >= interval
        
        if frame is not None:
            try:
                if should_detect and ready:
                    last_detect_time = now
                    with _camera_streams_lock:
                        if cam_id in _camera_streams:
                            _camera_streams[cam_id]["frame_ready"] = False
                    
                    detect_frame = frame.copy()
                    
                    r = None
                    use_dl = detector_dl.is_ready()
                    if use_dl:
                        r = analyze_image_dl(detect_frame, draw=True)
                    else:
                        tmp_fname = f"cam_{cam_id}_{int(time.time()*1000)}.jpg"
                        tmp_fpath = os.path.join(UPLOAD_DIR, tmp_fname)
                        cv2.imencode(".jpg", detect_frame, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tofile(tmp_fpath)
                        r = analyze_image(tmp_fpath, draw=True)
                        try: os.remove(tmp_fpath)
                        except: pass
                    
                    if r and r.get("detections"):
                        last_detections = r["detections"]
                    else:
                        last_detections = None
                    
                    result_bgr = detect_frame.copy()
                    if r and r.get("result_image"):
                        try:
                            jpg_bytes = base64.b64decode(r["result_image"])
                            arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
                            decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                            if decoded is not None:
                                result_bgr = decoded
                        except:
                            pass
                    
                    _, out_buf = cv2.imencode(".jpg", result_bgr, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
                    last_jpeg = out_buf.tobytes()
                    
                    with _camera_streams_lock:
                        if cam_id in _camera_streams:
                            _camera_streams[cam_id]["last_detection"] = r
                            _camera_streams[cam_id]["last_jpeg"] = last_jpeg
                    
                    if r and r.get("alert_count", 0) > 0 and r.get("result_image"):
                        try:
                            # 去重: 收集当前帧的违规类型，冷却期内的不重复记录
                            current_alerts = []
                            for d in r.get("detections", []):
                                if d.get("alert", False):
                                    vtype = d.get("label", d.get("type", "unknown"))
                                    cooldown_key = vtype
                                    last_t = violation_cooldown.get(cooldown_key, 0)
                                    if now - last_t >= cooldown_seconds:
                                        current_alerts.append(d)
                                        violation_cooldown[cooldown_key] = now
                            
                            if not current_alerts:
                                # 全在冷却期，不保存
                                pass
                            else:
                                r_fname = f"alert_{cam_id}_{int(time.time())}_{os.urandom(4).hex()}.jpg"
                                r_fpath = os.path.join(RESULT_DIR, r_fname)
                                img_data = base64.b64decode(r["result_image"])
                                with open(r_fpath, "wb") as f:
                                    f.write(img_data)
                                
                                # 统计本次所有违规类型（含冷却中的），但只记录新告警
                                session_id = model_db.save_detection_session(
                                    r_fname, "", r_fpath,
                                    r["image_size"]["width"], r["image_size"]["height"],
                                    r["total_detections"], r["alert_count"],
                                    {}, time.time()
                                )
                                for d in current_alerts:
                                    violation_id = model_db.save_violation_record(
                                        session_id=session_id,
                                        image_path=r_fpath,
                                        violation_type=d.get("label", d.get("type", "unknown")),
                                        severity=d.get("severity", "high"),
                                        rule_code="CAM_AUTO",
                                        reference_standard="摄像头自动检测",
                                        bbox=d.get("bbox")
                                    )
                                    _auto_generate_notice(violation_id)
                        except Exception as e:
                            print(f"Camera {cam_id} save alert error: {e}")
                else:
                    if last_detections and detector_dl.is_ready():
                        preview = frame.copy()
                        try:
                            preview = detector_dl.draw(preview, last_detections)
                        except:
                            preview = frame
                        _, out_buf = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
                        last_jpeg = out_buf.tobytes()
                        with _camera_streams_lock:
                            if cam_id in _camera_streams:
                                _camera_streams[cam_id]["last_jpeg"] = last_jpeg
                    if not realtime:
                        time.sleep(0.03)
            except Exception as e:
                print(f"Camera {cam_id} detection error: {e}")
                if not realtime:
                    time.sleep(0.05)
        else:
            if not realtime:
                time.sleep(0.03)


def _camera_stream_worker(cam_id, url, cam_type, interval=2):
    """摄像头流工作线程 - 启动读帧和检测双线程"""
    read_thread = _threading.Thread(
        target=_camera_read_worker,
        args=(cam_id, url, cam_type),
        daemon=True,
        name=f"cam-read-{cam_id}"
    )
    detect_thread = _threading.Thread(
        target=_camera_detect_worker,
        args=(cam_id, url, cam_type, interval),
        daemon=True,
        name=f"cam-detect-{cam_id}"
    )
    read_thread.start()
    detect_thread.start()
    read_thread.join()
    detect_thread.join(timeout=2)


def _start_camera_stream(cam_id, url, cam_type, interval=2):
    """启动摄像头流检测"""
    with _camera_streams_lock:
        if cam_id in _camera_streams:
            _camera_streams[cam_id]["running"] = False
            time.sleep(0.1)
        
        stream_info = {
            "cap": None,
            "thread": None,
            "running": True,
            "raw_frame": None,
            "frame_ready": False,
            "last_jpeg": None,
            "last_detection": None,
            "last_jpeg_id": 0,
        }
        _camera_streams[cam_id] = stream_info
    
    thread = _threading.Thread(
        target=_camera_stream_worker,
        args=(cam_id, url, cam_type, interval),
        daemon=True,
        name=f"cam-stream-{cam_id}"
    )
    thread.start()
    
    with _camera_streams_lock:
        if cam_id in _camera_streams:
            _camera_streams[cam_id]["thread"] = thread
    
    return True


def _stop_camera_stream(cam_id):
    """停止摄像头流检测"""
    with _camera_streams_lock:
        if cam_id in _camera_streams:
            _camera_streams[cam_id]["running"] = False
    
    # 等待线程结束
    for _ in range(10):
        with _camera_streams_lock:
            if cam_id not in _camera_streams or _camera_streams[cam_id].get("thread") is None:
                break
            t = _camera_streams[cam_id]["thread"]
        if t and t.is_alive():
            time.sleep(0.1)
        else:
            break
    
    with _camera_streams_lock:
        if cam_id in _camera_streams:
            del _camera_streams[cam_id]
    
    return True


@app.route("/api/camera-start", methods=["POST"])
def api_camera_start():
    """启动摄像头实时检测"""
    data = request.json or {}
    cam_id = str(data.get("id", ""))
    
    if not cam_id:
        return jsonify({"status": "error", "message": "缺少摄像头ID"}), 400
    
    # 拉流需要明文密码，使用解密版本（仅限内部使用，不返回客户端）
    cam = model_db.get_camera_decrypted(cam_id)
    if not cam:
        return jsonify({"status": "error", "message": "摄像头不存在"}), 404

    url = cam["url"]
    if cam.get("username") and cam.get("password"):
        # 将凭据嵌入 RTSP URL（OpenCV VideoCapture 要求）
        if url.startswith("rtsp://"):
            parsed = _urlparse.urlparse(url)
            # 对凭据进行 URL 编码，避免特殊字符破坏 URL
            from urllib.parse import quote
            userinfo = f"{quote(cam['username'], safe='')}:{quote(cam['password'], safe='')}"
            netloc = f"{userinfo}@{parsed.hostname}"
            if parsed.port:
                netloc += f":{parsed.port}"
            url = f"rtsp://{netloc}{parsed.path}"
    
    cam_type = cam.get("type", _get_camera_type(url))
    interval = cam.get("interval", 2)
    
    _start_camera_stream(cam_id, url, cam_type, interval)
    model_db.set_camera_active(cam_id, 1)
    
    return jsonify({"status": "success", "message": f"摄像头 [{cam['name']}] 已启动"})


@app.route("/api/camera-stop", methods=["POST"])
def api_camera_stop():
    """停止摄像头实时检测"""
    data = request.json or {}
    cam_id = str(data.get("id", ""))
    
    if not cam_id:
        # 停止所有摄像头
        with _camera_streams_lock:
            all_ids = list(_camera_streams.keys())
        for cid in all_ids:
            _stop_camera_stream(cid)
            model_db.set_camera_active(cid, 0)
        return jsonify({"status": "success", "message": f"已停止 {len(all_ids)} 个摄像头"})
    
    _stop_camera_stream(cam_id)
    model_db.set_camera_active(cam_id, 0)
    return jsonify({"status": "success", "message": "摄像头已停止"})


@app.route("/api/camera-feed", methods=["GET"])
def api_camera_feed():
    """摄像头实时视频流（MJPEG）- 推送带检测框的结果帧"""
    cam_id = request.args.get("id", "")
    
    def generate_mjpeg():
        last_bytes = None
        idle_count = 0
        while True:
            jpeg_bytes = None
            with _camera_streams_lock:
                if cam_id not in _camera_streams or not _camera_streams[cam_id].get("running", False):
                    break
                jpeg_bytes = _camera_streams[cam_id].get("last_jpeg")
            
            if jpeg_bytes is not None and jpeg_bytes is not last_bytes:
                last_bytes = jpeg_bytes
                idle_count = 0
                yield b"--frame\r\n"
                yield b"Content-Type: image/jpeg\r\n"
                yield f"Content-Length: {len(jpeg_bytes)}\r\n\r\n".encode()
                yield jpeg_bytes
                yield b"\r\n"
                time.sleep(0.03)
            else:
                # 首帧未就绪时快速重试，避免长时间黑屏
                idle_count += 1
                time.sleep(0.01 if idle_count < 10 else 0.05)
    
    return Response(
        stream_with_context(generate_mjpeg()),
        mimetype="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
            "X-Accel-Buffering": "no",
        }
    )


@app.route("/api/camera-stream", methods=["GET"])
@app.route("/api/camera-events", methods=["GET"])
def api_camera_stream():
    """摄像头实时检测结果（SSE事件流）"""
    cam_id = request.args.get("id", "")
    
    def generate():
        last_alert_count = 0
        
        while True:
            with _camera_streams_lock:
                if cam_id not in _camera_streams or not _camera_streams[cam_id].get("running", False):
                    yield f"data: {json.dumps({'type': 'error', 'message': '摄像头已断开'})}\n\n"
                    break
                r = _camera_streams[cam_id].get("last_detection")
            
            if r:
                # 检测到新的违规时触发报警
                alert_count = r.get("alert_count", 0)
                is_new_alert = alert_count > last_alert_count
                last_alert_count = alert_count
                
                data = {
                    "type": "detection",
                    "result": {
                        "detections": r.get("detections", []),
                        "workers": r.get("workers", []),
                        "total_detections": r.get("total_detections", 0),
                        "alert_count": alert_count,
                        "is_alert": alert_count > 0,
                        "safety_analysis": r.get("safety_analysis", {}),
                    }
                }
                
                if is_new_alert and alert_count > 0:
                    data["alert"] = True
                    data["result"]["result_image"] = r.get("result_image", "")
                
                yield f"data: {json.dumps(data)}\n\n"
            
            time.sleep(0.5)
    
    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )# ==================== 统计与历史 ====================

@app.route('/api/statistics', methods=['GET'])
def api_statistics():
    stats = model_db.get_statistics()
    
    # 从违规记录表统计各类别数量 - 匹配中文类型名称
    category_stats = {
        'helmet': {'count': 0, 'label': '未佩戴安全帽', 'color': '#00f0ff'},
        'vest': {'count': 0, 'label': '未穿反光衣', 'color': '#00ff88'},
        'fire': {'count': 0, 'label': '明火', 'color': '#ff9500'},
        'smoke': {'count': 0, 'label': '烟雾', 'color': '#a78bfa'},
        'intrusion': {'count': 0, 'label': '区域入侵', 'color': '#ff5757'}
    }
    
    def classify_vtype(vtype_str):
        """根据违规类型字符串分类，返回命中的类型key列表，处理复合违规"""
        hits = []
        if not vtype_str:
            return hits
        if '安全帽' in vtype_str:
            hits.append('helmet')
        if '反光衣' in vtype_str:
            hits.append('vest')
        if '火' in vtype_str:
            hits.append('fire')
        if '烟' in vtype_str:
            hits.append('smoke')
        if '入侵' in vtype_str:
            hits.append('intrusion')
        return hits
    
    with model_db.conn() as conn:
        cur = conn.cursor()
        # 统计违规记录总数（告警数）
        cur.execute("SELECT COUNT(*) as cnt FROM violation_records")
        total_alerts = cur.fetchone()['cnt']
        
        # 统计各类违规总数
        cur.execute("SELECT violation_type, COUNT(*) as cnt FROM violation_records GROUP BY violation_type")
        for row in cur.fetchall():
            vtype = row['violation_type']
            cnt = row['cnt']
            hits = classify_vtype(vtype)
            for hk in hits:
                category_stats[hk]['count'] += cnt
        
        # 统计最近7天各类违规每日趋势
        from datetime import datetime, timedelta
        today = datetime.now()
        daily_trend = []
        type_keys = ['helmet', 'vest', 'fire', 'smoke', 'intrusion']
        for day_offset in range(6, -1, -1):
            day = today - timedelta(days=day_offset)
            day_str = day.strftime('%Y-%m-%d')
            day_label = day.strftime('%m-%d')
            day_data = {'date': day_str, 'label': day_label}
            # 初始化各类型计数
            for tk in type_keys:
                day_data[tk] = 0
            # 查询当日所有违规
            cur.execute("SELECT violation_type FROM violation_records WHERE DATE(created_at) = ?", (day_str,))
            for vrow in cur.fetchall():
                vt = vrow['violation_type']
                hits = classify_vtype(vt)
                for hk in hits:
                    day_data[hk] += 1
            daily_trend.append(day_data)
    
    return jsonify({
        'status': 'success',
        'total_images': stats.get('total_sessions', 0),
        'total_detections': stats.get('total_detections', 0),
        'total_alerts': total_alerts,
        'today_count': stats.get('today_count', 0),
        'category_stats': category_stats,
        'daily_trend': daily_trend
    })

@app.route('/api/history', methods=['GET'])
def api_history():
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)
    sessions = model_db.get_detection_sessions(limit=limit, offset=offset)
    
    result = []
    for s in sessions:
        detections = []
        if s.get('stats'):
            try:
                import json
                s_stats = json.loads(s['stats']) if isinstance(s['stats'], str) else s['stats']
                for k, v in s_stats.items():
                    for _ in range(v):
                        detections.append({'label': k})
            except:
                pass
        
        # 查询关联的违规记录整改进度
        session_id = s.get('id')
        violations_count = 0
        pending_count = 0
        resolved_count = 0
        violation_types = []
        if session_id:
            try:
                conn = model_db.conn()
                cur = conn.cursor()
                cur.execute("SELECT id, violation_type, severity, status FROM violation_records WHERE session_id = ?", (session_id,))
                v_rows = cur.fetchall()
                violations_count = len(v_rows)
                for vr in v_rows:
                    if vr['status'] in ('unresolved', 'pending'):
                        pending_count += 1
                    elif vr['status'] == 'resolved':
                        resolved_count += 1
                    vtype = vr['violation_type']
                    if vtype and vtype not in violation_types:
                        violation_types.append(vtype)
            except:
                pass
        
        result.append({
            'id': s.get('id'),
            'filename': s.get('img_filename'),
            'timestamp': s.get('created_at'),
            'total_alerts': s.get('total_alerts', 0),
            'total_detections': s.get('total_detections', 0),
            'detections': detections,
            'image_size': f"{s.get('img_width', 0)}x{s.get('img_height', 0)}",
            'violations_count': violations_count,
            'pending_count': pending_count,
            'resolved_count': resolved_count,
            'violation_types': violation_types
        })
    
    return jsonify(result)

@app.route('/api/history', methods=['DELETE'])
def api_clear_history():
    try:
        data = request.get_json()
        password = data.get('password')
        
        if not password:
            return jsonify({'status': 'error', 'message': '请输入管理员密码'}), 400
        
        if not verify_admin_password(password):
            return jsonify({'status': 'error', 'message': '管理员密码错误'}), 401
        
        model_db.delete_detection_sessions()
        return jsonify({'status': 'success', 'message': '检测历史已清空'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

# ==================== HSV参数管理API ====================

@app.route('/api/hsv-params', methods=['GET'])
def api_hsv_params():
    class_name = request.args.get('class_name')
    params = model_db.get_class_params(class_name)
    return jsonify({'status': 'success', 'params': params})

@app.route('/api/hsv-params', methods=['PUT'])
def api_update_hsv_param():
    data = request.json
    param_id = data.get('id')
    if not param_id:
        return jsonify({'status': 'error', 'message': '缺少参数ID'}), 400
    kwargs = {k: data[k] for k in ['hsv_lower','hsv_upper','min_saturation','min_area_ratio','conf_weight','is_alert','color'] if k in data}
    model_db.update_class_params(param_id, **kwargs)
    # 刷新检测器的HSV参数
    detector.hsv_params = _load_hsv_params_for_detector()
    return jsonify({'status': 'success'})

def _load_hsv_params_for_detector():
    from detector import _load_hsv_params
    return _load_hsv_params()

# ==================== 违规记录API ====================

@app.route('/api/violation-records', methods=['GET'])
def api_violation_records():
    status = request.args.get('status')
    severity = request.args.get('severity')
    rule_code = request.args.get('rule_code')
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)
    records = model_db.get_violation_records(status=status, severity=severity, rule_code=rule_code, limit=limit, offset=offset)
    return jsonify({'status': 'success', 'records': records})

@app.route('/api/violation-records/<record_id>/resolve', methods=['POST'])
def api_resolve_violation(record_id):
    try:
        data = request.get_json() if request.is_json else {}
        correction_note = data.get('correction_note', '')
        model_db.resolve_violation(record_id, correction_note)
        return jsonify({'status': 'success', 'message': '整改完成'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/violation-records/<int:record_id>/zoom-image')
def api_violation_zoom_image(record_id):
    """根据违规记录 bbox 裁剪出工人局部放大图，以 PNG 图片流返回。"""
    try:
        record = _find_violation_record(record_id)
        if not record:
            return jsonify({'status': 'error', 'message': '未找到该违规记录'}), 404

        image_path = record.get('image_path') or record.get('img_filename') or ''
        if not image_path or not os.path.exists(image_path):
            return jsonify({'status': 'error', 'message': '抓拍图不存在'}), 404

        bbox = record.get('bbox')
        if not bbox:
            return jsonify({'status': 'error', 'message': '该记录未包含定位框'}), 404

        # 兼容 list / tuple / JSON 字符串
        if isinstance(bbox, str):
            try:
                bbox = json.loads(bbox)
            except Exception:
                return jsonify({'status': 'error', 'message': '定位框格式无效'}), 500
        if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
            return jsonify({'status': 'error', 'message': '定位框参数不完整'}), 500

        x, y, w, h = map(int, bbox[:4])

        with Image.open(image_path) as im:
            # 确保坐标在图片范围内，并留出 20% 边距，使工人显示更完整
            margin_x = max(1, int(w * 0.2))
            margin_y = max(1, int(h * 0.2))
            img_w, img_h = im.size
            left = max(0, x - margin_x)
            top = max(0, y - margin_y)
            right = min(img_w, x + w + margin_x)
            bottom = min(img_h, y + h + margin_y)
            cropped = im.crop((left, top, right, bottom))

            buf = io.BytesIO()
            cropped.save(buf, format='PNG')
            buf.seek(0)
            return Response(buf, mimetype='image/png')
    except Exception as e:
        return jsonify({'status': 'error', 'message': f'生成局部放大图失败：{e}'}), 500


def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        password = request.json.get('password') if request.is_json else request.form.get('password')
        if not verify_admin_password(password):
            return jsonify({'status': 'error', 'message': '管理员密码错误'}), 403
        return f(*args, **kwargs)
    return decorated_function

@app.route('/api/violation-records/clear', methods=['POST'])
@admin_required
def api_clear_violations():
    try:
        data = request.get_json()
        password = data.get('password')
        
        if not password:
            return jsonify({'status': 'error', 'message': '请输入管理员密码'}), 400
        
        if not verify_admin_password(password):
            return jsonify({'status': 'error', 'message': '管理员密码错误'}), 401
        
        count = model_db.clear_violation_records()
        return jsonify({'status': 'success', 'message': f'已成功清除 {count} 条违规记录'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ==================== 报告导出API ====================

def _request_format(default='html'):
    data = request.get_json(silent=True) if request.is_json else None
    fmt = request.args.get('format') or ((data or {}).get('format')) or default
    fmt = str(fmt).lower().strip()
    return fmt


def _report_response(path, message='报告已生成', extra=None):
    filename = os.path.basename(path)
    payload = {
        'status': 'success',
        'message': message,
        'filename': filename,
        'url': f'/reports/{filename}'
    }
    if extra:
        payload.update(extra)
    return jsonify(payload)


def _find_violation_record(record_id):
    records = model_db.get_violation_records(limit=10000)
    for record in records:
        if str(record.get('id')) == str(record_id):
            return record
    return None


def _current_report_data(limit=1000):
    stats = model_db.get_statistics()
    records = model_db.get_violation_records(limit=limit)
    sessions = model_db.get_detection_sessions(limit=limit)
    return stats, records, sessions


def _rule_for_record(record):
    try:
        code = record.get('rule_code')
        return model_db.get_safety_rule_by_code(code) if code else None
    except Exception:
        return None


def _records_by_ids(ids):
    wanted = {str(i) for i in ids}
    records = model_db.get_violation_records(limit=10000)
    return [r for r in records if str(r.get('id')) in wanted]


def _auto_generate_notice(record_id):
    try:
        record = _find_violation_record(record_id)
        if record:
            write_notice_pdf(REPORT_DIR, record, _rule_for_record(record))
            write_notice_docx(REPORT_DIR, record, _rule_for_record(record))
    except Exception as e:
        print(f"Auto notice generation failed: {e}")


@app.route('/api/reports/rectification-notice/<int:record_id>', methods=['GET', 'POST'])
def api_rectification_notice(record_id):
    try:
        fmt = _request_format('html')
        record = _find_violation_record(record_id)
        if not record:
            return jsonify({'status': 'error', 'message': '未找到该违规记录'}), 404
        rule = None
        if record.get('rule_code'):
            rule = model_db.get_safety_rule_by_code(record.get('rule_code'))
        if fmt == 'pdf':
            path = write_notice_pdf(REPORT_DIR, record, rule)
            return _report_response(path, '整改违规通知单PDF已生成')
        if fmt in ('word', 'docx'):
            path = write_notice_docx(REPORT_DIR, record, rule)
            return _report_response(path, '整改违规通知单Word已生成')
        html = build_rectification_notice(record, rule)
        path = write_html_report(REPORT_DIR, notice_filename(record), html)
        return _report_response(path, '整改违规通知单HTML已生成')
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/reports/safety-check', methods=['GET', 'POST'])
def api_safety_check_report():
    try:
        fmt = _request_format('html')
        stats, records, sessions = _current_report_data()
        summary = {
            'total_sessions': stats.get('total_sessions', 0),
            'total_alerts': stats.get('total_alerts', 0),
            'pending_violations': len([r for r in records if r.get('status') != 'resolved']),
            'resolved_violations': len([r for r in records if r.get('status') == 'resolved']),
        }
        if fmt == 'pdf':
            path = write_safety_report_pdf(REPORT_DIR, stats, records, sessions)
            return _report_response(path, '安全检查报告PDF已生成', {'summary': summary})
        if fmt in ('word', 'docx'):
            path = write_safety_report_docx(REPORT_DIR, stats, records, sessions)
            return _report_response(path, '安全检查报告Word已生成', {'summary': summary})
        if fmt in ('excel', 'xlsx'):
            path = write_safety_report_xlsx(REPORT_DIR, stats, records, sessions)
            return _report_response(path, '安全检查报告Excel已生成', {'summary': summary})
        html = build_safety_check_report(stats, records, sessions)
        path = write_html_report(REPORT_DIR, report_filename('safety_check_report', 'html'), html)
        return _report_response(path, '安全检查报告HTML已生成', {'summary': summary})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/reports/realtime-analysis', methods=['GET', 'POST'])
@app.route('/api/reports/analysis-export', methods=['GET', 'POST'])
def api_realtime_analysis_report():
    try:
        fmt = _request_format('json')
        stats, records, sessions = _current_report_data()
        payload = {
            'status': 'success',
            'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'statistics': stats,
            'records': records,
            'sessions': sessions,
            'summary': {
                'total_records': len(records),
                'pending_violations': len([r for r in records if r.get('status') != 'resolved']),
                'resolved_violations': len([r for r in records if r.get('status') == 'resolved']),
                'recent_sessions': len(sessions),
            }
        }
        if fmt == 'json':
            return jsonify(payload)
        if fmt == 'csv':
            path = write_analysis_csv(REPORT_DIR, records, sessions)
            return _report_response(path, '实时检查分析CSV已生成', {'summary': payload['summary']})
        if fmt == 'pdf':
            path = write_safety_report_pdf(REPORT_DIR, stats, records, sessions)
            return _report_response(path, '实时检查分析PDF已生成', {'summary': payload['summary']})
        if fmt in ('word', 'docx'):
            path = write_safety_report_docx(REPORT_DIR, stats, records, sessions)
            return _report_response(path, '实时检查分析Word已生成', {'summary': payload['summary']})
        if fmt in ('excel', 'xlsx'):
            path = write_safety_report_xlsx(REPORT_DIR, stats, records, sessions)
            return _report_response(path, '实时检查分析Excel已生成', {'summary': payload['summary']})
        html = build_safety_check_report(stats, records, sessions)
        path = write_html_report(REPORT_DIR, report_filename('realtime_analysis_report', 'html'), html)
        return _report_response(path, '实时检查分析HTML已生成', {'summary': payload['summary']})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500



@app.route('/api/reports/rectification-notices/batch', methods=['POST'])
def api_batch_rectification_notices():
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get('ids') or []
        fmt = str(data.get('format') or request.args.get('format') or 'pdf').lower().strip()
        if not ids:
            return jsonify({'status': 'error', 'message': '请选择需要导出的隐患记录'}), 400
        records = _records_by_ids(ids)
        if not records:
            return jsonify({'status': 'error', 'message': '未找到可导出的隐患记录'}), 404
        if fmt in ('word', 'docx'):
            path = write_batch_notice_docx(REPORT_DIR, records, _rule_for_record)
            return _report_response(path, '批量整改通知单Word已生成', {'count': len(records)})
        path = write_batch_notice_pdf(REPORT_DIR, records, _rule_for_record)
        return _report_response(path, '批量整改通知单PDF已生成', {'count': len(records)})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/reports/files', methods=['GET'])
def api_report_files():
    try:
        return jsonify({'status': 'success', 'output_dir': REPORT_DIR, 'files': list_generated_files(REPORT_DIR)})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/reports/config', methods=['GET'])
def api_report_config():
    return jsonify({
        'status': 'success',
        'output_dir': REPORT_DIR,
        'project_name': os.environ.get('AI_SENTINEL_PROJECT_NAME', 'AI安全哨兵施工现场智能巡检项目'),
        'deadline_days': int(os.environ.get('AI_SENTINEL_DEADLINE_DAYS', '3') or 3),
        'formats': ['pdf', 'docx', 'xlsx', 'csv', 'html']
    })

# ==================== PPE样本管理 ====================

@app.route('/api/ppe-samples', methods=['GET'])
def api_get_ppe_samples():
    sample_type = request.args.get('type')
    samples = model_db.get_ppe_samples(sample_type=sample_type)
    return jsonify({'status': 'success', 'samples': samples})

@app.route('/api/ppe-samples', methods=['POST'])
def api_add_ppe_sample():
    try:
        if 'image' not in request.files:
            return jsonify({'status': 'error', 'message': '未收到图片，请上传图片或提供图片数据'}), 400
        
        sample_type = request.form.get('type', 'helmet')
        if sample_type not in ['helmet', 'vest']:
            return jsonify({'status': 'error', 'message': '样本类型无效，仅支持 helmet 或 vest'}), 400
        
        f = request.files['image']
        ext = os.path.splitext(f.filename or 'sample.jpg')[1] or '.jpg'
        fname = f"{sample_type}_{int(time.time())}_{os.urandom(4).hex()}{ext}"
        fpath = os.path.join(SAMPLES_DIR, fname)
        f.save(fpath)
        
        hsv_features = _extract_hsv_features(fpath)
        
        sample_id = model_db.add_ppe_sample(sample_type, fpath, hsv_features)
        
        detector_dl.load_custom_samples()
        
        return jsonify({
            'status': 'success',
            'message': '样本添加成功',
            'sample_id': sample_id,
            'sample_type': sample_type
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/ppe-samples/count', methods=['GET'])
def api_ppe_sample_count():
    counts = model_db.get_ppe_sample_count()
    return jsonify({'status': 'success', 'counts': counts})

@app.route('/api/ppe-samples/<sample_id>', methods=['DELETE'])
def api_delete_ppe_sample(sample_id):
    try:
        model_db.delete_ppe_sample(sample_id)
        detector_dl.load_custom_samples()
        return jsonify({'status': 'success', 'message': '样本删除成功'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/user/stats', methods=['GET'])
def api_user_stats():
    try:
        history = model_db.get_detection_history()
        violations = model_db.get_violations()
        reports = model_db.get_reports()
        
        total_detections = len(history) if history else 0
        total_alerts = sum(1 for v in (violations or []) if v.get('severity') in ['high', 'medium'])
        total_reports = len(reports) if reports else 0
        
        return jsonify({
            'status': 'success',
            'stats': {
                'total_detections': total_detections,
                'total_alerts': total_alerts,
                'total_reports': total_reports
            }
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/system/status', methods=['GET'])
def api_system_status():
    try:
        return jsonify({
            'status': 'success',
            'yolo_loaded': detector_dl.yolo is not None,
            'db_connected': True,
            'server_port': 5000
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/admin/verify-password', methods=['POST'])
def api_admin_verify_password():
    try:
        data = request.get_json()
        password = data.get('password')
        
        if not password:
            return jsonify({'status': 'error', 'message': '请输入密码'}), 400
        
        if verify_admin_password(password):
            return jsonify({'status': 'success', 'message': '密码验证成功'})
        else:
            return jsonify({'status': 'error', 'message': '密码错误'}), 401
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/admin/clear-violations', methods=['POST'])
def api_admin_clear_violations():
    try:
        data = request.get_json()
        password = data.get('password')
        
        if not password:
            return jsonify({'status': 'error', 'message': '请输入管理员密码'}), 400
        
        if not verify_admin_password(password):
            return jsonify({'status': 'error', 'message': '管理员密码错误'}), 401
        
        model_db.clear_violations()
        return jsonify({'status': 'success', 'message': '违规记录已清除'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/admin/clear-history', methods=['POST'])
def api_admin_clear_history():
    try:
        data = request.get_json()
        password = data.get('password')
        
        if not password:
            return jsonify({'status': 'error', 'message': '请输入管理员密码'}), 400
        
        if not verify_admin_password(password):
            return jsonify({'status': 'error', 'message': '管理员密码错误'}), 401
        
        model_db.clear_history()
        return jsonify({'status': 'success', 'message': '检测历史已清除'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/admin/backup-db', methods=['POST'])
def api_admin_backup_db():
    try:
        data = request.get_json()
        password = data.get('password')
        
        if not password:
            return jsonify({'status': 'error', 'message': '请输入管理员密码'}), 400
        
        if not verify_admin_password(password):
            return jsonify({'status': 'error', 'message': '管理员密码错误'}), 401
        
        import shutil
        import os
        
        db_path = os.path.join(BASE_DIR, 'backend', 'models', 'sentinel.db')
        if not os.path.exists(db_path):
            return jsonify({'status': 'error', 'message': '数据库文件不存在'}), 404
        
        backup_dir = os.path.join(BASE_DIR, 'demo', 'backups')
        os.makedirs(backup_dir, exist_ok=True)
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_path = os.path.join(backup_dir, f'safety_data_{timestamp}.db')
        
        shutil.copy2(db_path, backup_path)
        
        return jsonify({'status': 'success', 'message': '数据库备份成功', 'filename': os.path.basename(backup_path)})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/admin/export-all', methods=['POST'])
def api_admin_export_all():
    try:
        data = request.get_json()
        password = data.get('password')
        
        if not password:
            return jsonify({'status': 'error', 'message': '请输入管理员密码'}), 400
        
        if not verify_admin_password(password):
            return jsonify({'status': 'error', 'message': '管理员密码错误'}), 401
        
        import json
        
        history = model_db.get_detection_history() or []
        violations = model_db.get_violations() or []
        reports = model_db.get_reports() or []
        samples = model_db.get_ppe_samples() or []
        
        export_data = {
            'export_time': datetime.now().isoformat(),
            'detection_history': history,
            'violations': violations,
            'reports': reports,
            'ppe_samples': samples
        }
        
        response = make_response(json.dumps(export_data, ensure_ascii=False, indent=2))
        response.headers['Content-Type'] = 'application/json'
        response.headers['Content-Disposition'] = 'attachment; filename=ai_safety_data_export.json'
        
        return response
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

def validate_password_strength(password):
    if len(password) < 8:
        return False, '密码长度至少8位'
    if not any(c.isupper() for c in password):
        return False, '密码必须包含大写字母'
    if not any(c.islower() for c in password):
        return False, '密码必须包含小写字母'
    if not any(c.isdigit() for c in password):
        return False, '密码必须包含数字'
    if not any(c in '!@#$%^&*()_+-=[]{}|;:,.<>?`~' for c in password):
        return False, '密码必须包含特殊符号'
    return True, '密码强度符合要求'

@app.route('/api/admin/change-password', methods=['POST'])
def api_admin_change_password():
    try:
        data = request.get_json()
        old_password = data.get('old_password')
        new_password = data.get('new_password')
        
        if not old_password or not new_password:
            return jsonify({'status': 'error', 'message': '请提供旧密码和新密码'}), 400
        
        if not verify_admin_password(old_password):
            return jsonify({'status': 'error', 'message': '旧密码不正确'}), 401
        
        valid, msg = validate_password_strength(new_password)
        if not valid:
            return jsonify({'status': 'error', 'message': msg}), 400
        
        save_admin_password(new_password)
        return jsonify({'status': 'success', 'message': '密码修改成功'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

def _extract_hsv_features(image_path):
    try:
        import cv2
        import numpy as np
        
        arr = np.fromfile(image_path, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return None
        
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        
        h_hist = cv2.calcHist([h], [0], None, [18], [0, 180])
        s_hist = cv2.calcHist([s], [0], None, [8], [0, 256])
        v_hist = cv2.calcHist([v], [0], None, [8], [0, 256])
        
        h_hist = h_hist.flatten().tolist()
        s_hist = s_hist.flatten().tolist()
        v_hist = v_hist.flatten().tolist()
        
        h_mean = float(np.mean(h))
        s_mean = float(np.mean(s))
        v_mean = float(np.mean(v))
        h_std = float(np.std(h))
        s_std = float(np.std(s))
        v_std = float(np.std(v))
        
        return {
            'h_hist': h_hist,
            's_hist': s_hist,
            'v_hist': v_hist,
            'h_mean': h_mean,
            's_mean': s_mean,
            'v_mean': v_mean,
            'h_std': h_std,
            's_std': s_std,
            'v_std': v_std
        }
    except Exception:
        return None

@app.route('/samples/<filename>')
def sample_file(filename):
    return send_from_directory(SAMPLES_DIR, filename)

# ==================== 系统状态 ====================

@app.route('/api/status', methods=['GET'])
def api_status():
    return jsonify({
        'status': 'running',
        'cv_detector_ready': True,
        'yolo_ready': detector_dl.is_ready(),
        'timestamp': datetime.now().isoformat(),
    })

# ==================== 启动 ====================

if __name__ == '__main__':
    print("=" * 60)
    print("  AI安全哨兵 - 智能安全检测系统")
    print("=" * 60)
    print(f"  传统CV检测器: OK")
    print(f"  YOLOv8: {'OK' if detector_dl.is_ready() else 'FAILED'}")
    
    sentinel_cfg = _sentinel_load_config()
    if sentinel_cfg.get("api_key"):
        print(f"  AI哨兵: 大模型已配置")
        print(f"    - 模型: {sentinel_cfg.get('model')}")
        print(f"    - 地址: {sentinel_cfg.get('base_url')}")
    else:
        print(f"  AI哨兵: 本地规则引擎（未配置大模型）")
    
    print(f"  服务地址: http://127.0.0.1:5001")
    print("=" * 60)
    app.run(host='0.0.0.0', port=5001, debug=False, threaded=True)
