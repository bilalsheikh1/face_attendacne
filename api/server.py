import os
from typing import List, Optional
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import csv
import io
from fastapi.responses import FileResponse, StreamingResponse


def create_api_app(registration_service, db, cam_repo, redis_mgr, cam_manager):
    app = FastAPI(title="VisionGuard AI Surveillance")

    # Guest snapshots ko browser mein show karne ke liye storage folder mount karein
    os.makedirs("storage/guests", exist_ok=True)
    app.mount("/storage", StaticFiles(directory="storage"), name="storage")
    os.makedirs("storage/guests", exist_ok=True)
    app.mount("/storage", StaticFiles(directory="storage"), name="storage")

    os.makedirs("static", exist_ok=True)
    app.mount("/static", StaticFiles(directory="static"), name="static")

    # --- MAIN ADMIN DASHBOARD UI ---
    @app.get("/")
    def serve_dashboard():
        return FileResponse("templates/index.html")

    # --- USER REGISTRATION ENDPOINT ---
    @app.post("/api/register")
    async def register_endpoint(
        employee_code: str = Form(...),
        full_name: str = Form(...),
        department: Optional[str] = Form("General"),
        files: List[UploadFile] = File(...)
    ):
        image_bytes = [await f.read() for f in files]
        result = registration_service.register_user(employee_code, full_name, department, image_bytes)

        if not result["success"]:
            raise HTTPException(status_code=400, detail=result["error"])

        return result

    # --- REGISTERED USERS LIST ---
    @app.get("/api/users")
    def list_users():
        users = db.get_all_active_users()
        return [
            {
                "id": u["id"],
                "employee_code": u["employee_code"],
                "full_name": u["full_name"]
            }
            for u in users
        ]

    # --- ATTENDANCE & GUEST LOGS ---
    @app.get("/api/logs/attendance")
    def attendance_logs():
        return db.get_recent_attendance(limit=50)

    @app.get("/api/logs/guests")
    def guest_logs():
        return db.get_recent_guests(limit=50)

    # --- CAMERA MANAGEMENT ENDPOINTS ---
    @app.get("/api/cameras")
    def get_cameras():
        cams = cam_repo.get_all_cameras()
        for c in cams:
            worker_info = cam_manager.active_threads.get(c["id"])
            c["live_status"] = worker_info["status"] if worker_info else "Stopped"
        return cams

    @app.post("/api/cameras")
    def create_camera(
        camera_name: str = Form(...),
        camera_type: str = Form(...),  # 'WEBCAM' or 'RTSP'
        source_url: str = Form(...),
        role: str = Form(...)          # 'IN', 'OUT', or 'BOTH'
    ):
        try:
            cam_id = cam_repo.add_camera(camera_name, camera_type, source_url, role)
            cam_manager.start_worker(cam_id, camera_name, camera_type, source_url, role)
            return {"success": True, "camera_id": cam_id}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.delete("/api/cameras/{cam_id}")
    def remove_camera(cam_id: int):
        cam_manager.stop_worker(cam_id)
        cam_repo.delete_camera(cam_id)
        return {"success": True}

    # --- REDIS CACHE CLEAR ENDPOINT (GET & POST BOTH SUPPORTED) ---
    @app.api_route("/api/cache/clear", methods=["GET", "POST"])
    def clear_redis_cache(cache_type: str = "all"):
        try:
            deleted = redis_mgr.clear_project_cache(cache_type=cache_type)
            return {
                "success": True,
                "cache_type": cache_type,
                "deleted_keys": deleted,
                "message": f"Redis cache ({cache_type}) successfully cleared."
            }
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/logs/attendance")
    def attendance_logs(
            start_date: Optional[str] = None,
            end_date: Optional[str] = None,
            employee: Optional[str] = None,
            event_type: Optional[str] = None
    ):
        return db.get_filtered_attendance(
            start_date=start_date,
            end_date=end_date,
            employee_query=employee,
            event_type=event_type,
            limit=200
        )

    # --- CSV EXPORT ENDPOINT ---
    @app.get("/api/logs/attendance/export")
    def export_attendance_csv(
            start_date: Optional[str] = None,
            end_date: Optional[str] = None,
            employee: Optional[str] = None,
            event_type: Optional[str] = None
    ):
        rows = db.get_filtered_attendance(
            start_date=start_date,
            end_date=end_date,
            employee_query=employee,
            event_type=event_type,
            limit=5000
        )

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            ["Log ID", "Employee Code", "Full Name", "Department", "Event", "Camera", "Confidence (%)", "Timestamp"])

        for r in rows:
            writer.writerow([
                r["id"],
                r["employee_code"],
                r["full_name"],
                r["department"] or "-",
                f"CHECK-{r['event_type']}",
                r["camera_id"],
                round(r["confidence"] * 100, 1),
                r["logged_at"]
            ])

        output.seek(0)
        filename = f"attendance_report_{start_date or 'all'}_to_{end_date or 'latest'}.csv"
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    return app

