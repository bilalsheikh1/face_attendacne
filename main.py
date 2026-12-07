import os
import socket
os.environ["OPENCV_FFMPEG_LOGLEVEL"] = "-8"
os.environ["OPENCV_LOG_LEVEL"] = "ERROR"

import uvicorn
from core.database import MySQLDatabase
from core.vector_store import FaceVectorStore
from core.redis_manager import RedisStateManager
from core.pipeline import SharedFaceEngine
from repositories.camera_repository import CameraRepository
from services.registration_service import UserRegistrationService
from services.event_handler import SurveillanceEventHandler
from services.camera_manager import DynamicCameraManager
from api.server import create_api_app


def find_available_port(start_port=8005, max_tries=20):
    """Agar start_port busy ho to agla free port khud dhoondh leta hai."""
    for port in range(start_port, start_port + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError(f"Ports {start_port} se {start_port + max_tries} tak sab busy hain.")


if __name__ == "__main__":
    # 1. MySQL & Redis Initialize karein
    db = MySQLDatabase(host="localhost", user="root", password="Root@123", database="face_attendance_db")
    redis_mgr = RedisStateManager(host="localhost", port=6379, db=0)

    # 2. Shared InsightFace Engine & MySQL-Synced FAISS Index
    engine = SharedFaceEngine(model_pack="buffalo_s")
    store = FaceVectorStore()
    store.sync_from_mysql(db)

    # 3. Repositories & Core Services
    cam_repo = CameraRepository(db=db)
    event_handler = SurveillanceEventHandler(db=db, redis_mgr=redis_mgr, cooldown_seconds=300)
    reg_service = UserRegistrationService(shared_engine=engine, vector_store=store, db=db)

    # 4. Dynamic Camera Manager
    cam_manager = DynamicCameraManager(
        shared_engine=engine,
        vector_store=store,
        redis_mgr=redis_mgr,
        event_handler=event_handler,
        cam_repo=cam_repo
    )
    cam_manager.start_existing_cameras()

    # 5. FastAPI Server (Dynamic Port Selection)
    api_app = create_api_app(
        registration_service=reg_service,
        db=db,
        cam_repo=cam_repo,
        redis_mgr=redis_mgr,
        cam_manager=cam_manager
    )

    selected_port = find_available_port(start_port=8005)
    print(f"\n==========================================")
    print(f"🚀 DASHBOARD LIVE AT: http://localhost:{selected_port}")
    print(f"==========================================\n")

    try:
        uvicorn.run(api_app, host="0.0.0.0", port=selected_port)
    finally:
        os._exit(0)
