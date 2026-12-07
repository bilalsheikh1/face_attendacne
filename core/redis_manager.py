import redis


class RedisStateManager:
    def __init__(self, host="localhost", port=6379, db=0):
        self.client = redis.Redis(host=host, port=port, db=db, decode_responses=True)
        try:
            self.client.ping()
            print("[Redis] Connected successfully.")
        except redis.ConnectionError as e:
            print(f"[Redis ERROR] Connection failed: {e}")

    def is_track_resolved(self, camera_id: str, track_id: int) -> dict | None:
        """Check karta hai ke kya yeh Track ID pehle se pehchani ja chuki hai (Known ya Guest)."""
        key = f"track:{camera_id}:{track_id}"
        data = self.client.hgetall(key)
        return data if data else None

    def mark_track_resolved(self, camera_id: str, track_id: int, status: str, label: str, ttl=120):
        """
        Track ID ko Redis mein lock kar deta hai taake ArcFace dobara is par na chale.
        status: 'KNOWN' ya 'GUEST'
        """
        key = f"track:{camera_id}:{track_id}"
        self.client.hset(key, mapping={"status": status, "label": label})
        self.client.expire(key, ttl)  # 2 minute baad auto-clean

    def can_log_attendance(self, user_id: int, requested_role: str, db, min_gap_seconds=60) -> str | None:
        """
        State Machine Check:
        1. Agar current state 'IN' hai to sirf 'OUT' allow hoga.
        2. Agar current state 'OUT' (ya None) hai to sirf 'IN' allow hoga.
        3. Agar camera role 'BOTH' hai to current state ke hisab se auto 'IN' ya 'OUT' decide karega.
        """
        state_key = f"emp_state:user_{user_id}"
        time_key = f"emp_last_time:user_{user_id}"

        # Agar abhi 60 second ke andar koi entry hui hai to skip karein (bounce protection)
        if self.client.exists(time_key):
            return None

        # Redis se current state dekhein; agar Redis mein nahi hai to MySQL se aakhri event lein
        current_state = self.client.get(state_key)
        if current_state is None:
            current_state = db.get_last_user_event(user_id) or "OUT"
            self.client.set(state_key, current_state)

        # Target action decide karein
        if requested_role == "BOTH":
            target_action = "OUT" if current_state == "IN" else "IN"
        else:
            target_action = requested_role

        # State validation: IN ke baad sirf OUT, aur OUT ke baad sirf IN
        if current_state == target_action:
            return None  # Pehle se isi state mein hai, reject karein!

        # State update karein aur 60s ka anti-bounce lock lagayein
        self.client.set(state_key, target_action)
        self.client.set(time_key, "1", ex=min_gap_seconds)
        return target_action

    def check_and_set_guest_cooldown(self, camera_id: str, track_id: int, cooldown_seconds=300) -> bool:
        """Ek hi guest track ID ki duplicate MySQL entry rokne ke liye."""
        key = f"guest_logged:{camera_id}:{track_id}"
        is_new_guest = self.client.set(key, "1", ex=cooldown_seconds, nx=True)
        return bool(is_new_guest)

    def clear_project_cache(self, cache_type: str = "all") -> int:
        """
        Sirf FaceAttendance project ki Redis keys clear karta hai (doosre projects safe rehte hain).
        cache_type: 'all', 'tracks', 'cooldowns', ya 'guests'
        """
        patterns = {
            "all": ["track:*", "att_cooldown:*", "guest_logged:*"],
            "tracks": ["track:*"],
            "cooldowns": ["att_cooldown:*"],
            "guests": ["guest_logged:*"]
        }

        target_patterns = patterns.get(cache_type)
        if not target_patterns:
            raise ValueError("Invalid cache_type. Use: all, tracks, cooldowns, or guests")

        deleted_count = 0
        for pattern in target_patterns:
            keys = list(self.client.scan_iter(match=pattern))
            if keys:
                deleted_count += self.client.delete(*keys)

        print(f"[Redis] Cleared {deleted_count} keys for type '{cache_type}'.")
        return deleted_count
