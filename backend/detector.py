# -*- coding: utf-8 -*-
"""AI安全哨兵 - 传统CV目标检测引擎"""
import cv2
import numpy as np
import os
import base64
from datetime import datetime
from collections import defaultdict

CATEGORIES = {
    "person": {"label": "工人", "color": (0, 255, 0), "alert": False},
    "helmet": {"label": "安全帽", "color": (0, 255, 255), "alert": False},
    "vest":   {"label": "反光衣", "color": (255, 255, 0), "alert": False},
    "fire":   {"label": "明火",   "color": (0, 0, 255),   "alert": True},
    "smoke":  {"label": "烟雾",   "color": (200, 200, 200), "alert": True},
    "wire":   {"label": "电线/电缆", "color": (255, 0, 255), "alert": True},
    "water":  {"label": "积水/油污", "color": (100, 100, 255), "alert": True},
    "ladder": {"label": "梯子/高处", "color": (0, 150, 255), "alert": True},
    "scaffold": {"label": "脚手架", "color": (255, 100, 100), "alert": True},
    "sign":   {"label": "安全标志", "color": (255, 255, 255), "alert": False},
    "no_helmet": {"label": "未戴安全帽", "color": (0, 0, 255), "alert": True},
    "no_vest": {"label": "未穿反光衣", "color": (0, 0, 255), "alert": True},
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

class Detector:
    def __init__(self):
        self._init_hog()
        self._init_params()
        self._history = []
    
    def _init_hog(self):
        self.hog = None
        if hasattr(cv2, "HOGDescriptor") and hasattr(cv2, "HOGDescriptor_getDefaultPeopleDetector"):
            self.hog = cv2.HOGDescriptor()
            self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    
    def _init_params(self):
        self.clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        
        self.helmet_color_ranges = [
            ([15, 60, 100], [35, 255, 255]),
            ([0, 0, 180], [180, 25, 255]),
            ([160, 60, 100], [179, 255, 255]),
            ([100, 60, 50], [130, 200, 200]),
        ]
        self.helmet_min_saturation = 30
        self.helmet_min_ratio = 0.02
        self.helmet_conf_threshold = 0.70
        
        self.vest_color_ranges = [
            ([20, 80, 80], [45, 255, 255]),
            ([0, 0, 200], [180, 30, 255]),
            ([5, 100, 100], [20, 255, 255]),
            ([35, 80, 80], [80, 255, 255]),
        ]
        self.vest_min_saturation = 60
        self.vest_min_ratio = 0.03
        self.vest_conf_threshold = 0.65
        
        self.fire_color_ranges = [
            ([0, 100, 200], [10, 255, 255]),
            ([160, 100, 200], [179, 255, 255]),
        ]
        self.fire_min_ratio = 0.005
        
        self.smoke_color_ranges = [
            ([0, 0, 100], [180, 35, 230]),
            ([90, 10, 80], [130, 40, 200]),
        ]
        self.smoke_min_ratio = 0.01
    
    def _preprocess(self, img):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        gray = self.clahe.apply(gray)
        return gray
    
    def _detect_people(self, gray):
        if self.hog is None:
            return []
        boxes, weights = self.hog.detectMultiScale(gray, winStride=(8, 8), padding=(16, 16), scale=1.1)
        people = []
        for (x, y, w, h), weight in zip(boxes, weights):
            if weight > 0.6 and h >= 80 and w >= 40:
                confidence = min(1.0, max(0.6, float(weight)))
                people.append({'bbox': [x, y, w, h], 'confidence': round(confidence, 2)})
        return people
    
    def _check_color_region(self, img, bbox, region_type, color_ranges, min_saturation, min_ratio, conf_threshold):
        x, y, w, h = bbox
        
        if region_type == 'head':
            ry = y + int(h * 0.03)
            rh = max(10, int(h * 0.28))
            rx = x + int(w * 0.10)
            rw = max(10, int(w * 0.80))
        elif region_type == 'torso':
            ry = y + int(h * 0.30)
            rh = max(15, int(h * 0.45))
            rx = x + int(w * 0.05)
            rw = max(10, int(w * 0.90))
        else:
            ry, rx, rh, rw = y, x, h, w
        
        img_h, img_w = img.shape[:2]
        if ry < 0 or rx < 0 or ry + rh > img_h or rx + rw > img_w:
            return None
        
        roi = img[ry:ry + rh, rx:rx + rw]
        if roi.size == 0:
            return None
        
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        _, s, _ = cv2.split(hsv)
        
        sat_mask = s > min_saturation
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            mask = cv2.inRange(hsv, lower, upper)
            combined = cv2.bitwise_or(combined, mask)
        
        combined = cv2.bitwise_and(combined, sat_mask.astype(np.uint8) * 255)
        
        kernel = np.ones((3, 3), np.uint8)
        combined = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel, iterations=1)
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel, iterations=2)
        
        ratio = np.sum(combined > 0) / max(combined.size, 1)
        if ratio < min_ratio:
            return None
        
        cnts, _ = cv2.findContours(combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return None
        
        max_c = max(cnts, key=cv2.contourArea)
        area = cv2.contourArea(max_c)
        perimeter = cv2.arcLength(max_c, True)
        
        if perimeter > 0:
            circularity = 4 * np.pi * area / (perimeter * perimeter)
        else:
            circularity = 0
        
        cx, cy, cw, ch = cv2.boundingRect(max_c)
        ar = cw / max(ch, 1)
        
        confidence = 0.5
        confidence += min(ratio * 0.3, 0.2)
        
        if region_type == 'head' and 0.5 < circularity < 1.5 and 0.5 < ar < 1.5:
            confidence += 0.15
        elif region_type == 'torso' and 0.3 < ar < 2.0:
            confidence += 0.1
        
        confidence = min(confidence, 0.95)
        
        if confidence < conf_threshold:
            return None
        
        gx, gy = rx + cx, ry + cy
        return {
            'bbox': [gx, gy, cw, ch],
            'confidence': round(confidence, 2),
            'ratio': round(ratio, 3)
        }
    
    def _detect_fire(self, img):
        results = []
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        
        sat_mask = s > 30
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in self.fire_color_ranges:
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
            min_area = int(img_h * img_w * self.fire_min_ratio)
            max_area = int(img_h * img_w * 0.5)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            ratio = area / (bw * bh)
            
            if ratio < 0.3:
                continue
            
            avg_v = np.mean(v[y:y + bh, x:x + bw])
            if avg_v < 180:
                continue
            
            confidence = min(0.85, 0.3 + min(area / (img_h * img_w * 0.05), 0.25) + min(ratio * 0.35, 0.3))
            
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
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in self.smoke_color_ranges:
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
            min_area = int(img_h * img_w * self.smoke_min_ratio)
            max_area = int(img_h * img_w * 0.5)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            
            edges = cv2.Canny(gray, 25, 80)
            edge_ratio = np.sum(edges[y:y + bh, x:x + bw] > 0) / max(bw * bh, 1)
            
            if edge_ratio > 0.08:
                continue
            
            confidence = min(0.75, 0.3 + min(area / (img_h * img_w * 0.2), 0.25))
            
            results.append({
                'bbox': [x, y, bw, bh],
                'confidence': round(confidence, 2)
            })
        
        return results
    
    def _detect_wire(self, img):
        results = []
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        edges = cv2.Canny(gray, 50, 150)
        
        kernel = np.ones((3, 3), np.uint8)
        edges = cv2.morphologyEx(edges, cv2.MORPH_DILATE, kernel, iterations=2)
        
        cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        img_h, img_w = img.shape[:2]
        
        for c in cnts:
            area = cv2.contourArea(c)
            min_area = int(img_h * img_w * 0.008)
            max_area = int(img_h * img_w * 0.08)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            
            aspect_ratio = max(bw, bh) / min(bw, bh)
            
            if aspect_ratio < 5:
                continue
            
            perimeter = cv2.arcLength(c, True)
            if perimeter > 0:
                circularity = 4 * np.pi * area / (perimeter * perimeter)
            else:
                circularity = 0
            
            if circularity > 0.3:
                continue
            
            confidence = min(0.65, 0.3 + min(aspect_ratio / 30, 0.25))
            
            results.append({
                'bbox': [x, y, bw, bh],
                'confidence': round(confidence, 2)
            })
        
        return results
    
    def _detect_water(self, img):
        results = []
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        
        water_color_ranges = [
            ([90, 20, 50], [130, 100, 150]),
            ([180, 0, 50], [220, 80, 130]),
            ([200, 20, 60], [250, 80, 140]),
        ]
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in water_color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            mask = cv2.inRange(hsv, lower, upper)
            combined = cv2.bitwise_or(combined, mask)
        
        kernel = np.ones((7, 7), np.uint8)
        combined = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel, iterations=2)
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel, iterations=3)
        
        cnts, _ = cv2.findContours(combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        img_h, img_w = img.shape[:2]
        
        for c in cnts:
            area = cv2.contourArea(c)
            min_area = int(img_h * img_w * 0.008)
            max_area = int(img_h * img_w * 0.5)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            
            perimeter = cv2.arcLength(c, True)
            if perimeter > 0:
                circularity = 4 * np.pi * area / (perimeter * perimeter)
            else:
                circularity = 0
            
            if circularity > 0.8:
                continue
            
            confidence = min(0.78, 0.4 + min(area / (img_h * img_w * 0.1), 0.3))
            
            results.append({
                'bbox': [x, y, bw, bh],
                'confidence': round(confidence, 2)
            })
        
        return results
    
    def _detect_ladder(self, img):
        results = []
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        edges = cv2.Canny(gray, 80, 200)
        
        kernel = np.ones((5, 5), np.uint8)
        edges = cv2.morphologyEx(edges, cv2.MORPH_DILATE, kernel, iterations=2)
        
        cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        img_h, img_w = img.shape[:2]
        
        for c in cnts:
            area = cv2.contourArea(c)
            min_area = int(img_h * img_w * 0.008)
            max_area = int(img_h * img_w * 0.3)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            
            aspect_ratio = bh / max(bw, 1)
            
            if aspect_ratio < 2.0 or aspect_ratio > 8.0:
                continue
            
            solidity = area / max(bw * bh, 1)
            
            if solidity < 0.15 or solidity > 0.6:
                continue
            
            confidence = min(0.72, 0.4 + min(aspect_ratio / 10, 0.3))
            
            results.append({
                'bbox': [x, y, bw, bh],
                'confidence': round(confidence, 2)
            })
        
        return results
    
    def _detect_scaffold(self, img):
        results = []
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        edges = cv2.Canny(gray, 60, 180)
        
        kernel = np.ones((5, 5), np.uint8)
        edges = cv2.morphologyEx(edges, cv2.MORPH_DILATE, kernel, iterations=3)
        
        cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        img_h, img_w = img.shape[:2]
        
        for c in cnts:
            area = cv2.contourArea(c)
            min_area = int(img_h * img_w * 0.02)
            max_area = int(img_h * img_w * 0.6)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            
            aspect_ratio = bh / max(bw, 1)
            
            if aspect_ratio < 0.8 or aspect_ratio > 3.0:
                continue
            
            solidity = area / max(bw * bh, 1)
            
            if solidity < 0.1:
                continue
            
            perimeter = cv2.arcLength(c, True)
            if perimeter > 0:
                circularity = 4 * np.pi * area / (perimeter * perimeter)
            else:
                circularity = 0
            
            if circularity > 0.4:
                continue
            
            confidence = min(0.70, 0.4 + min(area / (img_h * img_w * 0.1), 0.3))
            
            results.append({
                'bbox': [x, y, bw, bh],
                'confidence': round(confidence, 2)
            })
        
        return results
    
    def _detect_sign(self, img):
        results = []
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        
        sign_color_ranges = [
            ([0, 100, 100], [10, 255, 255]),
            ([160, 100, 100], [179, 255, 255]),
            ([20, 100, 100], [40, 255, 255]),
        ]
        
        combined = np.zeros(s.shape, dtype=np.uint8)
        for lo, hi in sign_color_ranges:
            lower = np.array(lo, dtype=np.uint8)
            upper = np.array(hi, dtype=np.uint8)
            mask = cv2.inRange(hsv, lower, upper)
            combined = cv2.bitwise_or(combined, mask)
        
        kernel = np.ones((5, 5), np.uint8)
        combined = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel, iterations=1)
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel, iterations=2)
        
        cnts, _ = cv2.findContours(combined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        img_h, img_w = img.shape[:2]
        
        for c in cnts:
            area = cv2.contourArea(c)
            min_area = int(img_h * img_w * 0.003)
            max_area = int(img_h * img_w * 0.15)
            
            if area < min_area or area > max_area:
                continue
            
            x, y, bw, bh = cv2.boundingRect(c)
            
            aspect_ratio = bw / max(bh, 1)
            
            if aspect_ratio < 0.5 or aspect_ratio > 2.0:
                continue
            
            perimeter = cv2.arcLength(c, True)
            if perimeter > 0:
                circularity = 4 * np.pi * area / (perimeter * perimeter)
            else:
                circularity = 0
            
            if 0.2 < circularity < 0.8 or (0.5 < aspect_ratio < 1.5):
                confidence = min(0.75, 0.4 + min(area / (img_h * img_w * 0.05), 0.3))
                
                results.append({
                    'bbox': [x, y, bw, bh],
                    'confidence': round(confidence, 2)
                })
        
        return results
    
    def detect(self, path_or_img):
        result = {
            "status": "success", "detections": [],
            "image_size": {"width": 0, "height": 0},
            "total_detections": 0, "alert_count": 0,
            "image_filename": "",
            "workers": []
        }
        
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
            
            gray = self._preprocess(img)
            people = self._detect_people(gray)
            
            for idx, person in enumerate(people):
                worker_index = idx + 1
                worker = {
                    "bbox": person['bbox'],
                    "confidence": person['confidence'],
                    "has_helmet": False,
                    "has_vest": False,
                    "compliant": True,
                    "alert": False,
                    "alert_type": None,
                    "index": worker_index
                }
                
                helmet_result = self._check_color_region(
                    img, person['bbox'], 'head',
                    self.helmet_color_ranges,
                    self.helmet_min_saturation,
                    self.helmet_min_ratio,
                    self.helmet_conf_threshold
                )
                
                if helmet_result:
                    worker['has_helmet'] = True
                
                vest_result = self._check_color_region(
                    img, person['bbox'], 'torso',
                    self.vest_color_ranges,
                    self.vest_min_saturation,
                    self.vest_min_ratio,
                    self.vest_conf_threshold
                )
                
                if vest_result:
                    worker['has_vest'] = True
                
                alert_reasons = []
                if not worker['has_helmet']:
                    alert_reasons.append('未佩戴安全帽')
                if not worker['has_vest']:
                    alert_reasons.append('未穿反光衣')
                if alert_reasons:
                    worker['compliant'] = False
                    worker['alert'] = True
                    worker['alert_type'] = '、'.join(alert_reasons)
                
                result["workers"].append(worker)
                
                if worker['alert']:
                    label = f"工人{worker_index} - {worker['alert_type']}"
                else:
                    label = f"工人{worker_index}"
                result["detections"].append({
                    "type": "person", "label": label,
                    "bbox": person['bbox'],
                    "confidence": person['confidence'],
                    "alert": worker['alert'],
                    "worker_index": worker_index
                })
            
            fire_results = self._detect_fire(img)
            for fire in fire_results:
                result["detections"].append({
                    "type": "fire", "label": "明火",
                    "bbox": fire['bbox'],
                    "confidence": fire['confidence'],
                    "alert": True
                })
            
            smoke_results = self._detect_smoke(img)
            for smoke in smoke_results:
                result["detections"].append({
                    "type": "smoke", "label": "烟雾",
                    "bbox": smoke['bbox'],
                    "confidence": smoke['confidence'],
                    "alert": True
                })
            
            wire_results = self._detect_wire(img)
            for wire in wire_results:
                result["detections"].append({
                    "type": "wire", "label": "电线/电缆",
                    "bbox": wire['bbox'],
                    "confidence": wire['confidence'],
                    "alert": True
                })
            
            water_results = self._detect_water(img)
            for water in water_results:
                result["detections"].append({
                    "type": "water", "label": "积水/油污",
                    "bbox": water['bbox'],
                    "confidence": water['confidence'],
                    "alert": True
                })
            
            ladder_results = self._detect_ladder(img)
            for ladder in ladder_results:
                result["detections"].append({
                    "type": "ladder", "label": "梯子/高处",
                    "bbox": ladder['bbox'],
                    "confidence": ladder['confidence'],
                    "alert": True
                })
            
            scaffold_results = self._detect_scaffold(img)
            for scaffold in scaffold_results:
                result["detections"].append({
                    "type": "scaffold", "label": "脚手架",
                    "bbox": scaffold['bbox'],
                    "confidence": scaffold['confidence'],
                    "alert": True
                })
            
            sign_results = self._detect_sign(img)
            for sign in sign_results:
                result["detections"].append({
                    "type": "sign", "label": "安全标志",
                    "bbox": sign['bbox'],
                    "confidence": sign['confidence'],
                    "alert": False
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
                'filename': os.path.basename(path),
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
    
    def get_history(self, limit=10):
        return _to_python_type(self._history[-limit:])
    
    def draw(self, img, dets):
        from PIL import Image, ImageDraw, ImageFont
        import numpy as np
        
        cv2_img = img.copy()
        
        for d in dets:
            x, y, bw, bh = d["bbox"]
            clr = CATEGORIES.get(d["type"], {}).get("color", (0, 255, 0))
            is_alert = d.get("alert", False)
            
            if d["type"] == "person":
                draw_color = (0, 255, 0)
            else:
                draw_color = (0, 0, 255) if is_alert else clr
            
            for i in range(2, 0, -1):
                cv2.rectangle(cv2_img, (x - i, y - i), (x + bw + i, y + bh + i),
                            draw_color, 1)
            cv2.rectangle(cv2_img, (x, y), (x + bw, y + bh), draw_color, 3)
        
        img_pil = Image.fromarray(cv2.cvtColor(cv2_img, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(img_pil)
        
        font_paths = [
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/simsun.ttc",
            "C:/Windows/Fonts/arial.ttf",
        ]
        font = None
        for fp in font_paths:
            if os.path.exists(fp):
                font = ImageFont.truetype(fp, 24)
                break
        
        if font is None:
            font = ImageFont.load_default()
        
        for d in dets:
            x, y, bw, bh = d["bbox"]
            is_alert = d.get("alert", False)
            
            if d["type"] == "person":
                draw_color = (0, 0, 0)
                bg_color = (0, 255, 0)
            else:
                draw_color = (0, 0, 0)
                bg_color = (0, 0, 255) if is_alert else CATEGORIES.get(d["type"], {}).get("color", (0, 255, 0))
            
            if d["type"] == "person":
                worker_index = d.get("worker_index", 1)
                txt = f"工人{worker_index} {d['confidence']:.0%}"
                if is_alert:
                    alert_type = d.get('label', '').split(' - ')[-1] if ' - ' in d.get('label', '') else d.get('label', '')
                    if alert_type and alert_type != f"工人{worker_index}":
                        txt += f" ({alert_type})"
            else:
                txt = f"{d['label']} {d['confidence']:.0%}"
            
            bbox = draw.textbbox((0, 0), txt, font=font)
            txt_w = bbox[2] - bbox[0]
            txt_h = bbox[3] - bbox[1]
            bg_w = txt_w + 12
            bg_h = txt_h + 10
            ly = max(y - bg_h, 0)
            
            draw.rectangle([(x, ly), (x + bg_w, ly + bg_h)], fill=bg_color)
            draw.text((x + 6, ly + 5), txt, font=font, fill=draw_color)
        
        cv2_result = cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)
        
        cv2.addWeighted(cv2_result, 0.15, cv2_result, 0.85, 0, cv2_result)
        cv2.rectangle(cv2_result, (10, 10), (280, 38), (0, 0, 0), -1)
        cv2.putText(cv2_result, f"AI Safety Sentinel | Alerts: {sum(1 for d in dets if d.get('alert'))}",
                    (15, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
        return cv2_result

detector = Detector()

def analyze_image(path_or_img, draw=True):
    r = detector.detect(path_or_img)
    if r["status"] == "success" and draw:
        if isinstance(path_or_img, np.ndarray):
            img = path_or_img
        else:
            arr = np.fromfile(path_or_img, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is not None:
            r_img = detector.draw(img, r["detections"])
            _, buf = cv2.imencode(".jpg", r_img, [cv2.IMWRITE_JPEG_QUALITY, 90])
            r["result_image"] = base64.b64encode(buf.tobytes()).decode("ascii")
    return r