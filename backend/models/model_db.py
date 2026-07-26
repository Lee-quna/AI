# -*- coding: utf-8 -*-
"""AI安全哨兵 - 模型参数数据库与检测记录管理"""
import sqlite3, json, os, sys
from datetime import datetime

# 兼容包内导入与外部导入两种情况
try:
    from backend.credentials_crypto import encrypt_password, decrypt_password, mask_password
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from credentials_crypto import encrypt_password, decrypt_password, mask_password

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sentinel.db")

class ModelDB:
    def __init__(self, db=None):
        self.db = db or DB
        self._init_tables()

    def _init_tables(self):
        with self.conn() as c:
            c.executescript("""CREATE TABLE IF NOT EXISTS models (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT, version TEXT, type TEXT,
                    class_names TEXT, conf_thresh REAL,
                    is_active INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS class_params (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    model_id INTEGER, class_name TEXT, label TEXT,
                    hsv_lower TEXT, hsv_upper TEXT,
                    min_area INTEGER, conf_weight REAL,
                    circ_min REAL, circ_max REAL,
                    ar_min REAL, ar_max REAL,
                    edge_min REAL, edge_max REAL,
                    pos_region TEXT, is_alert INTEGER, color TEXT
                );
                CREATE TABLE IF NOT EXISTS samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    img_path TEXT, class_name TEXT,
                    bx INTEGER, by INTEGER, bw INTEGER, bh INTEGER,
                    features TEXT, label INTEGER, confidence REAL,
                    is_correction INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS ppe_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    type TEXT NOT NULL,
                    img_path TEXT NOT NULL,
                    hsv_features TEXT,
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS det_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    img TEXT, img_path TEXT, result_img TEXT,
                    class_name TEXT, confidence REAL, bbox TEXT,
                    is_alert INTEGER,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS detection_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    img_filename TEXT, img_path TEXT, result_img_path TEXT,
                    img_width INTEGER, img_height INTEGER,
                    total_detections INTEGER, total_alerts INTEGER,
                    stats TEXT, elapsed REAL,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS cameras (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    type TEXT DEFAULT 'http',
                    url TEXT NOT NULL,
                    username TEXT DEFAULT '',
                    password TEXT DEFAULT '',
                    location TEXT DEFAULT '',
                    interval INTEGER DEFAULT 2,
                    is_active INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );

                CREATE TABLE IF NOT EXISTS class_hsv_params (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    class_name TEXT NOT NULL,
                    label TEXT,
                    hsv_lower TEXT NOT NULL,
                    hsv_upper TEXT NOT NULL,
                    min_saturation INTEGER DEFAULT 30,
                    min_area_ratio REAL DEFAULT 0.01,
                    conf_weight REAL DEFAULT 0.6,
                    is_alert INTEGER DEFAULT 0,
                    color TEXT DEFAULT "(0,255,0)",
                    pos_region TEXT DEFAULT "auto",
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS safety_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_code TEXT NOT NULL,
                    rule_name TEXT NOT NULL,
                    description TEXT,
                    severity TEXT DEFAULT 'medium',
                    category TEXT,
                    detection_type TEXT,
                    reference_standard TEXT,
                    corrective_action TEXT,
                    violation_type TEXT,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS national_standards (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    standard_code TEXT NOT NULL,
                    standard_name TEXT NOT NULL,
                    description TEXT,
                    effective_date TEXT,
                    category TEXT,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE IF NOT EXISTS violation_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER,
                    image_path TEXT,
                    violation_type TEXT,
                    severity TEXT,
                    rule_code TEXT,
                    reference_standard TEXT,
                    bbox TEXT,
                    status TEXT DEFAULT 'unresolved',
                    resolved_at TEXT,
                    created_at TEXT DEFAULT (datetime('now','localtime'))
                )""")
            c.commit()
        self._migrate_cameras_table()
        self._migrate_violation_records_table()
        self._migrate_violation_image_paths()
        self._seed_default_hsv()
        self._seed_default_rules()

    def _seed_default_hsv(self):
        with self.conn() as c:
            count = c.execute("SELECT COUNT(*) FROM class_hsv_params").fetchone()[0]
            if count > 0:
                return
            defaults = [
                ("helmet", "安全帽", "[[15,60,100],[35,255,255]]", "[[0,0,180],[180,25,255]]", 40, 0.03, 0.7, 0, "(0,255,255)", "head"),
                ("helmet_yellow", "安全帽(黄)", "[[20,80,120],[35,255,255]]", "[[0,0,0],[0,0,0]]", 50, 0.02, 0.75, 0, "(0,255,255)", "head"),
                ("helmet_white", "安全帽(白)", "[[0,0,180],[180,25,255]]", "[[0,0,0],[0,0,0]]", 60, 0.02, 0.7, 0, "(255,255,255)", "head"),
                ("helmet_blue", "安全帽(蓝)", "[[100,60,50],[130,200,200]]", "[[0,0,0],[0,0,0]]", 50, 0.02, 0.7, 0, "(255,0,0)", "head"),
                ("helmet_red", "安全帽(红)", "[[0,60,100],[10,255,255]]", "[[160,60,100],[179,255,255]]", 50, 0.02, 0.7, 0, "(0,0,255)", "head"),
                ("vest", "反光衣", "[[20,80,80],[45,255,255]]", "[[0,0,200],[180,30,255]]", 100, 0.05, 0.65, 0, "(255,255,0)", "torso"),
                ("vest_green", "反光衣(绿)", "[[35,80,80],[80,255,255]]", "[[0,0,0],[0,0,0]]", 100, 0.04, 0.65, 0, "(0,255,0)", "torso"),
                ("vest_orange", "反光衣(橙)", "[[5,100,100],[20,255,255]]", "[[0,0,0],[0,0,0]]", 100, 0.04, 0.65, 0, "(255,165,0)", "torso"),
                ("fire", "明火", "[[0,100,200],[10,255,255]]", "[[160,100,200],[179,255,255]]", 30, 0.005, 0.6, 1, "(0,0,255)", "full"),
                ("smoke", "烟雾", "[[0,0,100],[180,35,230]]", "[[90,10,80],[130,40,200]]", 20, 0.01, 0.55, 1, "(200,200,200)", "full"),
            ]
            for d in defaults:
                c.execute("INSERT INTO class_hsv_params (class_name, label, hsv_lower, hsv_upper, min_saturation, min_area_ratio, conf_weight, is_alert, color, pos_region) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", d)
            c.commit()
            print("[ModelDB] Seeded {} default HSV params".format(len(defaults)))

    def _seed_default_rules(self):
        with self.conn() as c:
            count = c.execute("SELECT COUNT(*) FROM safety_rules").fetchone()[0]
            if count > 0:
                return
            
            rules = [
                ("PPE-001", "安全帽佩戴", "进入施工现场的所有人员必须佩戴符合国家标准的安全帽", "high", "PPE", "helmet", "GB2811-2019", "立即停止作业，佩戴合格安全帽后方可继续", "未佩戴安全帽"),
                ("PPE-002", "反光衣穿着", "施工现场作业人员必须穿着具有反光标识的安全防护服", "medium", "PPE", "vest", "GB20653-2006", "立即停止作业，穿着反光衣后方可继续", "未穿反光衣"),
                ("FIRE-001", "明火检测", "施工现场严禁未经批准使用明火", "critical", "fire", "fire", "GB50016-2014", "立即报警并组织人员疏散，查明火源并扑灭", "违规明火"),
                ("FIRE-002", "烟雾检测", "检测到烟雾可能表示火灾隐患或有害气体泄漏", "critical", "fire", "smoke", "GB50016-2014", "立即排查烟雾来源，必要时启动应急预案", "烟雾隐患"),
                ("INTRUSION-001", "禁区入侵", "未经授权人员不得进入危险区域或禁止通行区域", "high", "intrusion", "person", "JGJ59-2011", "立即驱离入侵人员，设置明显警示标识", "禁区入侵"),
                ("HIGHALT-001", "高空作业防护", "高空作业人员必须佩戴安全带并正确使用", "critical", "high_altitude", "belt", "GB6095-2021", "立即停止高空作业，检查并正确佩戴安全带", "高空作业未系安全带"),
            ]
            for r in rules:
                c.execute("INSERT INTO safety_rules (rule_code, rule_name, description, severity, category, detection_type, reference_standard, corrective_action, violation_type) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", r)
            
            standards = [
                ("GB2811-2019", "头部防护 安全帽", "规定了安全帽的技术要求、检验规则、标识等", "2020-07-01", "PPE"),
                ("GB20653-2006", "职业用高可视性警示服", "规定了高可视性警示服的技术要求和测试方法", "2007-01-01", "PPE"),
                ("GB50016-2014", "建筑设计防火规范", "规定了建筑工程的防火设计要求", "2015-05-01", "fire"),
                ("JGJ59-2011", "建筑施工安全检查标准", "规定了建筑施工安全检查的内容和评分标准", "2012-07-01", "construction"),
                ("GB6095-2021", "坠落防护 安全带", "规定了安全带的技术要求、检验规则等", "2022-03-01", "high_altitude"),
            ]
            for s in standards:
                c.execute("INSERT INTO national_standards (standard_code, standard_name, description, effective_date, category) VALUES (?, ?, ?, ?, ?)", s)
            
            c.commit()
            print("[ModelDB] Seeded {} safety rules and {} national standards".format(len(rules), len(standards)))

    def conn(self):
        c = sqlite3.connect(self.db)
        c.row_factory = sqlite3.Row
        return c

    def get_class_params(self, class_name=None):
        with self.conn() as c:
            if class_name:
                rows = c.execute("SELECT * FROM class_hsv_params WHERE class_name=? OR label=? ORDER BY id", (class_name, class_name)).fetchall()
            else:
                rows = c.execute("SELECT * FROM class_hsv_params ORDER BY class_name, id").fetchall()
            return [dict(r) for r in rows]

    def update_class_params(self, param_id, **kwargs):
        allowed = ["hsv_lower","hsv_upper","min_saturation","min_area_ratio","conf_weight","is_alert","color","pos_region","label"]
        sets = []
        vals = []
        for k in kwargs:
            if k in allowed:
                sets.append(k + "=?")
                vals.append(kwargs[k])
        if not sets:
            return
        vals.append(param_id)
        with self.conn() as c:
            c.execute("UPDATE class_hsv_params SET " + ",".join(sets) + " WHERE id=?", vals)
            c.commit()

    def add_class_params(self, class_name, label, hsv_lower, hsv_upper, **kwargs):
        with self.conn() as c:
            c.execute("INSERT INTO class_hsv_params (class_name, label, hsv_lower, hsv_upper, min_saturation, min_area_ratio, conf_weight, is_alert, color, pos_region) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (class_name, label, json.dumps(hsv_lower), json.dumps(hsv_upper),
                       kwargs.get("min_saturation", 30), kwargs.get("min_area_ratio", 0.01),
                       kwargs.get("conf_weight", 0.6), kwargs.get("is_alert", 0),
                       kwargs.get("color", "(0,255,0)"), kwargs.get("pos_region", "auto")))
            c.commit()

    def save_detection_session(self, img_filename, img_path, result_img_path, img_width, img_height,
                               total_detections, total_alerts, stats, elapsed):
        with self.conn() as c:
            cur = c.cursor()
            cur.execute("INSERT INTO detection_sessions (img_filename, img_path, result_img_path, img_width, img_height, total_detections, total_alerts, stats, elapsed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (img_filename, img_path, result_img_path, img_width, img_height,
                       total_detections, total_alerts, json.dumps(stats) if stats else None, elapsed))
            c.commit()
            return cur.lastrowid

    def get_detection_sessions(self, limit=50, offset=0):
        with self.conn() as c:
            rows = c.execute("SELECT * FROM detection_sessions ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                if d["stats"]:
                    try: d["stats"] = json.loads(d["stats"])
                    except: pass
                result.append(d)
            return result

    def delete_detection_sessions(self, session_id=None):
        with self.conn() as c:
            if session_id:
                c.execute("DELETE FROM detection_sessions WHERE id=?", (session_id,))
            else:
                c.execute("DELETE FROM detection_sessions")
            c.commit()

    def get_statistics(self):
        with self.conn() as c:
            total = c.execute("SELECT COUNT(*) FROM detection_sessions").fetchone()[0] or 0
            alerts = c.execute("SELECT COALESCE(SUM(total_alerts),0) FROM detection_sessions").fetchone()[0] or 0
            dets = c.execute("SELECT COALESCE(SUM(total_detections),0) FROM detection_sessions").fetchone()[0] or 0
            today = datetime.now().strftime("%Y-%m-%d")
            today_count = c.execute("SELECT COUNT(*) FROM detection_sessions WHERE substr(created_at,1,10)=?", (today,)).fetchone()[0] or 0
            return {
                "total_sessions": total,
                "total_alerts": alerts,
                "total_detections": dets,
                "today_count": today_count,
            }

    def save_det_log(self, img_path, result_img_b64, class_name, confidence, bbox, is_alert):
        with self.conn() as c:
            c.execute("INSERT INTO det_log (img_path, result_img, class_name, confidence, bbox, is_alert) VALUES (?, ?, ?, ?, ?, ?)",
                      (img_path, result_img_b64, class_name, confidence, json.dumps(bbox), int(is_alert)))
            c.commit()

    def get_det_logs(self, limit=100):
        with self.conn() as c:
            rows = c.execute("SELECT * FROM det_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                if d["bbox"]:
                    try: d["bbox"] = json.loads(d["bbox"])
                    except: pass
                result.append(d)
            return result




    
    def _migrate_cameras_table(self):
        with self.conn() as c:
            existing = [row[1] for row in c.execute("PRAGMA table_info(cameras)").fetchall()]
            new_cols = {
                "type": "TEXT DEFAULT 'http'",
                "username": "TEXT DEFAULT ''",
                "password": "TEXT DEFAULT ''",
                "location": "TEXT DEFAULT ''",
            }
            for col_name, col_def in new_cols.items():
                if col_name not in existing:
                    c.execute(f"ALTER TABLE cameras ADD COLUMN {col_name} {col_def}")

            # 历史明文密码迁移：将未加密的 password 字段加密
            try:
                rows = c.execute("SELECT id, password FROM cameras WHERE password IS NOT NULL AND password != ''").fetchall()
                migrated = 0
                for row in rows:
                    pwd = row["password"]
                    # 已是 Fernet 密文则跳过
                    if isinstance(pwd, str) and pwd.startswith("gAAAA"):
                        continue
                    encrypted = encrypt_password(pwd)
                    if encrypted and encrypted != pwd:
                        c.execute("UPDATE cameras SET password=? WHERE id=?", (encrypted, row["id"]))
                        migrated += 1
                if migrated > 0:
                    print(f"[ModelDB] 已加密迁移 {migrated} 条摄像头密码")
            except Exception as exc:
                print(f"[ModelDB] 摄像头密码迁移异常：{exc}")
            c.commit()

    def _migrate_violation_records_table(self):
        """违规记录表结构迁移：补齐 correction_note 字段以支持整改说明。"""
        with self.conn() as c:
            existing = [row[1] for row in c.execute("PRAGMA table_info(violation_records)").fetchall()]
            if "correction_note" not in existing:
                c.execute("ALTER TABLE violation_records ADD COLUMN correction_note TEXT DEFAULT ''")
                print("[ModelDB] 已为 violation_records 添加 correction_note 字段")
            c.commit()

    def _migrate_violation_image_paths(self):
        """修复历史纯文件名 image_path 为绝对路径（视频分析历史数据兼容）。"""
        try:
            results_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                '..', 'demo', 'results'
            )
            results_dir = os.path.abspath(results_dir)
        except Exception:
            return
        if not os.path.isdir(results_dir):
            return
        with self.conn() as c:
            rows = c.execute("SELECT id, image_path FROM violation_records").fetchall()
            fixed = 0
            for row in rows:
                vid, ipath = row[0], row[1]
                if not ipath:
                    continue
                if os.path.isabs(ipath) and os.path.exists(ipath):
                    continue
                cand = os.path.join(results_dir, os.path.basename(ipath))
                if os.path.exists(cand):
                    c.execute("UPDATE violation_records SET image_path=? WHERE id=?", (cand, vid))
                    fixed += 1
            if fixed:
                c.commit()
                print(f"[ModelDB] 已修复 {fixed} 条违规记录的图片路径为绝对路径")

    def list_cameras(self):
        with self.conn() as c:
            rows = c.execute("SELECT id, name, type, url, username, password, location, interval, is_active, created_at FROM cameras ORDER BY id").fetchall()
            # 对外返回脱敏密码，避免明文经 API 泄露
            result = []
            for r in rows:
                d = dict(r)
                d["password"] = mask_password(d.get("password"))
                result.append(d)
            return result

    def get_camera(self, cam_id):
        with self.conn() as c:
            r = c.execute("SELECT id, name, type, url, username, password, location, interval, is_active, created_at FROM cameras WHERE id=?", (cam_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            d["password"] = mask_password(d.get("password"))
            return d

    def get_camera_decrypted(self, cam_id):
        """获取摄像头记录（含解密后的明文密码），仅供内部拉流使用，禁止直接返回 API。"""
        with self.conn() as c:
            r = c.execute("SELECT id, name, type, url, username, password, location, interval, is_active, created_at FROM cameras WHERE id=?", (cam_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            d["password"] = decrypt_password(d.get("password"))
            return d

    def add_camera(self, name, url, cam_type="http", username="", password="", location="", interval=2):
        encrypted_pwd = encrypt_password(password) if password else ""
        with self.conn() as c:
            c.execute("INSERT INTO cameras (name, type, url, username, password, location, interval) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (name, cam_type, url, username, encrypted_pwd, location, interval))
            c.commit()
            return c.execute("SELECT last_insert_rowid()").fetchone()[0]

    def delete_camera(self, cam_id):
        with self.conn() as c:
            c.execute("DELETE FROM cameras WHERE id=?", (cam_id,))
            c.commit()

    def update_camera(self, cam_id, name=None, cam_type=None, url=None, username=None, password=None, location=None, interval=None, is_active=None):
        with self.conn() as c:
            fields = []
            params = []
            if name is not None:
                fields.append("name=?")
                params.append(name)
            if cam_type is not None:
                fields.append("type=?")
                params.append(cam_type)
            if url is not None:
                fields.append("url=?")
                params.append(url)
            if username is not None:
                fields.append("username=?")
                params.append(username)
            if password is not None and password != "********" and password != "":
                # 跳过前端回传的脱敏占位符，仅在提交真实明文时更新
                fields.append("password=?")
                params.append(encrypt_password(password))
            if location is not None:
                fields.append("location=?")
                params.append(location)
            if interval is not None:
                fields.append("interval=?")
                params.append(interval)
            if is_active is not None:
                fields.append("is_active=?")
                params.append(is_active)
            if fields:
                params.append(cam_id)
                c.execute("UPDATE cameras SET " + ", ".join(fields) + " WHERE id=?", params)
                c.commit()
            return True

    def set_camera_active(self, cam_id, is_active=1):
        with self.conn() as c:
            c.execute("UPDATE cameras SET is_active=? WHERE id=?", (is_active, cam_id))
            c.commit()
            return True

    def get_safety_rules(self, category=None):
        with self.conn() as c:
            if category:
                rows = c.execute("SELECT * FROM safety_rules WHERE category=? ORDER BY rule_code", (category,)).fetchall()
            else:
                rows = c.execute("SELECT * FROM safety_rules ORDER BY rule_code").fetchall()
            return [dict(r) for r in rows]

    def get_safety_rule_by_code(self, rule_code):
        with self.conn() as c:
            r = c.execute("SELECT * FROM safety_rules WHERE rule_code=?", (rule_code,)).fetchone()
            return dict(r) if r else None

    def get_national_standards(self, category=None):
        with self.conn() as c:
            if category:
                rows = c.execute("SELECT * FROM national_standards WHERE category=? ORDER BY standard_code", (category,)).fetchall()
            else:
                rows = c.execute("SELECT * FROM national_standards ORDER BY standard_code").fetchall()
            return [dict(r) for r in rows]

    def save_violation_record(self, session_id, image_path, violation_type, severity, rule_code, reference_standard, bbox):
        with self.conn() as c:
            cur = c.cursor()
            cur.execute(
                "INSERT INTO violation_records (session_id, image_path, violation_type, severity, rule_code, reference_standard, bbox) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, image_path, violation_type, severity, rule_code, reference_standard, json.dumps(bbox) if bbox else None)
            )
            c.commit()
            return cur.lastrowid

    def get_violation_records(self, status=None, severity=None, rule_code=None, limit=50, offset=0):
        with self.conn() as c:
            query = "SELECT * FROM violation_records WHERE 1=1"
            params = []
            
            if status:
                query += " AND status=?"
                params.append(status)
            if severity:
                query += " AND severity=?"
                params.append(severity)
            if rule_code:
                query += " AND rule_code=?"
                params.append(rule_code)
            
            query += " ORDER BY id DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            
            rows = c.execute(query, params).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                if d["bbox"]:
                    try: d["bbox"] = json.loads(d["bbox"])
                    except: pass
                result.append(d)
            return result

    def resolve_violation(self, violation_id, correction_note=''):
        with self.conn() as c:
            c.execute("UPDATE violation_records SET status='resolved', resolved_at=datetime('now','localtime'), correction_note=? WHERE id=?", (correction_note, violation_id))
            c.commit()

    def clear_violation_records(self):
        with self.conn() as c:
            count = c.execute("SELECT COUNT(*) FROM violation_records").fetchone()[0] or 0
            c.execute("DELETE FROM violation_records")
            c.commit()
            return count
    
    def clear_violations(self):
        return self.clear_violation_records()
    
    def clear_history(self):
        with self.conn() as c:
            c.execute("DELETE FROM detection_sessions")
            c.execute("DELETE FROM det_log")
            c.commit()

    def get_violation_statistics(self):
        with self.conn() as c:
            total = c.execute("SELECT COUNT(*) FROM violation_records").fetchone()[0] or 0
            unresolved = c.execute("SELECT COUNT(*) FROM violation_records WHERE status='unresolved'").fetchone()[0] or 0
            critical = c.execute("SELECT COUNT(*) FROM violation_records WHERE severity='critical' AND status='unresolved'").fetchone()[0] or 0
            high = c.execute("SELECT COUNT(*) FROM violation_records WHERE severity='high' AND status='unresolved'").fetchone()[0] or 0
            
            today = datetime.now().strftime("%Y-%m-%d")
            today_count = c.execute("SELECT COUNT(*) FROM violation_records WHERE substr(created_at,1,10)=?", (today,)).fetchone()[0] or 0
            
            return {
                "total_violations": total,
                "unresolved_violations": unresolved,
                "critical_violations": critical,
                "high_violations": high,
                "today_violations": today_count,
            }

    def add_ppe_sample(self, sample_type, img_path, hsv_features=None):
        with self.conn() as c:
            cur = c.cursor()
            cur.execute("INSERT INTO ppe_samples (type, img_path, hsv_features) VALUES (?, ?, ?)",
                      (sample_type, img_path, json.dumps(hsv_features) if hsv_features else None))
            c.commit()
            return cur.lastrowid

    def get_ppe_samples(self, sample_type=None, is_active=True):
        with self.conn() as c:
            query = "SELECT * FROM ppe_samples WHERE is_active=?"
            params = [int(is_active)]
            if sample_type:
                query += " AND type=?"
                params.append(sample_type)
            query += " ORDER BY created_at DESC"
            rows = c.execute(query, params).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                if d["hsv_features"]:
                    try:
                        d["hsv_features"] = json.loads(d["hsv_features"])
                    except:
                        d["hsv_features"] = None
                result.append(d)
            return result

    def delete_ppe_sample(self, sample_id):
        with self.conn() as c:
            c.execute("DELETE FROM ppe_samples WHERE id=?", (sample_id,))
            c.commit()

    def get_ppe_sample_count(self):
        with self.conn() as c:
            helmet_count = c.execute("SELECT COUNT(*) FROM ppe_samples WHERE type='helmet' AND is_active=1").fetchone()[0] or 0
            vest_count = c.execute("SELECT COUNT(*) FROM ppe_samples WHERE type='vest' AND is_active=1").fetchone()[0] or 0
            return {
                "helmet": helmet_count,
                "vest": vest_count,
                "total": helmet_count + vest_count
            }

model_db = ModelDB()