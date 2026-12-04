
import cv2
import time
import math
import numpy as np
from ultralytics import YOLO

# YOLO pose model detects humans and body keypoints
model = YOLO("yolov8n-pose.pt")

# Settings
CONFIDENCE = 0.40
FALL_ANGLE = 55          # Torso tilted away from vertical
FALL_RATIO = 1.10         # Bounding box wider than tall
FALL_DURATION = 1.5       # Condition must persist for 1.5 seconds

# COCO keypoint indexes:
# 5, 6 = shoulders; 11, 12 = hips

cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)

if not cap.isOpened():
    cap = cv2.VideoCapture(0)

if not cap.isOpened():
    raise RuntimeError("Cannot open laptop camera.")

# Track when each person's possible fall condition starts
fall_start = {}

print("Fall detection started. Press Q to quit.")

try:
    while True:
        ok, frame = cap.read()
        if not ok:
            break

        results = model.track(
            frame,
            persist=True,
            conf=CONFIDENCE,
            imgsz=640,
            verbose=False
        )

        result = results[0]
        output = frame.copy()
        now = time.time()
        active_ids = set()

        if result.boxes is not None and result.keypoints is not None:
            boxes = result.boxes.xyxy.cpu().numpy()
            poses = result.keypoints.xy.cpu().numpy()
            pose_conf = result.keypoints.conf

            if pose_conf is not None:
                pose_conf = pose_conf.cpu().numpy()

            ids = result.boxes.id
            if ids is not None:
                ids = ids.cpu().numpy().astype(int)
            else:
                ids = np.arange(len(boxes))

            for i, (box, kp, person_id) in enumerate(
                zip(boxes, poses, ids)
            ):
                active_ids.add(int(person_id))
                x1, y1, x2, y2 = map(int, box)

                width = max(x2 - x1, 1)
                height = max(y2 - y1, 1)
                ratio = width / height

                # Require confident shoulder and hip keypoints
                required = [5, 6, 11, 12]
                valid = all(
                    kp[j][0] > 0 and kp[j][1] > 0
                    for j in required
                )

                if pose_conf is not None:
                    valid = valid and all(
                        pose_conf[i][j] > 0.35
                        for j in required
                    )

                angle = 0.0
                horizontal = False

                if valid:
                    shoulder = (kp[5] + kp[6]) / 2
                    hip = (kp[11] + kp[12]) / 2

                    dx = float(hip[0] - shoulder[0])
                    dy = float(hip[1] - shoulder[1])

                    # Angle between torso and vertical direction
                    angle = math.degrees(
                        math.atan2(abs(dx), abs(dy) + 1e-6)
                    )

                    horizontal = (
                        angle > FALL_ANGLE
                        and ratio > FALL_RATIO
                    )

                if horizontal:
                    if person_id not in fall_start:
                        fall_start[person_id] = now

                    elapsed = now - fall_start[person_id]

                    if elapsed >= FALL_DURATION:
                        label = "POSSIBLE FALL"
                        color = (0, 0, 255)
                    else:
                        label = "CHECKING POSTURE"
                        color = (0, 165, 255)
                else:
                    fall_start.pop(person_id, None)
                    elapsed = 0
                    label = "HUMAN"
                    color = (0, 255, 0)

                cv2.rectangle(
                    output, (x1, y1), (x2, y2), color, 2
                )

                cv2.putText(
                    output,
                    f"Person {person_id}: {label}",
                    (x1, max(y1 - 12, 25)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    color,
                    2
                )

                if valid:
                    cv2.putText(
                        output,
                        f"Torso angle: {angle:.0f} deg",
                        (x1, min(y2 + 22, output.shape[0] - 10)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        color,
                        2
                    )

        # Remove timers for people no longer tracked
        for person_id in list(fall_start):
            if person_id not in active_ids:
                fall_start.pop(person_id, None)

        cv2.imshow("Human and Possible Fall Detection", output)

        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    cap.release()
    cv2.destroyAllWindows()
    print("Camera closed.")
