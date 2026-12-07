import os
from datetime import datetime
import cv2


class SurveillanceEventHandler:
    def __init__(self, db, redis_mgr, guest_dir="storage/guests", cooldown_seconds=300):
        self.db = db
        self.redis = redis_mgr
        self.guest_dir = guest_dir
        self.cooldown = cooldown_seconds
        os.makedirs(guest_dir, exist_ok=True)

    def handle_event(self, event: dict):
        role = event["role"]       # "IN" ya "OUT"
        cam_id = event["camera_id"]

        # CASE 1: REGISTERED EMPLOYEE ATTENDANCE
        if event["type"] == "KNOWN":
            user_meta = event["user_meta"]
            user_id = user_meta["user_id"]

            # State Machine check: Agar pehle se IN hai to dobara IN nahi lagega
            final_action = self.redis.can_log_attendance(
                user_id=user_id,
                requested_role=role,
                db=self.db,
                min_gap_seconds=60
            )
            if final_action is None:
                return

            self.db.insert_attendance(
                user_id=user_id,
                event_type=final_action,
                camera_id=cam_id,
                confidence=event["score"]
            )
            print(f"[EMPLOYEE {final_action}] {user_meta['full_name']} | Cam: {cam_id} | Score: {event['score']:.2f}")

        # CASE 2: GUEST / UNKNOWN VISITOR ENTRY
        elif event["type"] == "GUEST":
            track_id = event["track_id"]
            if not self.redis.check_and_set_guest_cooldown(cam_id, track_id, self.cooldown):
                return

            guest_code = event["guest_code"]
            crop = event.get("face_crop")

            date_folder = os.path.join(self.guest_dir, datetime.now().strftime("%Y-%m-%d"))
            os.makedirs(date_folder, exist_ok=True)
            img_path = os.path.join(date_folder, f"{guest_code}_{role}.jpg")

            if crop is not None and crop.size > 0:
                cv2.imwrite(img_path, crop)
            else:
                img_path = "no_crop_available"

            self.db.insert_guest_log(
                guest_code=guest_code,
                event_type=role,
                camera_id=cam_id,
                snapshot_path=img_path
            )
            print(f"[GUEST {role}] {guest_code} | Cam: {cam_id} | Saved: {img_path}")
