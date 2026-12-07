import threading
import time
import cv2
from core.pipeline import CameraPipeline


class DynamicCameraManager:
    def __init__(self, shared_engine, vector_store, redis_mgr, event_handler, cam_repo):
        self.engine = shared_engine
        self.store = vector_store
        self.redis = redis_mgr
        self.event_handler = event_handler
        self.cam_repo = cam_repo
        self.active_threads = {}  # {cam_db_id: {"stop_event": threading.Event, "status": str}}

    def start_existing_cameras(self):
        """Server start hone par MySQL mein saved tamam active cameras chalata hai."""
        cameras = self.cam_repo.get_all_cameras()
        for cam in cameras:
            if cam["is_active"]:
                self.start_worker(
                    cam["id"],
                    cam["camera_name"],
                    cam["camera_type"],
                    cam["source_url"],
                    cam["role"]
                )

    def start_worker(self, cam_db_id: int, cam_name: str, cam_type: str, source_url: str, role: str):
        if cam_db_id in self.active_threads:
            return

        stop_event = threading.Event()
        self.active_threads[cam_db_id] = {"stop_event": stop_event, "status": "Connecting..."}

        def _worker():
            source = int(source_url) if cam_type == "WEBCAM" and str(source_url).isdigit() else source_url

            pipeline = CameraPipeline(
                camera_id=cam_name,
                camera_role=role,
                shared_engine=self.engine,
                vector_store=self.store,
                redis_mgr=self.redis,
                threshold=0.50
            )

            cap = cv2.VideoCapture(source)
            frame_count = 0

            while not stop_event.is_set():
                ret, frame = cap.read()
                if not ret:
                    if cam_db_id in self.active_threads:
                        self.active_threads[cam_db_id]["status"] = "Offline / Reconnecting..."
                    time.sleep(3)
                    cap.release()
                    cap = cv2.VideoCapture(source)
                    continue

                if cam_db_id in self.active_threads:
                    self.active_threads[cam_db_id]["status"] = "Online (Streaming)"

                frame_count += 1
                if frame_count % 2 != 0:
                    continue

                events = pipeline.process_frame(frame)
                for ev in events:
                    self.event_handler.handle_event(ev)

            cap.release()
            self.active_threads.pop(cam_db_id, None)
            print(f"[WORKER] Stopped camera: {cam_name}")

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

    def stop_worker(self, cam_db_id: int):
        if cam_db_id in self.active_threads:
            self.active_threads[cam_db_id]["stop_event"].set()
