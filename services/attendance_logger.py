import sqlite3
import time
from datetime import datetime


class AttendanceLogger:
    def __init__(self, db_path="storage/attendance.db", cooldown_seconds=300):
        self.db_path = db_path
        self.cooldown_seconds = cooldown_seconds  # 5 minute cooldown per camera role
        self.last_logged = {}  # {(name, role): timestamp}
        self._init_db()

    def _init_db(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS attendance_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                employee_name TEXT NOT NULL,
                event_type TEXT NOT NULL,
                camera_id TEXT NOT NULL,
                confidence REAL,
                timestamp TEXT NOT NULL
            )
        """)
        conn.commit()
        conn.close()

    def log_event(self, event):
        """Sirf tab record karta hai jab bande ka naam maloom ho aur cooldown guzar chuka ho."""
        if not event["recognized"]:
            return

        name = event["name"]
        role = event["role"]  # "IN" ya "OUT"
        now = time.time()

        key = (name, role)
        if key in self.last_logged and (now - self.last_logged[key]) < self.cooldown_seconds:
            return  # Abhi cooldown chal raha hai, duplicate entry skip karein

        self.last_logged[key] = now
        ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO attendance_logs (employee_name, event_type, camera_id, confidence, timestamp) VALUES (?, ?, ?, ?, ?)",
            (name, role, event["camera_id"], round(event["score"], 3), ts_str)
        )
        conn.commit()
        conn.close()

        print(f"[ATTENDANCE] {ts_str} | {name} -> CHECK-{role} ({event['camera_id']}) | Score: {event['score']:.2f}")
