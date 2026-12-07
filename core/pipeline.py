import os
import time
import threading
import cv2
import numpy as np
import supervision as sv
from insightface.app import FaceAnalysis
from insightface.utils import face_align
from trackers import ByteTrackTracker


class SharedFaceEngine:
    def __init__(self, model_pack="buffalo_s", providers=None):
        if providers is None:
            providers = ["CPUExecutionProvider"]
        self.app = FaceAnalysis(name=model_pack, providers=providers)
        self.app.prepare(ctx_id=0, det_size=(640, 640))
        self.det_model = self.app.det_model
        self.rec_model = self.app.models["recognition"]
        self._lock = threading.Lock()

    def detect_faces(self, frame):
        with self._lock:
            return self.det_model.detect(frame, max_num=0, metric="default")

    def extract_embedding(self, frame, kps):
        aligned_face = face_align.norm_crop(frame, landmark=kps)
        with self._lock:
            embedding = self.rec_model.get_feat(aligned_face).flatten()
        norm = np.linalg.norm(embedding)
        if norm > 0:
            embedding = embedding / norm
        return embedding.reshape(1, -1).astype("float32")


class CameraPipeline:
    def __init__(self, camera_id, camera_role, shared_engine, vector_store, redis_mgr, threshold=0.42):
        self.camera_id = camera_id
        self.camera_role = camera_role  # "IN" ya "OUT"
        self.engine = shared_engine
        self.vector_store = vector_store
        self.redis = redis_mgr
        self.threshold = threshold
        self.max_attempts = 12

        self.tracker = ByteTrackTracker(
            track_activation_threshold=0.25,
            lost_track_buffer=30,
            frame_rate=25
        )
        # Local memory sirf attempts count aur best guest face crop rakhne ke liye
        self.local_attempts = {}  # {track_id: {"attempts": int, "best_crop": np.ndarray, "best_area": int}}

    @staticmethod
    def _compute_iou(boxA, boxB):
        xA = max(boxA[0], boxB[0])
        yA = max(boxA[1], boxB[1])
        xB = min(boxA[2], boxB[2])
        yB = min(boxA[3], boxB[3])
        interArea = max(0, xB - xA) * max(0, yB - yA)
        boxAArea = (boxA[2] - boxA[0]) * (boxA[3] - boxA[1])
        boxBArea = (boxB[2] - boxB[0]) * (boxB[3] - boxB[1])
        denom = float(boxAArea + boxBArea - interArea)
        return interArea / denom if denom > 0 else 0.0

    @staticmethod
    def _crop_face_with_margin(frame, box, margin=25):
        h, w, _ = frame.shape
        x1 = max(0, int(box[0]) - margin)
        y1 = max(0, int(box[1]) - margin)
        x2 = min(w, int(box[2]) + margin)
        y2 = min(h, int(box[3]) + margin)
        return frame[y1:y2, x1:x2].copy()

    def process_frame(self, frame):
        events = []
        bboxes, kpss = self.engine.detect_faces(frame)

        if bboxes is None or len(bboxes) == 0:
            return events

        xyxy = bboxes[:, :4]
        confidences = bboxes[:, 4]
        detections = sv.Detections(xyxy=xyxy, confidence=confidences)
        tracked = self.tracker.update(detections)

        if tracked.tracker_id is None:
            return events

        for i, track_id in enumerate(tracked.tracker_id):
            track_id = int(track_id)
            t_box = tracked.xyxy[i].astype(int)

            # STEP 1: REDIS FAST REJECT CHECK
            # Agar yeh Track ID pehle se resolve (KNOWN ya GUEST) ho chuki hai to ArcFace ko skip karein!
            resolved = self.redis.is_track_resolved(self.camera_id, track_id)
            if resolved is not None:
                continue

            # Track attempts aur best crop initialize karein
            state = self.local_attempts.get(track_id, {"attempts": 0, "best_crop": None, "best_area": 0})

            # Tracker box se match hone wale landmarks (kps) dhoondhein
            best_iou = 0.0
            matched_kps = None
            for idx, det_box in enumerate(xyxy):
                iou = self._compute_iou(t_box, det_box)
                if iou > best_iou:
                    best_iou = iou
                    matched_kps = kpss[idx]

            if matched_kps is not None and best_iou > 0.3:
                # Best quality crop save rakhein (agar guest nikla to yeh photo save hogi)
                area = (t_box[2] - t_box[0]) * (t_box[3] - t_box[1])
                if area > state["best_area"]:
                    state["best_area"] = area
                    state["best_crop"] = self._crop_face_with_margin(frame, t_box)

                # STEP 2: ArcFace Recognition chalayein
                emb = self.engine.extract_embedding(frame, matched_kps)
                user_meta, score = self.vector_store.search(emb, threshold=self.threshold)

                if user_meta is not None:
                    # KNOWN USER MIL GAYA! Redis mein lock lagayein taake dobara ArcFace na chale
                    self.redis.mark_track_resolved(
                        self.camera_id, track_id, status="KNOWN", label=user_meta["full_name"], ttl=180
                    )
                    self.local_attempts.pop(track_id, None)

                    events.append({
                        "type": "KNOWN",
                        "camera_id": self.camera_id,
                        "role": self.camera_role,
                        "track_id": track_id,
                        "user_meta": user_meta,
                        "score": score
                    })
                    continue

            state["attempts"] += 1
            self.local_attempts[track_id] = state

            # STEP 3: Agar MAX_ATTEMPTS (12 frames) ke baad bhi match na ho -> GUEST DECLARE KAREIN!
            if state["attempts"] >= self.max_attempts:
                # Sirf tab Guest log karein jab best_crop waqai clear aur bara ho (side/blurry faces ignore)
                if state["best_crop"] is not None and state["best_area"] >= 8000:
                    guest_code = f"GUEST_{int(time.time())}_{track_id}"
                    self.redis.mark_track_resolved(
                        self.camera_id, track_id, status="GUEST", label=guest_code, ttl=300
                    )
                    events.append({
                        "type": "GUEST",
                        "camera_id": self.camera_id,
                        "role": self.camera_role,
                        "track_id": track_id,
                        "guest_code": guest_code,
                        "face_crop": state["best_crop"]
                    })
                self.local_attempts.pop(track_id, None)

        return events
