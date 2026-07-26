# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, ".")

from main import app, _sentinel_load_config, detector_dl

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

app.run(host="0.0.0.0", port=5001, debug=False, use_reloader=False, threaded=True)
