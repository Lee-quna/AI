import cv2
from ultralytics import YOLO

# Configuration
MODEL_PATH = "models/ppe.pt"

# Load model
model = YOLO(MODEL_PATH)


def run_webcam():
    """Run real-time PPE detection on webcam feed."""
    
    # Open webcam
    cap = cv2.VideoCapture(0)
    
    if not cap.isOpened():
        print("❌ Webcam not found!")
        return
    
    print("📸 Webcam running... Press 'q' to quit.")
    
    # Try to create display window
    try:
        cv2.namedWindow("PPE Live Detection")
        show_frame = True
    except:
        print("⚠️ Unable to open display window. Running without preview.")
        show_frame = False
    
    # Main loop
    while True:
        ret, frame = cap.read()
        if not ret:
            print("⚠️ Failed to read frame.")
            break
        
        # Run detection
        results = model(frame, stream=True)
        
        # Draw detections on frame
        for r in results:
            for box in r.boxes:
                class_id = int(box.cls[0])
                label = model.names[class_id]
                conf = float(box.conf[0])
                x1, y1, x2, y2 = map(int, box.xyxy[0])
                
                # Green for compliant, Red for violations
                color = (0, 255, 0) if "NO" not in label else (0, 0, 255)
                
                # Draw bounding box
                cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
                
                # Draw label
                cv2.putText(
                    frame,
                    f"{label} {conf:.2f}",
                    (x1, y1 - 10),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    color,
                    2
                )
        
        # Display frame
        if show_frame:
            try:
                cv2.imshow("PPE Live Detection", frame)
            except:
                print("⚠️ Cannot display video window anymore.")
                show_frame = False
        
        # Press 'q' to quit
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break
    
    # Cleanup
    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    run_webcam()