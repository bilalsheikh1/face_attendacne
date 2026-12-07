class CameraRepository:
    def __init__(self, db):
        """
        db: MySQLDatabase instance jo get_connection() provide karta hai
        """
        self.db = db
        self._ensure_table()

    def _ensure_table(self):
        conn = self.db.get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS cameras (
                id INT AUTO_INCREMENT PRIMARY KEY,
                camera_name VARCHAR(100) NOT NULL UNIQUE,
                camera_type ENUM('WEBCAM', 'RTSP') NOT NULL,
                source_url VARCHAR(255) NOT NULL,
                role ENUM('IN', 'OUT') NOT NULL,
                is_active TINYINT(1) DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
        cursor.close()
        conn.close()

    def add_camera(self, camera_name: str, camera_type: str, source_url: str, role: str) -> int:
        conn = self.db.get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO cameras (camera_name, camera_type, source_url, role) VALUES (%s, %s, %s, %s)",
            (camera_name.strip(), camera_type, source_url.strip(), role)
        )
        conn.commit()
        cam_id = cursor.lastrowid
        cursor.close()
        conn.close()
        return cam_id

    def get_all_cameras(self) -> list:
        conn = self.db.get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM cameras ORDER BY id DESC")
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        return rows

    def delete_camera(self, cam_db_id: int):
        conn = self.db.get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM cameras WHERE id = %s", (cam_db_id,))
        conn.commit()
        cursor.close()
        conn.close()
