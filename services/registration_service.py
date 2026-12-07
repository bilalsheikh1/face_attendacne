import os
import shutil
import cv2
import numpy as np


class UserRegistrationService:
    def __init__(self, shared_engine, vector_store, db, storage_dir="storage/known_faces"):
        self.engine = shared_engine
        self.vector_store = vector_store
        self.db = db
        self.storage_dir = storage_dir
        os.makedirs(storage_dir, exist_ok=True)

    @staticmethod
    def _is_blurry(image, threshold=55.0):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        variance = cv2.Laplacian(gray, cv2.CV_64F).var()
        return variance < threshold, variance

    def register_user(self, employee_code: str, full_name: str, department: str, image_bytes_list: list):
        employee_code = employee_code.strip().upper()
        full_name = full_name.strip()

        # Validation 1: Image Count (3 ya 4 photos lazmi hain)
        if not (2 <= len(image_bytes_list) <= 4):
            return {
                "success": False,
                "error": f"Kam az kam 2 aur zyada se zyada 4 clear images upload karein (Uploaded: {len(image_bytes_list)})."
            }

        # Validation 2: MySQL Duplicate Employee Code Check
        if self.db.employee_exists(employee_code):
            return {
                "success": False,
                "error": f"Employee Code '{employee_code}' pehle se MySQL database mein registered hai."
            }

        valid_embeddings = []
        decoded_images = []

        # Validation 3: Har Image Ki Clarity, Single Face aur Face Size Check
        for idx, img_bytes in enumerate(image_bytes_list, start=1):
            np_arr = np.frombuffer(img_bytes, np.uint8)
            img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)

            if img is None:
                return {"success": False, "error": f"Image #{idx} invalid ya corrupt hai."}

            blurry, blur_score = self._is_blurry(img, threshold=50.0)
            if blurry:
                return {
                    "success": False,
                    "error": f"Image #{idx} dhundli (blurry) hai (Clarity: {blur_score:.1f}). Saaf tasveer upload karein."
                }

            with self.engine._lock:
                faces = self.engine.app.get(img)

            if len(faces) == 0:
                return {"success": False, "error": f"Image #{idx} mein koi chehra detect nahi hua."}

            if len(faces) > 1:
                return {
                    "success": False,
                    "error": f"Image #{idx} mein {len(faces)} chehre hain. Sirf ek bande ki solo photo upload karein."
                }

            face = faces[0]
            box_w = face.bbox[2] - face.bbox[0]
            box_h = face.bbox[3] - face.bbox[1]

            if face.det_score < 0.65 or box_w < 80 or box_h < 80:
                return {
                    "success": False,
                    "error": f"Image #{idx} mein chehra bohot chota ya kam roshni mein hai. Qareeb se clear photo lein."
                }

            valid_embeddings.append(face.normed_embedding)
            decoded_images.append(img)

        # Validation 4: Same Face Consistency (Kya tamam 3-4 images ek hi insaan ki hain?)
        for i in range(len(valid_embeddings)):
            for j in range(i + 1, len(valid_embeddings)):
                sim = float(np.dot(valid_embeddings[i], valid_embeddings[j]))
                if sim < 0.50:
                    return {
                        "success": False,
                        "error": f"Image #{i+1} aur Image #{j+1} ek hi insaan ki nahi lag rahin (Match Score: {sim:.2f}). Tamam photos apni hi upload karein."
                    }

        # Master 512-d Normalized Embedding banayein
        mean_emb = np.mean(valid_embeddings, axis=0)
        mean_emb = (mean_emb / np.linalg.norm(mean_emb)).reshape(1, -1).astype("float32")

        # Duplicate Face Check (Kahin yeh banda kisi aur employee code se pehle to registered nahi?)
        matched_user, dup_score = self.vector_store.search(mean_emb, threshold=0.60)
        if matched_user is not None:
            return {
                "success": False,
                "error": f"Yeh chehra pehle se '{matched_user['full_name']}' ({matched_user['employee_code']}) ke naam se registered hai."
            }

        # Step 5: Images Folder Save + MySQL Insert + Live FAISS Update (Transaction Safe)
        user_folder = os.path.join(self.storage_dir, f"{employee_code}_{full_name.replace(' ', '_')}")
        os.makedirs(user_folder, exist_ok=True)

        try:
            for idx, img in enumerate(decoded_images, start=1):
                cv2.imwrite(os.path.join(user_folder, f"face_{idx}.jpg"), img)

            # MySQL 'users' table mein insert karein
            new_user_id = self.db.insert_user(
                employee_code=employee_code,
                full_name=full_name,
                department=department,
                folder_path=user_folder,
                embedding=mean_emb
            )

            # Live FAISS index mein add karein
            self.vector_store.add_user(new_user_id, employee_code, full_name, mean_emb)

            return {
                "success": True,
                "message": f"User '{full_name}' kamyabi se register ho gaya hai!",
                "user": {
                    "id": new_user_id,
                    "employee_code": employee_code,
                    "full_name": full_name,
                    "department": department
                }
            }

        except Exception as e:
            # Agar MySQL fail ho to folder clean kar dein taake junk files na rahein
            if os.path.exists(user_folder):
                shutil.rmtree(user_folder)
            return {"success": False, "error": f"Database Error: {str(e)}"}
