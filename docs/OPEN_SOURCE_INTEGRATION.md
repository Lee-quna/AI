# Open Source Integration

This project now includes two referenced open-source PPE projects under `third_party/`.

## Imported Projects

- `third_party/Construction-PPE-Detection`
  - Source: `Ansarimajid/Construction-PPE-Detection`
  - Useful parts: FastAPI structure, camera management, violation logging, alert handlers, Docker setup.
  - Real model copied into this project:
    - `imported_models/construction_ppe.pt`

- `third_party/ppe-detection`
  - Source: `AvazAsgarov/ppe-detection`
  - Useful parts: Streamlit dashboard, batch image analysis, video/webcam scripts, metrics helpers.
  - Note: its `models/ppe.pt` is a Git LFS pointer, not the real model file, so it was not used as a runnable model.

## Model Fusion

`detector_dl.py` now loads and fuses multiple PPE models by default:

1. `ppe_best.pt`
2. `imported_models/construction_ppe.pt`
3. `models/best.pt`, if present

Both active PPE models run on each image/frame. Their detections are merged, then same-type overlapping boxes are deduplicated with NMS. The original `yolov8n.pt` is only used as a fallback when no PPE model exists.

To add extra models to the fusion list, set `AI_SENTINEL_MODEL_PATH`. Multiple paths can be separated with the Windows path separator `;`.

```powershell
$env:AI_SENTINEL_MODEL_PATH = "C:\path\model_a.pt;C:\path\model_b.pt"
python start_server_5001.py
```

## Active Detection Rules

The app keeps these PPE violation standards:

- `NO-Hardhat` -> alert
- `NO-Safety Vest` -> alert

The app ignores `NO-Mask`; it is not displayed and does not count as a violation.

## Accuracy Tuning

The default mode is strict and model-based:

- Color-only PPE fallback is disabled.
- Fire and dangerous-edge heuristic detection is disabled.
- A worker is marked as violating only when a model explicitly detects `NO-Hardhat` or `NO-Safety Vest`.
- Low-confidence violation boxes are filtered more aggressively than normal PPE boxes.

Optional legacy heuristics can be enabled for experiments:

```powershell
$env:AI_SENTINEL_ENABLE_COLOR_FALLBACK = "true"
$env:AI_SENTINEL_ENABLE_SCENE_HEURISTICS = "true"
python start_server_5001.py
```
