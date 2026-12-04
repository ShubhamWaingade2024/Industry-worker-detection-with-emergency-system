
from pathlib import Path
import cv2
from ultralytics import YOLO

# Path to your trained model
model_path = Path(
    "runs/detect/runs/fall_detection/experiment1/weights/best.pt"
)

if not model_path.exists():
    raise FileNotFoundError(
        f"Model not found: {model_path.resolve()}"
    )

# Load trained model
model = YOLO(str(model_path))

# Open laptop webcam (0 = default camera)
cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)

if not cap.isOpened():
    raise RuntimeError(
        "Could not open webcam. Close other camera apps "
        "or try cv2.VideoCapture(0)."
    )

print("Camera started. Press Q to quit.")

try:
    while True:
        ret, frame = cap.read()

        if not ret:
            print("Could not read camera frame.")
            break

        # Run fall-detection inference
        results = model.predict(
            source=frame,
            imgsz=320,
            conf=0.25,
            verbose=False
        )

        # Draw detected objects and labels
        annotated_frame = results[0].plot()

        # Display live video
        cv2.imshow(
            "Live Fall Detection - Press Q to Quit",
            annotated_frame
        )

        # Quit when Q is pressed
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    cap.release()
    cv2.destroyAllWindows()
    print("Webcam closed.")
