import json
from pathlib import Path
from typing import Dict, Tuple
from ultralytics import YOLO
import cv2

# Configuration
MODEL_PATH = "models/ppe.pt"
RESULTS_DIR = Path("results/detections")
METRICS_FILE = Path("results/metrics.json")

# Class labels
LABELS = {
    0: 'Hardhat',
    1: 'Mask',
    2: 'NO-Hardhat',
    3: 'NO-Mask',
    4: 'NO-Safety Vest',
    5: 'Person',
    6: 'Safety Cone',
    7: 'Safety Vest',
    8: 'machinery',
    9: 'vehicle'
}

# Image extensions to process
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.webp'}

# Initialize model
model = YOLO(MODEL_PATH)

# Create necessary directories
RESULTS_DIR.mkdir(parents=True, exist_ok=True)
METRICS_FILE.parent.mkdir(parents=True, exist_ok=True)


def detect_single_image(img_path: str) -> Tuple[Dict[str, int], str]:
    """Detect objects in a single image and save annotated result."""
    img_path = Path(img_path)
    save_path = RESULTS_DIR / img_path.name
    
    # Run detection
    results = model(str(img_path))[0]
    
    # Count detections by label
    label_counts = {}
    for box in results.boxes:
        cls = int(box.cls[0])
        label = LABELS.get(cls, "Unknown")
        label_counts[label] = label_counts.get(label, 0) + 1
    
    # Save annotated image
    annotated_img = results.plot()
    cv2.imwrite(str(save_path), annotated_img)
    
    return label_counts, str(save_path)


def run_image_folder(folder_path: str) -> Dict[str, int]:
    """Run detection on all images in a folder."""
    folder_path = Path(folder_path)
    metrics = {}
    
    # Process all images
    for img_path in folder_path.iterdir():
        if img_path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        
        label_counts, _ = detect_single_image(str(img_path))
        
        # Accumulate counts
        for label, count in label_counts.items():
            metrics[label] = metrics.get(label, 0) + count
    
    # Save metrics
    save_metrics(metrics)
    return metrics


def detect_video(video_path: str, output_name: str = "output_video.mp4") -> str:
    """Run detection on video and save annotated result."""
    video_path = Path(video_path)
    cap = cv2.VideoCapture(str(video_path))
    
    # Get video properties
    fps = int(cap.get(cv2.CAP_PROP_FPS))
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    
    # Setup output video
    output_path = RESULTS_DIR / output_name
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(output_path), fourcc, fps, (width, height))
    
    print(f"   Total frames: {total_frames}")
    print(f"   Resolution: {width}x{height} @ {fps} FPS")
    print()
    
    try:
        frame_count = 0
        
        # Process each frame
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            
            frame_count += 1
            
            results = model(frame)[0]
            annotated_frame = results.plot()
            writer.write(annotated_frame)
            
            # Progress indicator
            progress = (frame_count / total_frames) * 100
            remaining = total_frames - frame_count
            print(f"\r   Progress: {progress:.1f}% | Frame {frame_count}/{total_frames} | Remaining: {remaining} frames", end="")
        
        print() 
        
    finally:
        cap.release()
        writer.release()
    
    return str(output_path)


def save_metrics(metrics: Dict[str, int]) -> None:
    """Save metrics to JSON file."""
    with open(METRICS_FILE, "w") as f:
        json.dump(metrics, f, indent=4)


def load_metrics() -> Dict[str, int]:
    """Load metrics from JSON file."""
    try:
        with open(METRICS_FILE, "r") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def calculate_percentages(metrics: Dict[str, int]) -> Dict[str, float]:
    """Calculate PPE non-compliance percentages."""
    
    def calc_rate(non_compliant: int, compliant: int) -> float:
        """Calculate non-compliance percentage."""
        total = non_compliant + compliant
        return round((non_compliant / total) * 100, 2) if total > 0 else 0.0
    
    rates = {}
    
    # Hardhat compliance
    if "Hardhat" in metrics or "NO-Hardhat" in metrics:
        rates["no_hardhat_rate"] = calc_rate(
            metrics.get("NO-Hardhat", 0),
            metrics.get("Hardhat", 0)
        )
    
    # Mask compliance
    if "Mask" in metrics or "NO-Mask" in metrics:
        rates["no_mask_rate"] = calc_rate(
            metrics.get("NO-Mask", 0),
            metrics.get("Mask", 0)
        )
    
    # Safety vest compliance
    if "Safety Vest" in metrics or "NO-Safety Vest" in metrics:
        rates["no_safety_vest_rate"] = calc_rate(
            metrics.get("NO-Safety Vest", 0),
            metrics.get("Safety Vest", 0)
        )
    
    return rates