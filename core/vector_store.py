import os
import pickle
import numpy as np
import faiss


class FaceVectorStore:
    def __init__(self, index_dir="storage/faiss_index", dimension=512):
        self.index_dir = index_dir
        self.dimension = dimension
        self.index_path = os.path.join(index_dir, "faces.index")
        self.meta_path = os.path.join(index_dir, "users_meta.pkl")

        os.makedirs(index_dir, exist_ok=True)
        self.index = faiss.IndexFlatIP(self.dimension)
        self.users_meta = []

    def _ensure_l2_normalized(self, embedding: np.ndarray) -> np.ndarray:
        """
        Safety Check: Har embedding ko float32 aur contiguous array bana kar
        FAISS ke built-in L2 normalization se guzarta hai (norm = 1.0 guarantee).
        """
        emb = np.ascontiguousarray(embedding.reshape(1, self.dimension), dtype="float32")
        faiss.normalize_L2(emb)
        return emb

    def sync_from_mysql(self, db):
        """MySQL 'users' table se tamam active users load kar ke FAISS index banata hai."""
        users = db.get_all_active_users()
        self.index = faiss.IndexFlatIP(self.dimension)
        self.users_meta = []

        for u in users:
            raw_emb = np.frombuffer(u["face_embedding"], dtype="float32")
            safe_emb = self._ensure_l2_normalized(raw_emb)  # Safety check on DB load
            self.index.add(safe_emb)
            self.users_meta.append({
                "user_id": u["id"],
                "employee_code": u["employee_code"],
                "full_name": u["full_name"]
            })

        self.save()
        print(f"[FAISS] Synced & L2-verified {len(self.users_meta)} active users from MySQL.")

    def add_user(self, user_id: int, employee_code: str, full_name: str, embedding: np.ndarray):
        """Naye user ki embedding ko L2-verify kar ke live FAISS index aur disk par save karta hai."""
        safe_emb = self._ensure_l2_normalized(embedding)  # Safety check before insert
        self.index.add(safe_emb)
        self.users_meta.append({
            "user_id": user_id,
            "employee_code": employee_code,
            "full_name": full_name
        })
        self.save()

    def save(self):
        faiss.write_index(self.index, self.index_path)
        with open(self.meta_path, "wb") as f:
            pickle.dump(self.users_meta, f)

    def search(self, query_embedding: np.ndarray, threshold=0.50):
        if self.index.ntotal == 0:
            return None, 0.0
        safe_query = self._ensure_l2_normalized(query_embedding)  # Safety check before search
        scores, indices = self.index.search(safe_query, k=1)
        best_score = float(scores[0][0])
        if best_score >= threshold:
            return self.users_meta[indices[0][0]], best_score
        return None, best_score
