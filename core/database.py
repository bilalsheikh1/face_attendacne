import mysql.connector
import numpy as np


class MySQLDatabase:
    def __init__(self, host="localhost", user="root", password="", database="face_attendance_db"):
        self.config = {
            "host": host,
            "user": user,
            "password": password,
            "database": database
        }
        self._init_database_and_tables()

    def get_connection(self):
        return mysql.connector.connect(**self.config)

    def _init_database_and_tables(self):
        temp_conn = mysql.connector.connect(
            host=self.config["host"],
            user=self.config["user"],
            password=self.config["password"]
        )
        cursor = temp_conn.cursor()
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS {self.config['database']}")
        temp_conn.close()

        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INT AUTO_INCREMENT PRIMARY KEY,
                employee_code VARCHAR(50) NOT NULL UNIQUE,
                full_name VARCHAR(100) NOT NULL,
                department VARCHAR(100) DEFAULT NULL,
                image_folder_path VARCHAR(255) NOT NULL,
                face_embedding LONGBLOB NOT NULL,
                status ENUM('active', 'inactive') DEFAULT 'active',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS attendance_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                user_id INT NOT NULL,
                event_type ENUM('IN', 'OUT') NOT NULL,
                camera_id VARCHAR(100) NOT NULL,
                confidence FLOAT NOT NULL,
                logged_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS guest_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                guest_code VARCHAR(50) NOT NULL,
                event_type ENUM('IN', 'OUT') NOT NULL,
                camera_id VARCHAR(100) NOT NULL,
                snapshot_path VARCHAR(255) NOT NULL,
                logged_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.commit()
        cursor.close()
        conn.close()
        print("[MySQL] Database & Tables ('users', 'attendance_logs', 'guest_logs') ready.")

    def employee_exists(self, employee_code: str) -> bool:
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE employee_code = %s", (employee_code,))
        exists = cursor.fetchone() is not None
        cursor.close()
        conn.close()
        return exists

    def insert_user(self, employee_code: str, full_name: str, department: str, folder_path: str, embedding: np.ndarray) -> int:
        conn = self.get_connection()
        cursor = conn.cursor()
        emb_bytes = embedding.astype("float32").tobytes()
        query = """
            INSERT INTO users (employee_code, full_name, department, image_folder_path, face_embedding)
            VALUES (%s, %s, %s, %s, %s)
        """
        cursor.execute(query, (employee_code, full_name, department, folder_path, emb_bytes))
        conn.commit()
        user_id = cursor.lastrowid
        cursor.close()
        conn.close()
        return user_id

    def get_all_active_users(self):
        conn = self.get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT id, employee_code, full_name, face_embedding FROM users WHERE status = 'active'")
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return rows

    def insert_attendance(self, user_id: int, event_type: str, camera_id: str, confidence: float):
        conn = self.get_connection()
        cursor = conn.cursor()
        query = """
            INSERT INTO attendance_logs (user_id, event_type, camera_id, confidence)
            VALUES (%s, %s, %s, %s)
        """
        cursor.execute(query, (user_id, event_type, camera_id, round(confidence, 3)))
        conn.commit()
        cursor.close()
        conn.close()

    def insert_guest_log(self, guest_code: str, event_type: str, camera_id: str, snapshot_path: str):
        conn = self.get_connection()
        cursor = conn.cursor()
        query = """
            INSERT INTO guest_logs (guest_code, event_type, camera_id, snapshot_path)
            VALUES (%s, %s, %s, %s)
        """
        cursor.execute(query, (guest_code, event_type, camera_id, snapshot_path))
        conn.commit()
        cursor.close()
        conn.close()

    def get_recent_attendance(self, limit=50):
        conn = self.get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT a.id, u.employee_code, u.full_name, u.department,
                   a.event_type, a.camera_id, a.confidence,
                   CAST(a.logged_at AS CHAR) AS logged_at
            FROM attendance_logs a
            JOIN users u ON a.user_id = u.id
            ORDER BY a.id DESC LIMIT %s
        """, (int(limit),))
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return rows

    def get_recent_guests(self, limit=50):
        conn = self.get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT id, guest_code, event_type, camera_id, snapshot_path,
                   CAST(logged_at AS CHAR) AS logged_at
            FROM guest_logs
            ORDER BY id DESC LIMIT %s
        """, (int(limit),))
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return rows

    def get_last_user_event(self, user_id: int) -> str | None:
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT event_type FROM attendance_logs WHERE user_id = %s ORDER BY id DESC LIMIT 1",
            (user_id,)
        )
        row = cursor.fetchone()
        cursor.close()
        conn.close()
        return row[0] if row else None

    def get_filtered_attendance(self, start_date=None, end_date=None, employee_query=None, event_type=None, limit=200):
        conn = self.get_connection()
        cursor = conn.cursor(dictionary=True)

        query = """
            SELECT a.id, u.employee_code, u.full_name, u.department,
                   a.event_type, a.camera_id, a.confidence,
                   CAST(a.logged_at AS CHAR) AS logged_at
            FROM attendance_logs a
            JOIN users u ON a.user_id = u.id
            WHERE 1=1
        """
        params = []

        if start_date:
            query += " AND DATE(a.logged_at) >= %s"
            params.append(start_date)

        if end_date:
            query += " AND DATE(a.logged_at) <= %s"
            params.append(end_date)

        if employee_query:
            query += " AND (u.employee_code LIKE %s OR u.full_name LIKE %s)"
            like_val = f"%{employee_query.strip()}%"
            params.extend([like_val, like_val])

        if event_type and event_type in ("IN", "OUT"):
            query += " AND a.event_type = %s"
            params.append(event_type)

        query += " ORDER BY a.id DESC LIMIT %s"
        params.append(int(limit))

        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return rows


