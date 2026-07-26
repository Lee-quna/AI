# -*- coding: utf-8 -*-
"""AI安全哨兵 - YOLOv8深度学习检测引擎"""
import cv2
import numpy as np
import os
import base64
from collections import defaultdict
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont

CATEGORIES = {
    "person": {"label": "工人", "color": (0, 255, 0), "alert": False},
    "helmet": {"label": "安全帽", "color": (0, 255, 255), "alert": False},
    "vest":   {"label": "反光衣", "color": (255, 255, 0), "alert": False},
    "fire":   {"label": "明火",   "color": (0, 0, 255),   "alert": True},
    "edge":   {"label": "危险边缘", "color": (255, 0, 255), "alert": True},
}

def _to_python_type(value):
    if isinstance(value, np.integer):
        return int(value)
    elif isinstance(value, np.floating):
        return float(value)
    elif isinstance(value, np.bool_):
        return bool(value)
    elif isinstance(value, np.ndarray):
        return [_to_python_type(v) for v in value]
    elif isinstance(value, list):
        return [_to_python_type(v) for v in value]
    elif isinstance(value, dict):
        return {k: _to_python_type(v) for k, v in value.items()}
    return value

def _nms(detections, iou_threshold=0.5):
    if len(detections) == 0:
        return []
    
    boxes = np.array([d['bbox'] for d in detections])
    scores = np.array([d['confidence'] for d in detections])
    
    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 0] + boxes[:, 2]
    y2 = boxes[:, 1] + boxes[:, 3]
    
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        
        w = np.maximum(0.0, xx2 - xx1)
        h = np.maximum(0.0, yy2 - yy1)
        inter = w * h
        
        iou = inter / (areas[i] + areas[order[1:]] - inter)
        inds = np.where(iou <= iou_threshold)[0]
        order = order[inds + 1]
    
    return [detections[i] for i in keep]

class DetectorDL:
    def __init__(self):
        self.model = None
        self.models = []
        self.names = []
        self.model_path = None
        self.enable_scene_heuristics = os.environ.get("AI_SENTINEL_ENABLE_SCENE_HEURISTICS", "false").lower() == "true"
        self.enable_color_fallback = os.environ.get("AI_SENTINEL_ENABLE_COLOR_FALLBACK", "true").lower() == "true"
        self._load_model()
        self._history = []
        self._custom_samples = {'helmet': [], 'vest': []}
        self._load_custom_samples_from_db()
    
    def _load_model(self):
        try:
            from ultralytics import YOLO
            base_dir = os.path.dirname(__file__)
            configured_path = os.environ.get("AI_SENTINEL_MODEL_PATH")
            preferred_candidates = [
                os.path.join(base_dir, "ppe_best.pt"),
                os.path.join(base_dir, "imported_models", "construction_ppe.pt"),
                os.path.join(base_dir, "models", "best.pt"),
            ]
            if configured_path:
                preferred_candidates = configured_path.split(os.pathsep) + preferred_candidates

            fallback_candidates = [
                os.path.join(base_dir, "yolov8n.pt"),
            ]

            seen = set()
            load_paths = []
            for path in preferred_candidates:
                if not path:
                    continue
                full_path = os.path.abspath(path)
                if full_path in seen or not os.path.exists(full_path):
                    continue
                seen.add(full_path)
                load_paths.append(full_path)

            if not load_paths:
                for path in fallback_candidates:
                    full_path = os.path.abspath(path)
                    if os.path.exists(full_path):
                        load_paths.append(full_path)
                        break

            for path in load_paths:
                model = YOLO(path)
                self.models.append({
                    "path": path,
                    "model": model,
                    "names": model.names,
                })
                print(f"[DetectorDL] YOLOv8 loaded: {os.path.basename(path)}, {len(model.names)} classes")

            if self.models:
                primary = self.models[0]
                self.model = primary["model"]
                self.names = primary["names"]
                self.model_path = primary["path"]
        except Exception as e:
            print(f"[DetectorDL] YOLO load failed: {e}")

    def _class_name(self, cls_id, names=None):
        names = self.names if names is None else names
        if isinstance(names, dict):
            return str(names.get(cls_id, cls_id))
        if isinstance(names, (list, tuple)) and 0 <= cls_id < len(names):
            return str(names[cls_id])
        return str(cls_id)

    def _nms_by_type(self, detections, iou_threshold=0.45):
        grouped = defaultdict(list)
        for det in detections:
            grouped[det.get("type", "unknown")].append(det)
        merged = []
        for dets in grouped.values():
            merged.extend(_nms(dets, iou_threshold=iou_threshold))
        return merged

    def _min_conf_for_detection(self, det_type):
        thresholds = {
            "person": 0.40,
            "helmet": 0.45,
            "vest": 0.45,
            "no_helmet": 0.50,
            "no_vest": 0.50,
            "mask": 0.60,
            "cone": 0.55,
            "machinery": 0.55,
            "vehicle": 0.55,
        }
        return thresholds.get(det_type, 0.55)

    def _has_cross_model_support(self, detection, detections, overlap_threshold=0.2):
        # 放宽：alert类型检测只需一个模型支持即可保留，避免漏检
        if not detection.get("alert") or len(self.models) < 2:
            return True

        source_model = detection.get("source_model")
        det_type = detection.get("type")
        bbox = detection.get("bbox")
        for other in detections:
            if other is detection:
                continue
            if other.get("type") != det_type:
                continue
            if other.get("source_model") == source_model:
                continue
            if self._bbox_overlap(bbox, other.get("bbox", [0, 0, 0, 0])) >= overlap_threshold:
                return True
            if self._bbox_covered_by(bbox, other.get("bbox", [0, 0, 0, 0])) >= overlap_threshold:
                return True
            if self._bbox_covered_by(other.get("bbox", [0, 0, 0, 0]), bbox) >= overlap_threshold:
                return True
        # 放宽：即使没有跨模型支持也保留，避免漏检
        return True

    def _has_positive_ppe_conflict(self, detection, detections, overlap_threshold=0.35):
        conflict_types = {
            "no_vest": {"vest"},
            "no_helmet": {"helmet"},
        }
        positive_types = conflict_types.get(detection.get("type"))
        if not positive_types:
            return False

        bbox = detection.get("bbox")
        for other in detections:
            if other is detection:
                continue
            if other.get("type") not in positive_types:
                continue
            other_bbox = other.get("bbox", [0, 0, 0, 0])
            if self._bbox_overlap(bbox, other_bbox) >= overlap_threshold:
                return True
            if self._bbox_covered_by(bbox, other_bbox) >= overlap_threshold:
                return True
            if self._bbox_covered_by(other_bbox, bbox) >= overlap_threshold:
                return True
        return False

    def _ppe_detection_from_box(self, class_name, bbox, confidence):
        key = class_name.lower().replace("_", "-").strip()
        mapping = {
            "hardhat": ("helmet", "安全帽", False),
            "helmet": ("helmet", "安全帽", False),
            "safety vest": ("vest", "反光衣", False),
            "safety-vest": ("vest", "反光衣", False),
            "vest": ("vest", "反光衣", False),
            "mask": ("mask", "口罩", False),
            "safety cone": ("cone", "安全锥", False),
            "safety-cone": ("cone", "安全锥", False),
            "machinery": ("machinery", "机械设备", False),
            "vehicle": ("vehicle", "车辆", False),
            "no-hardhat": ("no_helmet", "未佩戴安全帽", True),
            "no helmet": ("no_helmet", "未佩戴安全帽", True),
            "no-helmet": ("no_helmet", "未佩戴安全帽", True),
            "no-safety vest": ("no_vest", "未穿反光衣", True),
            "no-safety-vest": ("no_vest", "未穿反光衣", True),
            "no vest": ("no_vest", "未穿反光衣", True),
            "no-vest": ("no_vest", "未穿反光衣", True),
        }
        if key not in mapping:
            return None
        det_type, label, alert = mapping[key]
        return {
            "type": det_type,
            "label": label,
            "bbox": bbox,
            "confidence": round(confidence, 2),
            "alert": alert,
        }

    def _ppe_overlaps_worker(self, ppe_bbox, worker_bbox):
        # PPE 检测必须在 worker bbox 内部或有实质重叠，才认为属于该工人
        px, py, pw, ph = worker_bbox
        ex, ey, ew, eh = ppe_bbox
        
        # PPE 中心必须落在 worker bbox 内
        cx, cy = ex + ew/2, ey + eh/2
        if not (px <= cx <= px + pw and py <= cy <= py + ph):
            return False
        
        # 同时要求有一定重叠面积比例
        covered = self._bbox_covered_by(ppe_bbox, worker_bbox)
        overlap = self._bbox_overlap(ppe_bbox, worker_bbox)
        return covered > 0.25 or overlap > 0.05
    
    def _ppe_position_valid_for_worker(self, ppe_type, ppe_bbox, worker_bbox):
        """检查 PPE 检测框位置是否合理：no_helmet 应在工人上半部分，no_vest/vest 在躯干区域"""
        px, py, pw, ph = worker_bbox
        ex, ey, ew, eh = ppe_bbox
        cy = ey + eh / 2
        worker_mid_y = py + ph * 0.5
        if ppe_type in ("no_helmet", "helmet"):
            # 头部检测必须在人体上半部分
            return cy < py + ph * 0.45
        elif ppe_type in ("no_vest", "vest"):
            # 反光衣/无反光衣 应在人体中部
            return py + ph * 0.10 < cy < py + ph * 0.85
        return True
    
    def _load_custom_samples_from_db(self):
        try:
            import sqlite3, json, os
            db_path = os.path.join(os.path.dirname(__file__), "models", "sentinel.db")
            if not os.path.exists(db_path):
                return
            
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            
            rows = c.execute("SELECT type, hsv_features FROM ppe_samples WHERE is_active=1").fetchall()
            
            self._custom_samples = {'helmet': [], 'vest': []}
            for r in rows:
                s_type = r['type']
                features = r['hsv_features']
                if features:
                    try:
                        self._custom_samples[s_type].append(json.loads(features))
                    except:
                        pass
            
            conn.close()
            print(f"[DetectorDL] Loaded {len(self._custom_samples['helmet'])} helmet samples, {len(self._custom_samples['vest'])} vest samples")
        except Exception as e:
            print(f"[DetectorDL] Load custom samples failed: {e}")
    
    def load_custom_samples(self):
        self._load_custom_samples_from_db()
    
    def _compare_hsv_features(self, roi_hsv, sample_features):
        try:
            h, s, v = cv2.split(roi_hsv)
            
            h_mean = float(np.mean(h))
            s_mean = float(np.mean(s))
            v_mean = float(np.mean(v))
            h_std = float(np.std(h))
            s_std = float(np.std(s))
            v_std = float(np.std(v))
            
            h_hist = cv2.calcHist([h], [0], None, [18], [0, 180]).flatten().tolist()
            s_hist = cv2.calcHist([s], [0], None, [8], [0, 256]).flatten().tolist()
            v_hist = cv2.calcHist([v], [0], None, [8], [0, 256]).flatten().tolist()
            
            score = 0
            weight_sum = 0
            
            score += abs(h_mean - sample_features['h_mean']) * 0.15
            score += abs(s_mean - sample_features['s_mean']) * 0.15
            score += abs(v_mean - sample_features['v_mean']) * 0.15
            weight_sum += 0.45
            
            score += abs(h_std - sample_features['h_std']) * 0.08
            score += abs(s_std - sample_features['s_std']) * 0.08
            score += abs(v_std - sample_features['v_std']) * 0.08
            weight_sum += 0.24
            
            for i in range(len(h_hist)):
                score += abs(h_hist[i] - sample_features['h_hist'][i]) * 0.002
            weight_sum += 0.036
            
            for i in range(len(s_hist)):
                score += abs(s_hist[i] - sample_features['s_hist'][i]) * 0.002
            weight_sum += 0.016
            
            for i in range(len(v_hist)):
                score += abs(v_hist[i] - sample_features['v_hist'][i]) * 0.002
            weight_sum += 0.016
            
            if weight_sum == 0:
                return 0.0
            
            distance = score / weight_sum
            similarity = max(0.0, 1.0 - distance / 150.0)
            
            return similarity
        except Exception:
            return 0.0
    
    def is_ready(self):
        return self.model is not None
    
    def _detect_helmet_color(self, img, bbox):
        x, y, w, h = bbox
        roi = img[y:y+h, x:x+w]
        if roi.size == 0:
            return False
        
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        
        if self._custom_samples['helmet']:
            max_similarity = 0
            for sample in self._custom_samples['helmet']:
                similarity = self._compare_hsv_features(hsv, sample)
                max_similarity = max(max_similarity, similarity)
            if max_similarity > 0.45:
                return True
        
        h, s, v = cv2.split(hsv)
        
        sat_mask = s > 30
        
        color_ranges = [
            ([15, 50, 80],   [45, 255, 255]),  # yellow helmet (wider)
            ([95, 50, 60],   [135, 255, 255]),  # blue helmet
            ([155, 60, 80],  [180, 255, 255]),  # red helmet
            ([0, 60, 80],    [10, 255, 255]),   # red/low-orange helmet
        ]
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            mask = cv2.inRange(hsv, lower, upper)
            combined = cv2.bitwise_or(combined, mask)
        
        # 白色安全帽检测：低饱和度(s<40) + 高亮度(v>=170)
        white_mask = cv2.bitwise_and(
            (s < 40).astype(np.uint8) * 255,
            (v >= 170).astype(np.uint8) * 255
        )
        combined = cv2.bitwise_or(combined, white_mask)
        
        combined = cv2.bitwise_and(combined, sat_mask.astype(np.uint8) * 255)
        # 白色区域不受饱和度限制
        combined = cv2.bitwise_or(combined, white_mask)
        
        ratio = np.sum(combined > 0) / max(combined.size, 1)
        if ratio <= 0.08:
            return False
        
        # 要求存在一块较大连通区域
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(combined, connectivity=8)
        roi_area = max(combined.size, 1)
        for i in range(1, num_labels):
            if stats[i, cv2.CC_STAT_AREA] / roi_area > 0.015:
                return True
        return False
    
    def _detect_vest_color(self, img, bbox):
        x, y, w, h = bbox
        roi = img[y:y+h, x:x+w]
        if roi.size == 0:
            return False
        
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        h_ch, s_ch, v_ch = cv2.split(hsv)
        rh, rw = roi.shape[:2]
        roi_area = max(rh * rw, 1)
        
        if self._custom_samples['vest']:
            max_similarity = 0
            for sample in self._custom_samples['vest']:
                similarity = self._compare_hsv_features(hsv, sample)
                max_similarity = max(max_similarity, similarity)
            if max_similarity > 0.45:
                return True
        
        # 策略1：检测高亮水平反光条带（核心特征）
        # 降低亮度阈值以适配普通光照视频
        stripe_color_ranges = [
            ([15, 40, 80],   [35, 255, 255]),  # 黄/橙黄反光条
            ([35, 30, 80],   [90, 255, 255]),  # 荧光绿/黄绿反光条
            ([5, 50, 100],   [20, 255, 255]),  # 橙色/红橙高亮反光条
        ]

        stripe_mask = np.zeros((rh, rw), dtype=np.uint8)
        for lo, hi in stripe_color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            m = cv2.inRange(hsv, lower, upper)
            stripe_mask = cv2.bitwise_or(stripe_mask, m)

        k_small = np.ones((3, 3), np.uint8)
        stripe_mask = cv2.morphologyEx(stripe_mask, cv2.MORPH_OPEN, k_small)
        stripe_mask = cv2.morphologyEx(stripe_mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))

        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(stripe_mask, connectivity=8)
        found_stripe = False
        for i in range(1, num_labels):
            sx, sy, sw, sh, sarea = stats[i]
            if sarea < 25:
                continue
            if sh == 0 or sw == 0:
                continue
            aspect = sw / max(sh, 1)
            if aspect >= 1.8 and sw >= rw * 0.18 and sarea / roi_area > 0.005:
                found_stripe = True
                break

        if found_stripe:
            return True

        # 策略2：兜底检测高饱和橙/黄/绿色工作服主体
        # 提高饱和度下限到 60、亮度下限到 80，避免浅色T恤被误判为反光衣
        body_color_ranges = [
            ([8, 60, 80],   [25, 255, 240]),   # 橙色工作服
            ([20, 60, 80],  [40, 255, 240]),   # 黄色工作服
            ([35, 60, 80],  [95, 255, 240]),   # 荧光绿/黄绿色工作服
        ]

        body_mask = np.zeros((rh, rw), dtype=np.uint8)
        for lo, hi in body_color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            m = cv2.inRange(hsv, lower, upper)
            body_mask = cv2.bitwise_or(body_mask, m)

        k_med = np.ones((5, 5), np.uint8)
        body_mask = cv2.morphologyEx(body_mask, cv2.MORPH_OPEN, k_med)
        body_mask = cv2.morphologyEx(body_mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))

        body_ratio = np.sum(body_mask > 0) / roi_area
        if body_ratio > 0.18:
            num_labels2, labels2, stats2, _ = cv2.connectedComponentsWithStats(body_mask, connectivity=8)
            for i in range(1, num_labels2):
                if stats2[i, cv2.CC_STAT_AREA] / roi_area > 0.10:
                    return True
        
        return False
    
    def _detect_dangerous_edge(self, img):
        results = []
        
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        
        edges = cv2.Canny(blurred, 80, 200, apertureSize=3)
        
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        dilated = cv2.dilate(edges, kernel, iterations=1)
        
        contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < 2000:
                continue
            
            x, y, w, h = cv2.boundingRect(contour)
            
            if w < 50 or h < 50:
                continue
            
            img_h, img_w = img.shape[:2]
            if x <= 5 or y <= 5 or x + w >= img_w - 5 or y + h >= img_h - 5:
                continue
            
            aspect_ratio = float(w) / h
            
            if aspect_ratio < 0.1 or aspect_ratio > 10:
                continue
            
            perimeter = cv2.arcLength(contour, True)
            if perimeter == 0:
                continue
            circularity = 4 * np.pi * area / (perimeter * perimeter)
            
            if circularity > 0.3:
                continue
            
            results.append({
                'bbox': [x, y, w, h],
                'confidence': min(0.7, max(0.5, area / 10000))
            })
        
        return results
    
    def _detect_fire(self, img):
        results = []
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        
        sat_mask = s > 100
        
        color_ranges = [
            ([0, 150, 230], [8, 255, 255]),
            ([170, 150, 230], [179, 255, 255]),
        ]
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            mask = cv2.inRange(hsv, lower, upper)
            combined = cv2.bitwise_or(combined, mask)
        
        combined = cv2.bitwise_and(combined, sat_mask.astype(np.uint8) * 255)
        
        kernel = np.ones((3, 3), np.uint8)
        combined = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel, iterations=1)
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8), iterations=2)
        
        cnts, _ = cv2.findContours(combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        img_h, img_w = img.shape[:2]
        
        for c in cnts:
            area = cv2.contourArea(c)
            min_area = int(img_h * img_w * 0.005)
            max_area = int(img_h * img_w * 0.85)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            ratio = area / (bw * bh)
            
            if ratio < 0.2:
                continue
            
            avg_v = np.mean(v[y:y + bh, x:x + bw])
            if avg_v < 150:
                continue
            
            confidence = min(0.9, 0.6 + min(area / (img_h * img_w * 0.1), 0.15) + min(ratio * 0.2, 0.15))
            
            results.append({
                'bbox': [x, y, bw, bh],
                'confidence': round(confidence, 2)
            })
        
        return results
    
    def _detect_smoke(self, img):
        results = []
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        color_ranges = [
            ([0, 0, 100], [180, 35, 230]),
            ([90, 10, 80], [130, 40, 200]),
        ]
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            mask = cv2.inRange(hsv, lower, upper)
            combined = cv2.bitwise_or(combined, mask)
        
        _, dark = cv2.threshold(gray, 60, 255, cv2.THRESH_BINARY_INV)
        combined = cv2.bitwise_and(combined, cv2.bitwise_not(dark))
        
        kernel = np.ones((5, 5), np.uint8)
        combined = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel, iterations=2)
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8), iterations=3)
        
        cnts, _ = cv2.findContours(combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        img_h, img_w = img.shape[:2]
        
        for c in cnts:
            area = cv2.contourArea(c)
            min_area = int(img_h * img_w * 0.01)
            max_area = int(img_h * img_w * 0.9)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            
            edges = cv2.Canny(gray, 25, 80)
            edge_ratio = np.sum(edges[y:y + bh, x:x + bw] > 0) / max(bw * bh, 1)
            
            if edge_ratio > 0.12:
                continue
            
            confidence = min(0.92, 0.55 + min(area / (img_h * img_w * 0.3), 0.15))
            
            results.append({
                'bbox': [x, y, bw, bh],
                'confidence': round(confidence, 2)
            })
        
        return results
    

    def _detect_standalone_ppe(self, img):
        """Detect visible helmet/vest objects when no worker is detected."""
        h, w = img.shape[:2]
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        targets = [
            ("helmet", "安全帽", [(np.array([15, 70, 80]), np.array([38, 255, 255]))], 0.01, (0, 255, 255)),
            ("vest", "反光衣", [(np.array([0, 80, 80]), np.array([24, 255, 255])), (np.array([24, 60, 120]), np.array([45, 255, 255]))], 0.012, (255, 180, 0)),
        ]
        detections = []
        for typ, label, ranges, min_ratio, color in targets:
            mask = np.zeros((h, w), dtype=np.uint8)
            for lower, upper in ranges:
                mask = cv2.bitwise_or(mask, cv2.inRange(hsv, lower, upper))
            kernel = np.ones((7, 7), np.uint8)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in contours:
                area = cv2.contourArea(c)
                if area < h * w * min_ratio:
                    continue
                x, y, bw, bh = cv2.boundingRect(c)
                if bw < 30 or bh < 30:
                    continue
                ratio = area / max(1, bw * bh)
                if ratio < 0.22:
                    continue
                detections.append({
                    "type": typ,
                    "label": label,
                    "bbox": [int(x), int(y), int(bw), int(bh)],
                    "confidence": round(min(0.92, 0.58 + ratio * 0.35), 2),
                    "alert": False,
                })
        return _nms(detections, iou_threshold=0.35)

    def detect(self, path_or_img, conf_thresh=0.5):
        result = {
            "status": "success", "detections": [],
            "image_size": {"width": 0, "height": 0},
            "total_detections": 0, "alert_count": 0,
            "image_filename": "",
            "workers": []
        }
        
        if not self.is_ready():
            result["status"] = "error"
            result["message"] = "模型未加载"
            return result
        
        try:
            if isinstance(path_or_img, np.ndarray):
                img = path_or_img
                result["image_filename"] = "frame"
            else:
                arr = np.fromfile(path_or_img, dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                result["image_filename"] = os.path.basename(path_or_img)
            if img is None:
                result["status"] = "error"
                result["message"] = "无法读取图片"
                return result
            
            h, w = img.shape[:2]
            result["image_size"] = {"width": w, "height": h}
            
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            gray = clahe.apply(gray)
            
            workers = []
            ppe_detections = []
            ppe_support_detections = []

            for model_info in self.models:
                pred = model_info["model"].predict(img, conf=0.15, iou=0.6, verbose=False)[0]
                model_name = os.path.basename(model_info["path"])

                for box in pred.boxes:
                    cls_id = int(box.cls[0])
                    conf = float(box.conf[0])
                    x1, y1, x2, y2 = map(int, box.xyxy[0])
                    bw, bh = x2 - x1, y2 - y1
                    class_name = self._class_name(cls_id, model_info["names"])
                    class_key = class_name.lower().replace("_", "-").strip()
                    
                    if class_key == "person" and conf >= 0.25 and bh >= 40 and bw >= 30:
                        area_ratio = (bw * bh) / (w * h)
                        aspect = bh / max(bw, 1)
                        # 放宽宽高比适配蹲着/弯腰的工人，支持 0.5（宽>高，蹲着）~5.0（站着）
                        if area_ratio < 0.7 and area_ratio > 0.001 and 0.4 <= aspect <= 6.0:
                            workers.append({
                                'bbox': [x1, y1, bw, bh],
                                'confidence': round(conf, 2),
                                'source_model': model_name
                            })
                        continue

                    ppe_det = self._ppe_detection_from_box(class_name, [x1, y1, bw, bh], conf)
                    if ppe_det:
                        ppe_det["source_model"] = model_name
                        if conf >= 0.25:
                            ppe_support_detections.append(ppe_det)
                        if conf >= self._min_conf_for_detection(ppe_det["type"]):
                            ppe_detections.append(ppe_det)
            
            workers = _nms(workers, iou_threshold=0.5)
            ppe_detections = [
                det for det in ppe_detections
                if self._has_cross_model_support(det, ppe_detections)
                and not self._has_positive_ppe_conflict(det, ppe_support_detections)
            ]
            ppe_detections = self._nms_by_type(ppe_detections, iou_threshold=0.45)
            
            for person in workers:
                px, py, pw, ph = person['bbox']
                person_aspect = ph / max(pw, 1)
                
                # 根据姿势动态调整：蹲着/弯腰(aspect<1.0)时头部占比更大，躯干区域也调整
                if person_aspect < 1.0:
                    head_ratio = 0.35
                    torso_start_ratio = 0.30
                    torso_h_ratio = 0.50
                else:
                    head_ratio = 0.28
                    torso_start_ratio = 0.22
                    torso_h_ratio = 0.50
                
                head_y = py + int(ph * 0.02)
                head_h = max(10, int(ph * head_ratio))
                head_x = px + int(pw * 0.15)
                head_w = max(10, int(pw * 0.70))
                
                # 躯干区域
                torso_y = py + int(ph * torso_start_ratio)
                torso_h = max(15, int(ph * torso_h_ratio))
                torso_x = px + int(pw * 0.15)
                torso_w = max(10, int(pw * 0.70))
                
                related_ppe = [
                    d for d in ppe_detections
                    if self._ppe_overlaps_worker(d["bbox"], person["bbox"])
                    and self._ppe_position_valid_for_worker(d["type"], d["bbox"], person["bbox"])
                ]
                
                model_no_helmet = [d for d in related_ppe if d["type"] == "no_helmet"]
                model_no_vest = [d for d in related_ppe if d["type"] == "no_vest"]
                model_has_helmet_dets = [d for d in related_ppe if d["type"] == "helmet"]
                model_has_vest_dets = [d for d in related_ppe if d["type"] == "vest"]
                model_has_helmet = len(model_has_helmet_dets) > 0
                model_has_vest = len(model_has_vest_dets) > 0
                
                color_has_helmet = False
                color_has_vest = False
                if self.enable_color_fallback:
                    color_has_helmet = self._detect_helmet_color(img, [head_x, head_y, head_w, head_h])
                    color_has_vest = self._detect_vest_color(img, [torso_x, torso_y, torso_w, torso_h])

                no_helmet_conf = max((d["confidence"] for d in model_no_helmet), default=0)
                has_helmet_conf = max((d["confidence"] for d in model_has_helmet_dets), default=0)
                no_vest_conf = max((d["confidence"] for d in model_no_vest), default=0)
                has_vest_conf = max((d["confidence"] for d in model_has_vest_dets), default=0)

                has_helmet = False
                if model_has_helmet and color_has_helmet:
                    has_helmet = True
                elif model_has_helmet and has_helmet_conf >= 0.85:
                    has_helmet = True
                elif model_no_helmet and color_has_helmet and no_helmet_conf < 0.70:
                    has_helmet = True
                elif not model_has_helmet and not model_no_helmet and color_has_helmet:
                    has_helmet = True
                else:
                    has_helmet = False

                has_vest = False
                if model_has_vest and color_has_vest:
                    has_vest = True
                elif model_has_vest and has_vest_conf >= 0.85:
                    has_vest = True
                elif model_no_vest and color_has_vest and no_vest_conf < 0.70:
                    has_vest = True
                elif not model_has_vest and not model_no_vest and color_has_vest:
                    has_vest = True
                else:
                    has_vest = False

                alert_reasons = []
                violation_boxes = []
                if not has_helmet:
                    alert_reasons.append("未佩戴安全帽")
                    violation_boxes.append({
                        "type": "no_helmet",
                        "label": "未佩戴安全帽",
                        "bbox": [head_x, head_y, head_w, head_h],
                        "confidence": no_helmet_conf if no_helmet_conf > 0 else person['confidence']
                    })
                if not has_vest:
                    alert_reasons.append("未穿反光衣")
                    violation_boxes.append({
                        "type": "no_vest",
                        "label": "未穿反光衣",
                        "bbox": [torso_x, torso_y, torso_w, torso_h],
                        "confidence": no_vest_conf if no_vest_conf > 0 else person['confidence']
                    })
                
                max_violation_conf = max((v["confidence"] for v in violation_boxes), default=0)
                
                worker = {
                    "bbox": person['bbox'],
                    "confidence": person['confidence'],
                    "has_helmet": has_helmet,
                    "has_vest": has_vest,
                    "compliant": len(alert_reasons) == 0,
                    "alert": len(alert_reasons) > 0,
                    "alert_type": "、".join(alert_reasons) if alert_reasons else None,
                    "violation_boxes": violation_boxes,
                    "violation_confidence": max_violation_conf
                }
                
                result["workers"].append(worker)
                
                is_violation = len(alert_reasons) > 0
                person_label = worker['alert_type'] if is_violation else '工人'
                result["detections"].append({
                    "type": "person", "label": person_label,
                    "bbox": person['bbox'],
                    "confidence": person['confidence'],
                    "alert": is_violation,
                    "severity": "high" if is_violation else "info",
                    "worker_idx": len(result["workers"]),
                    "alert_type": worker['alert_type'],
                    "violation_confidence": max_violation_conf,
                    "violation_boxes": violation_boxes
                })
            
            if len(result["workers"]) == 0:
                # 没有检测到工人时，如果有 PPE 误检也不单独输出
                pass
            else:
                # 只输出 person 框，安全帽/反光衣信息已合并到 person 的 label 中
                # 不再单独输出 helmet/vest/no_helmet/no_vest 检测框
                pass
            
            existing_safe = [d for d in result["detections"] if d.get("type") == "person"]
            
            fire_results = self._detect_fire(img) if self.enable_scene_heuristics else []
            for fire in fire_results:
                if any(self._bbox_covered_by(fire['bbox'], d['bbox']) > 0.35 or self._bbox_overlap(fire['bbox'], d['bbox']) > 0.12 for d in existing_safe):
                    continue
                result["detections"].append({
                    "type": "fire", "label": "明火",
                    "bbox": fire['bbox'],
                    "confidence": fire['confidence'],
                    "alert": True
                })
            
            edge_results = self._detect_dangerous_edge(img) if self.enable_scene_heuristics else []
            for edge in edge_results:
                if any(self._bbox_covered_by(edge['bbox'], d['bbox']) > 0.35 or self._bbox_overlap(edge['bbox'], d['bbox']) > 0.12 for d in existing_safe):
                    continue
                result["detections"].append({
                    "type": "edge", "label": "危险边缘",
                    "bbox": edge['bbox'],
                    "confidence": edge['confidence'],
                    "alert": True
                })
            
            result["total_detections"] = len(result["detections"])
            result["alert_count"] = sum(1 for d in result["detections"] if d.get("alert", False))
            
            alert_count = sum(1 for w in result["workers"] if w["alert"])
            safety_analysis = {
                'total_workers': len(result["workers"]),
                'compliant_workers': sum(1 for w in result["workers"] if w["compliant"]),
                'violation_count': alert_count,
                'violation_types': [w["alert_type"] for w in result["workers"] if w["alert"]]
            }
            result["safety_analysis"] = safety_analysis
            
            self._history.append({
                'filename': result["image_filename"],
                'timestamp': datetime.now().isoformat(),
                'image_size': {'width': w, 'height': h},
                'total_detections': result["total_detections"],
                'alert_count': result["alert_count"],
                'detections': result["detections"]
            })
            
            if len(self._history) > 100:
                self._history = self._history[-100:]
            
        except Exception as e:
            result["status"] = "error"
            result["message"] = str(e)
        
        return _to_python_type(result)
    

    def _bbox_covered_by(self, small_bbox, big_bbox):
        x1, y1, w1, h1 = small_bbox
        x2, y2, w2, h2 = big_bbox
        xi1 = max(x1, x2)
        yi1 = max(y1, y2)
        xi2 = min(x1 + w1, x2 + w2)
        yi2 = min(y1 + h1, y2 + h2)
        inter = max(0, xi2 - xi1) * max(0, yi2 - yi1)
        return inter / max(w1 * h1, 1e-6)

    def _bbox_overlap(self, bbox1, bbox2):
        x1, y1, w1, h1 = bbox1
        x2, y2, w2, h2 = bbox2
        
        xi1 = max(x1, x2)
        yi1 = max(y1, y2)
        xi2 = min(x1 + w1, x2 + w2)
        yi2 = min(y1 + h1, y2 + h2)
        
        inter = max(0, xi2 - xi1) * max(0, yi2 - yi1)
        union = w1 * h1 + w2 * h2 - inter
        
        return inter / max(union, 1e-6)
    
    def get_history(self, limit=10):
        return _to_python_type(self._history[-limit:])
    
    def draw(self, img, dets):
        overlay = img.copy()
        
        h, w = img.shape[:2]
        scale = max(0.5, min(1.0, w / 1280))
        font_size = max(24, int(36 * scale))
        box_width = max(3, int(4 * scale))
        cv_font_scale = max(0.7, min(1.0, 0.8 * scale / 0.7))
        cv_thickness = max(2, int(3 * scale))
        
        use_pil = True
        try:
            font_path = "C:/Windows/Fonts/msyh.ttc"
            if not os.path.exists(font_path):
                font_path = "C:/Windows/Fonts/simhei.ttf"
            if not os.path.exists(font_path):
                font_path = "C:/Windows/Fonts/simsun.ttc"
            if not os.path.exists(font_path):
                use_pil = False
            else:
                font = ImageFont.truetype(font_path, font_size)
        except Exception:
            use_pil = False
        
        if use_pil:
            img_pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            draw_pil = ImageDraw.Draw(img_pil)
        
        person_dets = [d for d in dets if d["type"] == "person"]
        
        for person in person_dets:
            px, py, pw, ph = person["bbox"]
            worker_idx = person.get("worker_idx", 1)
            
            green_rgb = (0, 255, 0)
            red_rgb = (255, 0, 0)
            green_bgr = (0, 255, 0)
            red_bgr = (0, 0, 255)
            
            box_color_rgb = red_rgb if person.get("alert", False) else green_rgb
            box_color_bgr = red_bgr if person.get("alert", False) else green_bgr
            
            if use_pil:
                draw_pil.rectangle([(px, py), (px + pw, py + ph)], outline=box_color_rgb, width=box_width)
            else:
                cv2.rectangle(img, (px, py), (px + pw, py + ph), box_color_bgr, box_width)
            
            person_txt = f"工人{worker_idx}"
            violation_txt = ""
            if person.get("alert_type"):
                conf = person.get("violation_confidence", person["confidence"])
                violation_txt = f"{person['alert_type']} {conf:.0%}"
            
            if use_pil:
                p_bbox = draw_pil.textbbox((0, 0), person_txt, font=font)
                p_tw = p_bbox[2] - p_bbox[0]
                p_th = p_bbox[3] - p_bbox[1]
                pad = max(4, int(6 * scale))
                label_h = p_th + pad
                
                v_tw = 0
                if violation_txt:
                    v_bbox = draw_pil.textbbox((0, 0), violation_txt, font=font)
                    v_tw = v_bbox[2] - v_bbox[0]
                
                total_w = p_tw + pad * 2 + (v_tw + pad * 2 if v_tw > 0 else 0)
                ly = max(py - label_h, 0)
                
                draw_pil.rectangle([(px, ly), (px + p_tw + pad * 2, py)], fill=(0, 200, 0))
                draw_pil.text((px + pad, ly), person_txt, font=font, fill=(255, 255, 255))
                
                if v_tw > 0:
                    draw_pil.rectangle([(px + p_tw + pad * 2, ly), (px + total_w, py)], fill=(200, 0, 0))
                    draw_pil.text((px + p_tw + pad + pad * 2, ly), violation_txt, font=font, fill=(255, 255, 255))
            else:
                (p_tw, p_th), _ = cv2.getTextSize(person_txt, cv2.FONT_HERSHEY_SIMPLEX, cv_font_scale, cv_thickness)
                pad = max(4, int(6 * scale))
                label_h = p_th + pad
                
                v_tw = 0
                if violation_txt:
                    (v_tw, _), _ = cv2.getTextSize(violation_txt, cv2.FONT_HERSHEY_SIMPLEX, cv_font_scale, cv_thickness)
                
                total_w = p_tw + pad * 2 + (v_tw + pad * 2 if v_tw > 0 else 0)
                ly = max(py - label_h, 0)
                
                cv2.rectangle(img, (px, ly), (px + p_tw + pad * 2, py), (0, 200, 0), -1)
                cv2.putText(img, person_txt, (px + pad, py - int(pad/2)), cv2.FONT_HERSHEY_SIMPLEX, cv_font_scale, (255, 255, 255), cv_thickness)
                
                if v_tw > 0:
                    cv2.rectangle(img, (px + p_tw + pad * 2, ly), (px + total_w, py), (200, 0, 0), -1)
                    cv2.putText(img, violation_txt, (px + p_tw + pad + pad * 2, py - int(pad/2)), cv2.FONT_HERSHEY_SIMPLEX, cv_font_scale, (255, 255, 255), cv_thickness)
            
            # 绘制违规部位内框（红色小框）
            for vb in person.get("violation_boxes", []):
                vx, vy, vw, vh = vb["bbox"]
                if use_pil:
                    draw_pil.rectangle([(vx, vy), (vx + vw, vy + vh)], outline=red_rgb, width=box_width)
                else:
                    cv2.rectangle(img, (vx, vy), (vx + vw, vy + vh), red_bgr, box_width)
        
        for det in dets:
            if det["type"] not in ["person", "no_helmet", "no_vest", "helmet", "vest"] and det.get("alert", False):
                x, y, bw, bh = det["bbox"]
                clr = CATEGORIES.get(det["type"], {}).get("color", (0, 0, 255))
                txt = f"{det['label']} {det['confidence']:.0%}"
                
                if use_pil:
                    draw_pil.rectangle([(x, y), (x + bw, y + bh)], outline=tuple(reversed(clr)), width=box_width)
                    bbox = draw_pil.textbbox((0, 0), txt, font=font)
                    tw = bbox[2] - bbox[0]
                    th = bbox[3] - bbox[1]
                    pad = max(4, int(6 * scale))
                    ly = max(y - th - pad, 0)
                    draw_pil.rectangle([(x, ly), (x + tw + pad * 2, y)], fill=tuple(reversed(clr)))
                    draw_pil.text((x + pad, ly), txt, font=font, fill=(0, 0, 0))
                else:
                    cv2.rectangle(img, (x, y), (x + bw, y + bh), clr, box_width)
                    (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, cv_font_scale, cv_thickness)
                    pad = max(4, int(6 * scale))
                    ly = max(y - th - pad, 0)
                    cv2.rectangle(img, (x, ly), (x + tw + pad * 2, y), clr, -1)
                    cv2.putText(img, txt, (x + pad, y - int(pad/2)), cv2.FONT_HERSHEY_SIMPLEX, cv_font_scale, (0, 0, 0), cv_thickness)
        
        if use_pil:
            img = cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)
        
        return img

detector_dl = DetectorDL()

def analyze_image_dl(path_or_img, draw=True):
    r = detector_dl.detect(path_or_img)
    if r["status"] == "success" and draw:
        if isinstance(path_or_img, np.ndarray):
            img = path_or_img
        else:
            arr = np.fromfile(path_or_img, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is not None:
            r_img = detector_dl.draw(img, r["detections"])
            _, buf = cv2.imencode(".jpg", r_img, [cv2.IMWRITE_JPEG_QUALITY, 90])
            r["result_image"] = base64.b64encode(buf.tobytes()).decode("ascii")
    return r
