
from ultralytics import YOLO
import cv2
from pathlib import Path

MODEL_PATH = Path(__file__).parent / "models" / "best.pt"

if not MODEL_PATH.exists():
    raise FileNotFoundError(f"Model not found: {MODEL_PATH}")

print("Loading YOLO model...")
model = YOLO(str(MODEL_PATH))
print("Classes:", model.names)

print("Opening webcam...")
cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)

if not cap.isOpened():
    cap.release()
    print("DirectShow camera failed. Trying default camera backend...")
    cap = cv2.VideoCapture(0)

if not cap.isOpened():
    print("ERROR: Could not open webcam.")
    print("Close other camera apps and check Windows camera permissions.")
    raise SystemExit(1)

print("Camera opened. Press Q to quit.")

try:
    while True:
        success, frame = cap.read()

        if not success:
            print("Could not read a frame from the camera.")
            break

        results = model.predict(
            source=frame,
            imgsz=640,
            conf=0.50,
            verbose=False
        )

        annotated_frame = results[0].plot()
        cv2.imshow("Guardian-AI | YOLO Camera Test", annotated_frame)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break

finally:
    cap.release()
    cv2.destroyAllWindows()
