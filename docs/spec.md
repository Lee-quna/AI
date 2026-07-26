# AI安全哨兵 - 技术开发指南

> 面向工地安全识别Web智能体，服务工地管理员7×24小时智能咨询。
> 本文档覆盖功能需求、UI设计、系统架构、模块拆分，可直接用于生成前后端代码。

---

## 一、项目概述

### 1.1 项目定位
AI安全哨兵是一套基于计算机视觉与深度学习的工地安全智能检测系统，通过图像/视频实时识别工人违规行为（未戴安全帽、未穿反光衣、明火、烟雾等），自动生成违规记录与整改通知单，集成大模型智能问答与TTS语音广播能力，为工地安全管理提供7×24小时智能巡检。

### 1.2 核心业务模块
| 模块 | 说明 |
|------|------|
| AI哨兵智能体 | 基于大模型的工地安全知识咨询，支持流式对话、本地规则引擎降级 |
| 图像/视频识别 | 上传图片或视频，自动检测安全帽、反光衣、明火、烟雾等违规行为 |
| 摄像头监控 | 接入RTSP/HTTP/USB摄像头，实时流检测+MJPEG推送+SSE事件推送 |
| 自动语音广播 | 检测到违规自动TTS语音播报，支持9类违规文案、去重冷却、循环播报 |
| 违规记录+整改通知单 | 自动记录违规，生成PDF/Word整改通知单，支持单条/批量导出 |
| 数据看板 | 统计违规趋势、类型分布、安全评分、系统状态 |
| 样本管理 | 上传PPE样本（安全帽/反光衣），基于HSV特征的个性化检测 |

### 1.3 技术栈
- **后端**：Python 3.11+、Flask 3.x、OpenCV 4.8+、Ultralytics YOLOv8、SQLite
- **前端**：原生HTML5 + CSS3 + JavaScript（无框架依赖）、Chart.js、Web Speech API
- **模型**：YOLOv8目标检测（ppe_best.pt + construction_ppe.pt 双模型交叉验证）
- **报告**：ReportLab（PDF）、python-docx（Word）、openpyxl（Excel）
- **视频转码**：imageio-ffmpeg（H.264/AAC MP4浏览器兼容）
- **大模型对接**：统一兼容OpenAI格式API，支持自定义模型地址与密钥（默认DeepSeek）
- **加密**：cryptography.fernet（摄像头凭据加密）、PBKDF2-HMAC-SHA256（密码哈希）

---

## 二、系统架构

### 2.1 整体架构

```
┌─────────────────────────────────────────────────────────────┐
│                     前端 Web UI                              │
│  登录页 │ AI哨兵 │ 图像检测 │ 视频分析 │ 摄像头监控 │ 违规记录 │
│  数据看板 │ 历史记录 │ 样本管理 │ 管理员后台                   │
└──────────────────────────────┬──────────────────────────────┘
                               │ HTTP/REST API + SSE流式推送
┌──────────────────────────────┴──────────────────────────────┐
│                    Flask Web 服务 (main.py)                   │
│  认证中间件 │ 路由分发 │ 文件上传 │ 视频转码 │ SSE流式推送     │
│  MJPEG实时流 │ 安全响应头 │ CSP策略 │ 暴力破解防护            │
└──────┬───────────┬───────────┬───────────┬───────────────────┘
       │           │           │           │
┌──────┴───┐ ┌─────┴────┐ ┌────┴─────┐ ┌───┴──────────────┐
│ 检测引擎  │ │ 报告生成  │ │ 摄像头    │ │ 数据库           │
│ detector  │ │report_utils│ │ 管理     │ │ model_db         │
│ _dl.py    │ │ .py      │ │ 双线程   │ │ sentinel.db      │
│ detector  │ │          │ │ 架构     │ │ 共11张表          │
│ .py (备用)│ │          │ │          │ │                  │
└──────────┘ └──────────┘ └──────────┘ └──────────────────┘
                               │
┌──────────────────────────────┴──────────────────────────────┐
│             大模型服务 / 本地规则引擎 (sentinel_config)       │
│  OpenAI兼容API │ 流式对话 │ 本地关键词匹配降级               │
└─────────────────────────────────────────────────────────────┘
```

### 2.2 摄像头实时检测架构（双线程）

```
┌───────── 摄像头实时检测 ─────────┐
│                                  │
│  ┌─── 读帧线程 (高频拉帧) ───┐   │
│  │  首帧立即推送预览          │   │
│  │  持续读取最新帧            │   │
│  └──────────┬────────────────┘   │
│             │ 最新帧              │
│  ┌──────────▼────────────────┐   │
│  │      检测线程 (独立)       │   │
│  │  按配置间隔执行推理         │   │
│  │  非检测间隔复用上次结果     │   │
│  │  违规去重（同类型5s冷却）   │   │
│  └──────────┬────────────────┘   │
│             │                    │
│  ┌──────────▼──────────┐        │
│  │  MJPEG推送 / SSE事件 │        │
│  └─────────────────────┘        │
└──────────────────────────────────┘
```

### 2.3 目录架构

```
AI安全哨兵/
├── docs/                           # 文档目录
│   ├── spec.md                     # 本开发指南
│   └── OPEN_SOURCE_INTEGRATION.md  # 开源模型集成说明
├── backend/                        # 后端服务
│   ├── detector.py                 # 传统CV检测引擎（HOG+HSV，备用）
│   ├── detector_dl.py              # YOLOv8深度学习检测引擎（核心）
│   ├── report_utils.py             # 报告生成工具（HTML/PDF/DOCX/XLSX/CSV）
│   ├── credentials_crypto.py       # 摄像头凭据加密（Fernet对称加密）
│   ├── model_db.py / model_db/     # SQLite数据库ORM层（11张表）
│   │   └── sentinel.db             # SQLite数据库文件
│   ├── admin_config.json           # 管理员密码哈希存储
│   ├── sentinel_config.json        # 大模型API配置（api_key/base_url/model）
│   ├── credentials.key             # 凭据加密密钥
│   ├── credentials.salt            # 凭据加密盐值
│   ├── requirements.txt            # Python依赖
│   ├── ppe_best.pt                 # YOLOv8 PPE检测模型
│   ├── imported_models/
│   │   └── construction_ppe.pt     # 建筑工地PPE检测模型
│   └── sentinel_config.json        # 默认DeepSeek配置
├── frontend/                       # 前端代码
│   ├── templates/
│   │   ├── index.html              # 主页面（监控大屏，8个Tab面板）
│   │   └── login.html              # 登录页（双栏布局+粒子动画）
│   └── static/
│       ├── css/
│       │   ├── style.css           # 主样式（赛博朋克暗色主题~4267行）
│       │   └── login.css           # 登录页样式
│       └── js/
│           ├── app.js              # 主交互逻辑（~3125行，含语音播报）
│           ├── login.js            # 登录页逻辑
│           └── chart.min.js        # Chart.js图表库
├── demo/                           # 演示与运行时目录
│   ├── uploads/                    # 上传文件目录
│   ├── results/                    # 检测结果输出
│   ├── samples/                    # PPE样本图片
│   ├── backups/                    # 数据库备份
│   └── runtime/output/doc/         # 报告文件输出
├── data/                           # 数据目录（预留）
│   └── 违规抓拍/向量库/模板文件
├── scripts/                        # 脚本目录（预留）
├── main.py                         # Flask应用主入口（~2800行）
├── start_server.py                 # 服务启动脚本（初始化检测引擎+大模型配置）
└── start.bat                       # Windows一键启动
```

---

## 三、功能需求与模块拆分

### 3.1 用户认证模块

#### 3.1.1 功能需求
- 支持管理员/普通用户双角色登录
- 首次启动自动生成随机12位Token密码，打印到控制台
- 密码使用 PBKDF2-HMAC-SHA256 派生存储（200,000次迭代）
- 兼容旧版MD5哈希并在验证通过后自动升级为PBKDF2
- Session-based认证，Cookie名 `ai_sentinel_session`，有效期24h（"记住我"延长至7天）
- `login_required` 装饰器保护非白名单路由，API路径返回401，页面路径重定向至 `/login`
- 暴力破解防护：同一用户名5次失败锁定15分钟
- 安全响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`CSP`、`Referrer-Policy`

#### 3.1.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/login` | 登录页面渲染 |
| POST | `/api/auth/login` | 用户登录（含暴力破解防护） |
| POST | `/api/auth/logout` | 注销登录 |
| GET | `/api/auth/check` | 检查登录状态 |

#### 3.1.3 关键实现
```python
# 密码哈希 - main.py
def _hash_password_pbkdf2(password, salt=None):
    if salt is None:
        salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 200_000)
    return base64.b64encode(dk).decode('ascii'), salt

# 暴力破解防护
_bruteforce_attempts = {}  # {username: [timestamp, ...]}
if len(attempts) >= 5 and (now - attempts[-1]) < 900:  # 15分钟冷却
    return jsonify({"error": "账户已临时锁定，请15分钟后再试"}), 429
```

---

### 3.2 AI哨兵智能体模块

#### 3.2.1 功能需求
- 基于大语言模型的工地安全知识咨询
- 支持流式输出（SSE推送，逐字渲染）和非流式两种模式
- 未配置大模型API时自动降级到本地规则引擎（关键词匹配）
- 检测上下文自动携带：最近一次检测的目标数量、告警数、检测明细
- 支持Markdown格式回复（代码块、加粗、列表等）
- 对话历史管理（最多保留10轮），支持"新建对话"和"清除历史"
- 6大核心能力：安全隐患排查、违规处置流程、TTS语音广播稿、PPE合规研判、开放式问答、语音指令处理

#### 3.2.2 本地语音指令（前端拦截，不调API）
| 指令 | 匹配关键词 | 行为 |
|------|-----------|------|
| 开启自动广播 | "开启自动广播"/"打开广播" | 设置 `autoBroadcastOn = true` |
| 关闭自动广播 | "关闭自动广播"/"停止广播" | 设置 `autoBroadcastOn = false` |
| 安全帽播报 | "播报安全帽提醒"/"安全帽播报" | 立即播报安全帽违规 |
| 反光衣播报 | "播报反光衣提醒"/"反光衣播报" | 立即播报反光衣违规 |

#### 3.2.3 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/sentinel/chat` | 智能体对话（非流式，JSON响应） |
| POST | `/api/sentinel/chat/stream` | 智能体对话（SSE流式输出，逐行JSON） |
| GET | `/api/sentinel/config` | 获取大模型配置 |
| POST | `/api/sentinel/config` | 更新大模型配置 |

#### 3.2.4 关键实现
```python
# 大模型调用 - main.py
def _sentinel_llm_call(messages, stream=False):
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model_name, "messages": messages, "stream": stream}
    resp = requests.post(f"{base_url}/chat/completions", json=payload, headers=headers, stream=stream)
    # 支持流式和非流式两种模式

# 本地规则引擎降级 - main.py
def _sentinel_local_reply(user_msg, context):
    # 关键词匹配：核查制度/整改流程/PPE合规/隐患排查/播报/TTS等
    for keyword, reply in _KNOWLEDGE_BASE.items():
        if keyword in user_msg:
            return reply
```

#### 3.2.5 系统提示词核心行为准则
1. 身份定位：建筑工地AI视觉巡检与安全管控超级智能体
2. 回复严谨可落地，贴合JGJ59等国标规范
3. 违规判定格式：违规依据 -> 处置建议 -> 整改期限
4. 高危隐患优先红色Markdown警示
5. 语音广播输出短小精悍的现场播报稿
6. 支持Markdown格式、流式输出

---

### 3.3 图像检测模块

#### 3.3.1 功能需求
- 支持上传图片（JPG/PNG）进行安全检测
- 支持通过URL分析图片
- 识别类别：工人、安全帽、反光衣、明火、烟雾、电线、积水、梯子、脚手架、安全标志等
- 违规类别：未佩戴安全帽、未穿反光衣、明火、烟雾、区域入侵
- 检测结果可视化：绿色框标注人员，红色框标注违规部位
- 支持违规部位"内框"标注（头部未戴帽框、躯干未穿反光衣框）
- 支持切换YOLOv8深度学习引擎和传统CV引擎（通过 `use_dl` 参数）
- 前端拖拽上传、扫描线动画、4步进度提示

#### 3.3.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/analyze` | 上传图片检测（支持 `use_dl` 参数切换引擎） |
| POST | `/api/analyze-url` | 通过URL检测 |
| GET | `/api/hsv-params` | 获取HSV颜色参数 |
| PUT | `/api/hsv-params` | 更新HSV颜色参数 |
| GET | `/api/status` | 检测引擎状态 |

#### 3.3.3 检测引擎架构（detector_dl.py）

**基于Ultralytics YOLOv8框架，采用双模型交叉验证：**

```
输入图像
  ├── YOLOv8 模型1: ppe_best.pt (10类PPE检测)
  ├── YOLOv8 模型2: construction_ppe.pt (10类建筑工地PPE检测)
  └── 合并结果 → NMS去重 → 跨模型验证 → 颜色确认 → 输出
```

**多模型加载策略：**
1. 环境变量 `AI_SENTINEL_MODEL_PATH` 指定路径（支持 `;` 分隔多个模型）
2. 自动搜索 `ppe_best.pt` > `imported_models/construction_ppe.pt` > `models/best.pt`
3. 兜底使用通用 `yolov8n.pt`

**检测逻辑特点：**
- **多模型交叉验证**（`_has_cross_model_support`）：同一检测框两个模型都确认才采信
- **PPE正负冲突检测**（`_has_positive_ppe_conflict`）：同一区域同时检测到helmet和no_helmet时标记冲突
- **模型+HSV双保险决策**：安全帽/反光衣综合YOLO输出和HSV颜色分析结果
- **NMS去重**：按类别分别做NMS，保留最佳检测框
- **自定义样本比对**：支持从数据库加载人工标注样本进行HSV特征相似度对比
- **独立场景启发式**：明火检测、危险边缘检测（Canny + 轮廓分析）

---

### 3.4 视频分析模块

#### 3.4.1 功能需求
- 支持上传视频文件（MP4/AVI/MOV/MKV等）
- 前端可配置分析间隔（1s/2s/3s/5s/10s）
- 异步任务模式：返回task_id，前端轮询进度
- 后端自动转码为H.264/AAC兼容MP4用于浏览器播放
- 违规帧自动截图保存，安全帧保存原图
- 前端展示：视频时长/FPS/分析帧数/告警帧数统计、帧图像切换、检测列表、时间线可视化

#### 3.4.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/analyze-video` | 上传视频分析，返回task_id |
| GET | `/api/video-progress/<task_id>` | 查询分析进度 |
| POST | `/api/video/extract-frames` | 提取视频帧（可指定间隔、最大帧数、质量） |

#### 3.4.3 关键实现
```python
# 视频分析线程 - main.py
def _video_analysis_thread(task_id, vpath, interval):
    cap = cv2.VideoCapture(vpath)
    # 1. 转码为浏览器兼容H.264 MP4
    compat_path, compat_url = _transcode_to_h264(vpath, RESULT_DIR)
    # 2. 按间隔抽帧检测
    step = max(1, int(fps * interval))
    while True:
        ret, frame = cap.read()
        if not ret: break
        if frame_idx % step == 0:
            r = analyze_image_dl(frame, draw=False)
            # 3. 违规帧画框保存，安全帧保存原图
```

---

### 3.5 摄像头监控模块

#### 3.5.1 功能需求
- 支持RTSP/RTMP/HTTP/USB四类摄像头接入
- 摄像头凭证加密存储（Fernet对称加密），API返回时自动脱敏为 `********`
- MJPEG实时视频流推送（带检测框标注）
- SSE事件流推送实时检测结果（每0.5s推送一次）
- 双线程架构：读帧线程（高频拉帧）+ 检测线程（按间隔推理）
- 违规去重机制：同一摄像头同类型违规5秒内不重复记录
- 首次发现违规时额外推送 `alert: true` + 结果图
- 摄像头断开时推送 `type: error` 事件
- 前端支持一键添加本地USB摄像头

#### 3.5.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/cameras` | 获取摄像头列表 |
| POST | `/api/cameras` | 新增摄像头 |
| GET | `/api/cameras/<id>` | 获取单个摄像头 |
| PUT | `/api/cameras/<id>` | 更新摄像头配置 |
| DELETE | `/api/cameras/<id>` | 删除摄像头 |
| POST | `/api/camera-start` | 启动摄像头实时检测 |
| POST | `/api/camera-stop` | 停止摄像头检测 |
| GET | `/api/camera-feed` | MJPEG实时视频流（`multipart/x-mixed-replace`） |
| GET | `/api/camera-events` | SSE事件推送（text/event-stream） |

#### 3.5.3 MJPEG视频流格式
```
Content-Type: multipart/x-mixed-replace; boundary=frame

--frame
Content-Type: image/jpeg
Content-Length: 12345

...JPEG binary data...
--frame
Content-Type: image/jpeg
Content-Length: 12346
...
```

#### 3.5.4 SSE事件格式
```
event: detection
data: {"detections": [...], "alert": true, "img": "data:image/jpeg;base64,..."}

event: error
data: {"error": "摄像头连接断开"}
```

---

### 3.6 自动语音广播模块

#### 3.6.1 功能需求
- 摄像头实时监控检测到违规时自动TTS语音播报
- 前端基于Web Speech API（`speechSynthesis`）实现
- 9种违规类型预制播报文案，支持智能合并（如安全帽+反光衣同时违规有专用句式）

#### 3.6.2 违规类型与播报文案映射
| 违规类型 | 播报文案 |
|---------|---------|
| 未佩戴安全帽 | "警告：检测到一位工人未佩戴安全帽，请立即佩戴！" |
| 未穿反光衣 | "警告：检测到一位工人未穿反光衣，请立即穿着！" |
| 明火 | "一级警报：检测到明火，请立即排查！" |
| 烟雾 | "一级警报：检测到烟雾，请注意消防安全！" |
| 危险边缘 | "警告：检测到危险边缘，请远离！" |
| 电线 | "警告：检测到裸露电线，请注意用电安全！" |
| 积水 | "警告：检测到场地积水，请注意防滑！" |
| 梯子 | "警告：检测到高处作业，请系好安全带！" |
| 脚手架 | "警告：检测到脚手架区域，请注意安全！" |

#### 3.6.3 广播机制
- **触发条件**：SSE推送的detection事件中检测到alert=true
- **去重冷却**：同一摄像头同一违规类型10秒冷却期（`broadcastCooldown`）
- **循环播报**：违规持续存在时循环播放，播报结束立即播放下一次
- **停止条件**：
  - 手动关闭广播开关
  - 镜头中无人（无person检测）-> 立即停止
  - 连续5秒无新违规 -> 认为已整改 -> 自动停止
  - 停止摄像头监控时
- **合并播报**：同一人员同时违反多项时智能合并文案

#### 3.6.4 前端关键代码
```javascript
// 自动广播触发 - app.js
function broadcastViolation(violationType) {
    const now = Date.now();
    const key = cameraId + '_' + violationType;
    if (now - broadcastCooldown[key] < 10000) return; // 10秒冷却
    broadcastCooldown[key] = now;
    
    const text = BROADCAST_SCRIPTS[violationType] || '检测到违规';
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = 'zh-CN';
    utterance.onend = () => {
        if (autoBroadcastOn && hasActiveViolations) {
            speechSynthesis.speak(utterance); // 循环播报
        }
    };
    speechSynthesis.speak(utterance);
}
```

---

### 3.7 违规记录与整改通知单模块

#### 3.7.1 功能需求
- 自动记录违规检测结果（时间、类型、截图、置信度、风险等级）
- 关联安全规范规则（rule_code）和国家标准（reference_standard）
- 支持违规记录状态流转（待整改→已整改）
- 违规图片支持局部放大（根据bbox裁剪工人局部特写）
- 生成整改通知单（PDF/Word/HTML格式）
- 支持批量生成整改通知单（单文件多页）
- 生成安全检查报告（PDF/Word/Excel/HTML）
- 导出实时分析报告（JSON/CSV/PDF/DOCX/XLSX/HTML）
- 已生成报告文件列表管理

#### 3.7.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/violation-records` | 违规记录列表（支持status/severity/rule_code过滤） |
| POST | `/api/violation-records/<id>/resolve` | 标记已整改（可附加整改备注） |
| GET | `/api/violation-records/<id>/zoom-image` | 查看违规截图（按bbox裁剪工人局部图） |
| POST | `/api/violation-records/clear` | 清空违规记录（需管理员密码验证） |
| GET/POST | `/api/reports/rectification-notice/<id>` | 单条整改通知单导出（HTML/PDF/DOCX） |
| GET/POST | `/api/reports/safety-check` | 安全检查报告（HTML/PDF/DOCX/XLSX） |
| GET/POST | `/api/reports/realtime-analysis` | 实时分析导出（JSON/CSV/PDF/DOCX/XLSX/HTML） |
| POST | `/api/reports/rectification-notices/batch` | 批量整改通知单导出（PDF/DOCX） |
| GET | `/api/reports/files` | 已生成报告文件列表 |
| GET | `/api/reports/config` | 报告配置查询 |

#### 3.7.3 报告生成工具（report_utils.py）
```python
# 支持的输出格式与函数
- 整改通知单HTML:     build_rectification_notice()
- 整改通知单PDF:      write_notice_pdf()
- 整改通知单Word:     write_notice_docx()
- 安全检查报告HTML:   build_safety_check_report()
- 安全检查报告PDF:    write_safety_report_pdf()
- 安全检查报告Word:   write_safety_report_docx()
- 安全检查报告Excel:  write_safety_report_xlsx()
- 批量通知单PDF:     write_batch_notice_pdf()
- 批量通知单Word:    write_batch_notice_docx()
- 分析导出CSV:       write_analysis_csv()
```

#### 3.7.4 整改通知单内容模板
- 项目名称 / 通知单编号
- 违规位置 / 违规类型 / 风险等级
- 规范条款（自动匹配JGJ59等国标）
- 整改责任人 / 整改期限（默认3天，环境变量 `AI_SENTINEL_DEADLINE_DAYS` 可配）
- 复查标准
- 违规人员特写裁剪图（在原图基础上扩展1.2倍裁剪）

#### 3.7.5 安全规范库自动匹配
```python
# report_utils.py - 根据违规类型自动匹配国标
def match_standard(violation_type):
    standards = {
        "未佩戴安全帽": ("GB 2811-2019", "头部防护-安全帽"),
        "未穿反光衣":   ("GB 20653-2006", "职业用反光衣"),
        "明火":         ("GB 50016-2014", "建筑防火规范"),
        "高空违规":     ("GB 6095-2021", "坠落防护-安全带"),
    }
    return standards.get(violation_type, ("JGJ 59-2011", "建筑施工安全检查标准"))
```

---

### 3.8 数据看板模块

#### 3.8.1 功能需求
- 4个统计卡片：检测总数、告警数量、检测目标数、今日检测数
- 近7天检测趋势折线图（5种违规类型各一条曲线）
- 安全评分圆环（A/B/C/D四级）+ 合规百分比
- 违规类型分布横向条形图（5种类型各自计数+百分比）
- 导出PDF/Excel报告按钮

#### 3.8.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/statistics` | 统计数据（含7天趋势、分类统计、安全评分） |
| GET | `/api/history` | 历史检测记录（含关联违规进度） |
| DELETE | `/api/history` | 清空历史（需管理员密码验证） |
| GET | `/api/system/status` | 系统状态（YOLO加载状态等） |
| GET | `/api/user/stats` | 用户统计数据 |

#### 3.8.3 前端图表实现
```javascript
// 近7天趋势折线图 - Chart.js
new Chart(ctx, {
    type: 'line',
    data: {
        labels: ['7天前','6天前',...,'今天'],
        datasets: violationsByType.map(type => ({
            label: type.name,
            data: type.dailyCounts,
            borderColor: type.color,
            fill: false
        }))
    }
});

// 安全评分圆环 - SVG动态绘制
// 偏移量 based on 合规率: offset = (合规率/100) * 周长
// A级 >= 90%, B级 >= 75%, C级 >= 60%, D级 < 60%

// 违规分布条形图 - 纯CSS实现 (div + 百分比宽度)
```

---

### 3.9 样本管理模块

#### 3.9.1 功能需求
- 支持上传PPE样本（安全帽/反光衣颜色样本）
- 上传时自动提取HSV特征向量并存储
- 基于HSV特征比对的个性化检测（YOLO检测引擎兜底策略）
- 样本启用/禁用管理
- 前端网格展示，支持按类型筛选

#### 3.9.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/ppe-samples` | 样本列表 |
| POST | `/api/ppe-samples` | 上传样本（自动提取HSV特征） |
| GET | `/api/ppe-samples/count` | 样本数量统计 |
| DELETE | `/api/ppe-samples/<id>` | 删除样本 |

---

### 3.10 管理员后台模块

#### 3.10.1 功能需求
- 清空违规记录（需密码验证）
- 清空检测历史
- 数据库备份
- 全量数据导出（JSON）
- 修改管理员密码（要求：8位+大小写+数字+特殊符）
- 系统配置面板（检测模式切换AI/CV、自动生成整改单开关）
- 系统状态展示（服务/YOLO模型/数据库/端口）

#### 3.10.2 API接口
| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/admin/verify-password` | 验证管理员密码（敏感操作前置） |
| POST | `/api/admin/change-password` | 修改密码（强度验证） |
| POST | `/api/admin/clear-violations` | 清空违规记录 |
| POST | `/api/admin/clear-history` | 清空检测历史 |
| POST | `/api/admin/backup-db` | 数据库备份 |
| POST | `/api/admin/export-all` | 全量数据导出为JSON |

---

## 四、UI设计规范

### 4.1 整体设计风格
- **主题**：赛博朋克暗色主题（监控大屏风格）
- **主色**：青色 `#00f0ff`（科技感高亮，用于边框、按钮、高亮文字）
- **背景**：深色 `#0a0e17`（全局背景）
- **卡片背景**：半透明磨砂玻璃效果 `rgba(17, 25, 45, 0.85)` + `backdrop-filter: blur(20px)`
- **卡片边框**：`rgba(0, 240, 255, 0.15)` 青色发光边框
- **强调色**：红色 `#ff4757`（违规告警）、绿色 `#00d68f`（安全合规）
- **粒子动画**：Canvas 80个浮动青色粒子，鼠标悬停有吸力效果

### 4.2 登录页布局
```
┌─────────────────────────────────────────────────────────┐
│  ┌──────────────┐  ┌────────────────────────────────┐   │
│  │  左栏：       │  │  右栏：                       │   │
│  │  系统Logo     │  │  登录表单                     │   │
│  │  (六边形盾牌+ │  │  · 用户名（带图标输入框）      │   │
│  │   十字瞄准)   │  │  · 密码（可见切换+图标）       │   │
│  │              │  │  · 记住我复选框                │   │
│  │  6条安全规范  │  │  · 忘记密码链接               │   │
│  │  · 密码安全   │  │  · 登录按钮（loading动画）     │   │
│  │  · 会话管理   │  │                              │   │
│  │  · 权限控制   │  └────────────────────────────────┘   │
│  │  · 数据保护   │                                      │
│  │  · 操作审计   │                                      │
│  │  · 访问控制   │                                      │
│  └──────────────┘                                      │
└─────────────────────────────────────────────────────────┘
```

### 4.3 主界面布局
```
┌──────────────────────────────────────────────────────────────┐
│  Header (64px): Logo脉冲发光 + 导航Tab + 状态指示器 + 用户菜单 │
├──────────────────────────────────────────────────────────────┤
│                                                              │
│  面板区（Tab切换，fadeIn动画0.4s）：                           │
│                                                              │
│  [AI哨兵]  左右两栏：聊天面板 + 能力说明卡片                    │
│  [图像检测] 左右两栏：拖拽上传 + 检测结果（画框图+统计+列表）    │
│  [视频分析] 左右两栏：上传+配置 + 进度+帧列表+时间线            │
│  [摄像头]   三栏：摄像头列表 + MJPEG流 + 实时检测结果           │
│  [违规记录] 左右分栏：筛选+分组列表 + 详情+操作+图片放大         │
│  [历史记录] 按日期分组列表 + 详情模态框                        │
│  [数据看板] 统计卡片 + 折线图 + 安全评分圆环 + 分布条形图       │
│  [样本管理] 筛选+统计卡片 + 上传区域 + 样本网格                 │
│                                                              │
├──────────────────────────────────────────────────────────────┤
│  Footer: 系统信息                                            │
└──────────────────────────────────────────────────────────────┘
```

### 4.4 响应式断点
| 断点 | 宽度 | 适配行为 |
|------|------|---------|
| 桌面大屏 | >1280px | 1400px最大宽度，三栏全展示 |
| 桌面 | >1024px | 正常三栏/双栏布局 |
| 平板 | >768px | 双栏变单栏，导航折叠 |
| 手机 | >480px | 单栏全宽，隐藏粒子动画 |
| 小屏 | ≤480px | 最小适配 |

### 4.5 检测结果可视化规范
- **人员大框**：绿色矩形框 + 标签"工人N"
- **违规信息标签**：红色背景标签，紧接人员标签显示
- **违规部位内框**：红色矩形框标注头部/躯干位置（根据姿势动态调整比例）
  - 站立时：头部占28%，躯干起始22%
  - 蹲着/弯腰时：头部占35%，躯干起始30%
- **安全帽检测框**：黄色矩形框
- **反光衣检测框**：青色矩形框
- **明火/危险边缘**：红色闪烁框

### 4.6 告警与通知规范
- **违规告警Toast**：右上角弹出，红色闪烁图标，5秒自动消失
- **状态指示器**：Header右侧绿色闪烁圆点 + "检测就绪"
- **AI哨兵状态**：绿色=在线 / 黄色=思考中 / 红色=异常
- **打字效果**：消息输入中三个跳动圆点动画

---

## 五、数据库设计

### 5.1 数据表总览（SQLite，共11张表）

数据库文件：`backend/models/sentinel.db`
ORM层：`backend/models/model_db.py`（`_init_tables()` 方法创建）

```sql
-- 1. 模型管理表
CREATE TABLE models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, version TEXT, type TEXT,
    class_names TEXT, conf_thresh REAL,
    is_active INTEGER DEFAULT 0,
    created_at TEXT
);

-- 2. 模型类别参数表
CREATE TABLE class_params (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id INTEGER, class_name TEXT,
    hsv_range TEXT, shape_constraints TEXT,
    FOREIGN KEY (model_id) REFERENCES models(id)
);

-- 3. 样本数据表（人工标注样本）
CREATE TABLE samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id INTEGER, img_path TEXT,
    bbox TEXT, features TEXT,
    created_at TEXT,
    FOREIGN KEY (model_id) REFERENCES models(id)
);

-- 4. PPE样本表（安全帽/反光衣颜色样本）
CREATE TABLE ppe_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT,                     -- 'helmet' 或 'vest'
    img_path TEXT,
    hsv_features TEXT,             -- JSON格式HSV特征向量
    is_active INTEGER DEFAULT 1,
    created_at TEXT
);

-- 5. 检测日志表
CREATE TABLE det_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER, img_path TEXT,
    result_img_base64 TEXT,        -- Base64结果图（大体积字段）
    created_at TEXT,
    FOREIGN KEY (session_id) REFERENCES detection_sessions(id)
);

-- 6. 检测会话表（核心）
CREATE TABLE detection_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    img_filename TEXT, img_path TEXT, result_img_path TEXT,
    img_width INTEGER, img_height INTEGER,
    total_detections INTEGER, total_alerts INTEGER,
    stats TEXT,                    -- 各类别统计JSON
    elapsed REAL,
    created_at TEXT
);

-- 7. 摄像头管理表（核心）
CREATE TABLE cameras (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, type TEXT DEFAULT 'http',  -- http/http_image/rtsp/usb
    url TEXT, username TEXT, password TEXT,  -- password: Fernet加密
    location TEXT, interval INTEGER DEFAULT 2,
    is_active INTEGER DEFAULT 0,
    created_at TEXT
);

-- 8. HSV参数表（预设11种默认参数）
CREATE TABLE class_hsv_params (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name TEXT,               -- 安全帽黄/白/蓝/红 反光衣绿/橙 明火 烟雾等
    hsv_lower TEXT, hsv_upper TEXT, -- HSV下界/上界JSON
    min_saturation REAL, area_ratio REAL,
    conf_weight REAL DEFAULT 1.0
);

-- 9. 安全规范规则表（预置6条规则）
CREATE TABLE safety_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_code TEXT,                -- 规则编号，如 PPE-001
    rule_name TEXT,                -- 规则名称
    description TEXT,              -- 规则描述
    severity TEXT,                 -- 风险等级: critical/high/medium
    category TEXT,                 -- 分类: PPE/fire/intrusion/high_altitude
    detection_type TEXT,           -- 检测类型
    reference_standard TEXT,       -- 引用国标
    corrective_action TEXT,        -- 整改措施
    violation_type TEXT            -- 违规类型
);

-- 10. 国家标准表（预置5条标准）
CREATE TABLE national_standards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    std_code TEXT,                 -- 标准编号
    std_name TEXT,                 -- 标准名称
    description TEXT,              -- 标准描述
    category TEXT                  -- 分类
);

-- 11. 违规记录表（核心）
CREATE TABLE violation_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER,
    image_path TEXT,               -- 违规抓拍图片路径
    violation_type TEXT,           -- 违规类型
    severity TEXT,                 -- 风险等级
    rule_code TEXT,                -- 关联安全规范规则
    reference_standard TEXT,       -- 引用国家标准
    bbox TEXT,                     -- 检测框坐标JSON
    status TEXT DEFAULT 'unresolved',  -- unresolved/resolved
    correction_note TEXT,          -- 整改说明
    resolved_at TEXT,
    created_at TEXT
);
```

### 5.2 预置数据

#### safety_rules 预置规则
| rule_code | rule_name | severity | category |
|-----------|-----------|----------|----------|
| PPE-001 | 安全帽佩戴 | critical | PPE |
| PPE-002 | 反光衣穿着 | critical | PPE |
| FIRE-001 | 明火检测 | critical | fire |
| FIRE-002 | 烟雾检测 | high | fire |
| INTRUSION-001 | 禁区入侵 | high | intrusion |
| HIGHALT-001 | 高空作业防护 | critical | high_altitude |

#### national_standards 预置标准
| std_code | std_name |
|----------|----------|
| GB 2811-2019 | 头部防护 安全帽 |
| GB 20653-2006 | 职业用反光衣 |
| GB 50016-2014 | 建筑防火规范 |
| JGJ 59-2011 | 建筑施工安全检查标准 |
| GB 6095-2021 | 坠落防护 安全带 |

---

## 六、配置管理

### 6.1 大模型配置（sentinel_config.json）
```json
{
    "api_key": "sk-...",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-v4-flash"
}
```
默认配置为 DeepSeek 模型，前端管理界面可在线修改。

### 6.2 管理员密码配置（admin_config.json）
```json
{
    "password_hash": "pbkdf2_sha256$200000$<salt>$<hash>"
}
```

### 6.3 环境变量配置
| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `OPENAI_API_KEY` | 大模型API密钥 | 空 |
| `OPENAI_BASE_URL` | 大模型API地址 | 空 |
| `OPENAI_MODEL` | 模型名称 | `gpt-4o-mini` |
| `AI_SENTINEL_COOKIE_SECURE` | HTTPS安全Cookie | false |
| `AI_SENTINEL_PROJECT_NAME` | 项目名称 | "AI安全哨兵施工现场智能巡检项目" |
| `AI_SENTINEL_RESPONSIBLE` | 默认整改责任人 | "现场安全负责人" |
| `AI_SENTINEL_DEADLINE_DAYS` | 整改期限天数 | 3 |
| `AI_SENTINEL_OUTPUT_DIR` | 报告输出目录 | `demo/runtime/output/doc` |
| `AI_SENTINEL_MODEL_PATH` | YOLO模型路径（支持`;`分隔多模型） | 空 |
| `AI_SENTINEL_ENABLE_SCENE_HEURISTICS` | 启用场景启发式检测 | false |
| `AI_SENTINEL_ENABLE_COLOR_FALLBACK` | 启用颜色兜底检测 | true |

---

## 七、安全机制

### 7.1 用户密码安全
- PBKDF2-HMAC-SHA256 哈希，200,000次迭代
- 首次启动生成随机12位Token密码
- 兼容旧MD5哈希，验证通过后自动升级为PBKDF2
- 修改密码要求：8位以上 + 大小写字母 + 数字 + 特殊符号

### 7.2 暴力破解防护
```python
_bruteforce_attempts = {}  # {username: [timestamp, ...]}
# 5次失败锁定15分钟
if len(attempts) >= 5 and (now - attempts[-1]) < 900:
    return jsonify({"error": "账户已临时锁定，请15分钟后再试"}), 429
```

### 7.3 摄像头凭据加密
- Fernet对称加密（`cryptography.fernet`）
- 密钥文件：`credentials.key` + `credentials.salt`
- 应用层口令 + PBKDF2派生最终密钥
- 文件权限限制（chmod 600）
- 加密失败回退为空串，不阻断业务流程
- 自动迁移历史明文密码

### 7.4 Web安全
- Session Cookie：HttpOnly + SameSite=Lax + Secure（可配）
- CSP内容安全策略
- X-Frame-Options: SAMEORIGIN（防点击劫持）
- X-Content-Type-Options: nosniff（防MIME嗅探）
- 统一500错误处理（不泄露内部异常堆栈）
- 文件上传大小限制50MB

---

## 八、部署与运行

### 8.1 环境要求
- Python 3.11+
- Windows 10/11（推荐）
- 4GB+ RAM（模型推理需要）
- 支持CUDA的GPU（可选，加速推理）

### 8.2 安装步骤
```bash
# 1. 创建虚拟环境
python -m venv .venv
.venv\Scripts\activate

# 2. 安装依赖
pip install -r backend/requirements.txt

# 3. 确保模型文件存在
#    backend/ppe_best.pt
#    backend/imported_models/construction_ppe.pt
```

### 8.3 启动服务
```bash
# 方式1：批处理一键启动（Windows）
start.bat

# 方式2：Python直接启动
python start_server.py
```
服务地址：http://127.0.0.1:5001
默认管理员密码：首次启动控制台输出随机12位Token

### 8.4 端口配置
- **固定端口5001**
- 修改端口：编辑 `start_server.py` 和 `start.bat`

### 8.5 打包发布
```bash
# 使用PyInstaller打包
pyinstaller docs/AI安全哨兵.spec --distpath dist --workpath build
```

---

## 九、开发规范

### 9.1 编码规范
- 所有代码注释、文档、输出内容统一使用**中文**
- Python文件头部：`# -*- coding: utf-8 -*-`
- 函数命名：`snake_case`
- 类命名：`PascalCase`
- 常量：`UPPER_SNAKE_CASE`

### 9.2 大模型对接规则
- 统一兼容OpenAI格式API
- 支持自定义填写模型地址、密钥
- 用于智能问答 + 流式对话
- 配置项存储于 `backend/sentinel_config.json`
- 未配置时自动降级到本地规则引擎

### 9.3 安全规范
- 摄像头密码使用Fernet对称加密存储
- 用户密码使用PBKDF2-HMAC-SHA256派生
- 敏感配置文件写入时限制权限
- 所有管理接口需密码验证前置
- 暴力破解防护：5次失败锁定15分钟

### 9.4 文件管理规范
- 新文件必须在项目文件夹内创建
- 检测结果输出至 `demo/results/`
- 报告文件输出至 `demo/runtime/output/doc/`
- 数据库备份至 `demo/backups/`
- 临时文件使用后及时清理

---

## 十、关键问题与解决方案

### 10.1 检测准确性优化

| 问题 | 原因 | 解决方案 |
|------|------|----------|
| 蹲着/弯腰工人漏检 | 宽高比过滤过严 | 放宽aspect至0.4~6.0 |
| 黄色安全帽误判为未戴 | 颜色检测未覆盖 | 增加黄色HSV范围检测 |
| 白色安全帽未识别 | 白色低饱和度特性 | 低饱和(s<40)+高亮度(v≥170)检测 |
| 棕色衣物误判为反光衣 | 模型误检vest | 白名单规则：颜色确认+高置信度双验证 |
| 挖掘机误判为工人 | PPE检测框未与人员关联 | PPE检测必须与worker框重叠才有效 |
| 双模型结果冲突 | 不同模型分类不一致 | 增加跨模型交叉验证+冲突检测机制 |

### 10.2 视频兼容性问题
- **问题**：OpenCV输出的MP4编码不被浏览器支持
- **解决**：使用imageio-ffmpeg转码为H.264/AAC MP4

### 10.3 中文乱码问题
- **问题**：Windows cmd中批处理中文显示乱码
- **解决**：start.bat使用GBK编码 + `chcp 936`

### 10.4 端口冲突问题
- **解决**：固定使用5001端口，避免与常见Flask默认5000端口冲突

### 10.5 实时流性能优化
- **问题**：高分辨率视频流检测延迟大
- **解决**：双线程架构（读帧+检测分离），非检测间隔复用上次结果持续画框
