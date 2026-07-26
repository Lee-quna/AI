# -*- coding: utf-8 -*-
"""AI安全哨兵功能自检脚本。"""
import json
import os
import sqlite3
import sys
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:5000"


def ok(name, condition, detail=""):
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {name} {detail}")
    if not condition:
        raise SystemExit(1)


def delete_violation(record_id):
    db = ROOT / "models" / "sentinel.db"
    with sqlite3.connect(str(db)) as conn:
        conn.execute("DELETE FROM violation_records WHERE id=?", (record_id,))
        conn.commit()


def current_violation_ids():
    db = ROOT / "models" / "sentinel.db"
    with sqlite3.connect(str(db)) as conn:
        return {row[0] for row in conn.execute("SELECT id FROM violation_records").fetchall()}


def main():
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))

    from models.model_db import model_db

    r = requests.get(BASE + "/api/status", timeout=10)
    ok("服务状态", r.status_code == 200 and r.json().get("status") == "running")

    img = ROOT / "samples" / "helmet_1783013174_9969b098.jpg"
    with img.open("rb") as f:
        r = requests.post(BASE + "/api/analyze", files={"image": ("helmet.jpg", f, "image/jpeg")}, timeout=60)
    data = r.json()
    ok("图像检测", data.get("status") == "success" and data.get("total_detections", 0) > 0 and data.get("result_image"))
    ok("误报检查", data.get("alert_count", 0) == 0, f"alert_count={data.get('alert_count')}")

    before_bad_ids = current_violation_ids()
    bad_img = ROOT / "samples" / "demo_violation_no_helmet.jpg"
    with bad_img.open("rb") as f:
        r = requests.post(BASE + "/api/analyze", files={"image": ("demo_violation_no_helmet.jpg", f, "image/jpeg")}, timeout=60)
    bad_data = r.json()
    ok("违规样例检测", bad_data.get("status") == "success" and bad_data.get("alert_count", 0) > 0 and bad_data.get("result_image"))
    bad_created_ids = current_violation_ids() - before_bad_ids

    video = ROOT / "samples" / "demo_site.mp4"
    with video.open("rb") as f:
        r = requests.post(BASE + "/api/analyze-video", files={"video": ("demo_site.mp4", f, "video/mp4")}, stream=True, timeout=90)
        final = None
        for line in r.iter_lines(decode_unicode=True):
            if line.startswith("data: "):
                item = json.loads(line[6:])
                if item.get("status") in ("complete", "error"):
                    final = item
                    break
    ok("视频分析", final and final.get("status") == "complete", str(final))

    cam_id = None
    r = requests.post(
        BASE + "/api/cameras",
        json={"name": "自检演示视频源", "url": "samples/demo_site.mp4", "type": "http_stream", "location": "本地演示", "interval": 1},
        timeout=10,
    )
    cam_id = r.json().get("id")
    ok("摄像头添加", r.status_code == 200 and cam_id, r.text[:120])
    r = requests.post(BASE + "/api/camera-start", json={"id": cam_id}, timeout=10)
    ok("摄像头启动", r.status_code == 200 and r.json().get("status") == "success")
    r = requests.post(BASE + "/api/camera-stop", json={"id": cam_id}, timeout=10)
    ok("摄像头停止", r.status_code == 200 and r.json().get("status") == "success")
    requests.delete(BASE + f"/api/cameras/{cam_id}", timeout=10)

    rid = model_db.save_violation_record(
        session_id=0,
        image_path="",
        violation_type="未佩戴安全帽",
        severity="high",
        rule_code="JGJ59-2011",
        reference_standard="JGJ59-2011 建筑施工安全检查标准",
        bbox={"x": 100, "y": 120, "w": 80, "h": 160},
    )
    try:
        checks = [
            ("单条PDF整改单", "GET", f"/api/reports/rectification-notice/{rid}?format=pdf", None),
            ("单条Word整改单", "GET", f"/api/reports/rectification-notice/{rid}?format=docx", None),
            ("批量PDF整改单", "POST", "/api/reports/rectification-notices/batch", {"ids": [rid], "format": "pdf"}),
            ("安全检查PDF报告", "GET", "/api/reports/safety-check?format=pdf", None),
            ("安全检查Excel报告", "GET", "/api/reports/safety-check?format=xlsx", None),
            ("实时分析CSV", "GET", "/api/reports/realtime-analysis?format=csv", None),
        ]
        for name, method, url, payload in checks:
            resp = requests.post(BASE + url, json=payload, timeout=30) if method == "POST" else requests.get(BASE + url, timeout=30)
            body = resp.json()
            ok(name, resp.status_code == 200 and body.get("status") == "success" and body.get("url"), body.get("filename", ""))
    finally:
        delete_violation(rid)
        for created_id in bad_created_ids:
            delete_violation(created_id)

    r = requests.get(BASE + "/api/reports/files", timeout=10)
    ok("报表文件列表", r.status_code == 200 and r.json().get("status") == "success")

    print("\n全部核心功能自检通过。")


if __name__ == "__main__":
    main()
