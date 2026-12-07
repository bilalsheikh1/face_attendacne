import os
import time
import cv2
import numpy as np
import faiss
import supervision as sv
from insightface.app import FaceAnalysis
from insightface.utils import face_align


class AISurveillanceSystem:
    def __init__(self, mode="live", known_faces_dir="known_faces", threshold=0.50):
        """
        mode: 'live' (RTSP ke liye fast 'buffalo_s') ya 'recorded' (CCTV video ke liye accurate 'buffalo_l')
        known_faces_dir: Folder jahan har bande ki tasveer ho (e.g., Bilal.jpg, Ahmed.png)
        threshold: Cosine similarity threshold (0.45 se 0.55 ke darmiyan best hai)
        """
        self.mode = mode
        self.threshold = threshold
        self.max_attempts = 5

        model_pack = "buffalo_s" if mode == "live" else "buffalo_l"
        print(f"[INFO] Initializing InsightFace ({model_pack}) in '{mode}' mode...")

        # GPU ho to ['CUDAExecutionProvider', 'CPUExecutionProvider'] use karein
        self.app = FaceAnalysis(name=model_pack, providers=["CPUExecutionProvider"])
        self.app.prepare(ctx_id=0, det_size=(640, 640))

        # Detection aur Recognition models ko alag-alag extract karein (Speed Optimization)
        self.det_model = self.app.det_model
        self.rec_model = self.app.models["recognition"]

        # ByteTrack Tracker setup
        self.tracker = sv.ByteTrack(
            track_activation_threshold=0.25,
            lost_track_buffer=30,
            frame_rate=25
        )

        # FAISS Vector Database Setup
        self.dimension = 512
        self.faiss_index = faiss.IndexFlatIP(self.dimension)
        self.known_names = []

        # Tracked IDs ka record: { track_id: {"name": str, "recognized": bool, "attempts": int, "score": float} }
        self.tracked_identities = {}

        # Known faces load karein
        self.load_known_faces(known_faces_dir)

    def load_known_faces(self, folder_path):
        """Folder mein maujood tamam images se embeddings nikal kar FAISS mein save karta hai."""
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            print(f"[WARNING] '{folder_path}' folder banaya gaya hai. Ismein logon ki photos dalein (e.g., Bilal.jpg).")
            return

        for filename in os.listdir(folder_path):
            if filename.lower().endswith((".jpg", ".jpeg", ".png")):
                person_name = os.path.splitext(filename)[0]
                img_path = os.path.join(folder_path, filename)
                img = cv2.imread(img_path)

                if img is None:
                    continue

                faces = self.app.get(img)
                if len(faces) > 0:
                    # Sab se bara chehra (primary face) select karein
                    primary_face = max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
                    emb = primary_face.normed_embedding.reshape(1, -1).astype("float32")
                    self.faiss_index.add(emb)
                    self.known_names.append(person_name)
                    print(f"[DB] Registered: {person_name}")
                else:
                    print(f"[WARNING] Face detect nahi hua: {filename}")

    def get_embedding_from_landmarks(self, frame, kps):
        """Sirf 5 facial landmarks (kps) ki madad se face crop/align kar ke fast embedding nikalta hai."""
        aligned_face = face_align.norm_crop(frame, landmark=kps)
        embedding = self.rec_model.get_feat(aligned_face).flatten()
        # L2 Normalization (Cosine similarity ke liye zaroori)
        norm = np.linalg.norm(embedding)
        if norm > 0:
            embedding = embedding / norm
        return embedding.reshape(1, -1).astype("float32")

    @staticmethod
    def compute_iou(boxA, boxB):
        """Tracker box aur detected face box ko match karne ke liye IoU calculation."""
        xA = max(boxA[0], boxB[0])
        yA = max(boxA[1], boxB[1])
        xB = min(boxA[2], boxB[2])
        yB = min(boxA[3], boxB[3])
        interArea = max(0, xB - xA) * max(0, yB - yA)
        boxAArea = (boxA[2] - boxA[0]) * (boxA[3] - boxA[1])
        boxBArea = (boxB[2] - boxB[0]) * (boxB[3] - boxB[1])
        denom = float(boxAArea + boxBArea - interArea)
        return interArea / denom if denom > 0 else 0.0

    def run(self, source, frame_skip=2, save_output_path=None):
        """
        source: RTSP link (e.g., 'rtsp://user:pass@ip:554/stream') ya video file ('video.mp4')
        frame_skip: Live stream mein har Nth frame process karne ke liye (1 = har frame, 2 = har doosra frame)
        """
        cap = cv2.VideoCapture(source)
        if not cap.isOpened():
            print(f"[ERROR] Video source open nahi ho saka: {source}")
            return

        writer = None
        if save_output_path:
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(save_output_path, fourcc, fps, (width, height))

        frame_count = 0
        prev_time = time.time()

        print("[INFO] Surveillance shuru ho gayi hai. Band karne ke liye 'q' dabayein.")

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                if self.mode == "live":
                    print("[WARNING] RTSP stream drop hui, 2 second baad reconnect kar rahe hain...")
                    time.sleep(2)
                    cap = cv2.VideoCapture(source)
                    continue
                else:
                    print("[INFO] Recorded video mukammal ho gayi.")
                    break

            frame_count += 1
            if frame_count % frame_skip != 0:
                continue

            # STEP 1: Sirf Fast Face Detection chalayein (Recognition abhi nahi chalegi)
            bboxes, kpss = self.det_model.detect(frame, max_num=0, metric="default")

            if bboxes is not None and len(bboxes) > 0:
                xyxy = bboxes[:, :4]
                confidences = bboxes[:, 4]

                detections = sv.Detections(xyxy=xyxy, confidence=confidences)
                # STEP 2: ByteTrack se har face ko permanent Track ID dein
                tracked_detections = self.tracker.update_with_detections(detections)

                for i, track_id in enumerate(tracked_detections.tracker_id):
                    t_box = tracked_detections.xyxy[i].astype(int)

                    # Pehle check karein ke kya yeh Track ID pehle se pehchani ja chuki hai
                    person = self.tracked_identities.get(
                        track_id,
                        {"name": "Unknown", "recognized": False, "attempts": 0, "score": 0.0}
                    )

                    # STEP 3: Heavy ArcFace Recognition SIRF tab chalayein jab ID abhi tak Unknown ho
                    if not person["recognized"] and person["attempts"] < self.max_attempts and self.faiss_index.ntotal > 0:
                        # Is tracker box se match hone wale keypoints (kps) dhoondhein
                        best_iou = 0.0
                        matched_kps = None
                        for idx, det_box in enumerate(xyxy):
                            iou = self.compute_iou(t_box, det_box)
                            if iou > best_iou:
                                best_iou = iou
                                matched_kps = kpss[idx]

                        if matched_kps is not None and best_iou > 0.3:
                            query_emb = self.get_embedding_from_landmarks(frame, matched_kps)
                            scores, indices = self.faiss_index.search(query_emb, k=1)

                            best_score = float(scores[0][0])
                            if best_score >= self.threshold:
                                matched_name = self.known_names[indices[0][0]]
                                person["name"] = matched_name
                                person["recognized"] = True
                                person["score"] = best_score
                                # Yahan apna Database / API alert trigger karein (sirf 1 baar chalega)
                                print(f"[EVENT] {time.strftime('%Y-%m-%d %H:%M:%S')} | ID:{track_id} -> {matched_name} ({best_score:.2f})")

                        person["attempts"] += 1
                        self.tracked_identities[track_id] = person

                    # STEP 4: Visual Overlay Draw Karein
                    color = (0, 255, 0) if person["recognized"] else (0, 0, 255)
                    label = f"ID:{track_id} {person['name']}"
                    if person["recognized"]:
                        label += f" ({person['score']:.2f})"

                    cv2.rectangle(frame, (t_box[0], t_box[1]), (t_box[2], t_box[3]), color, 2)
                    cv2.putText(frame, label, (t_box[0], max(20, t_box[1] - 10)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

            # FPS Calculate aur Display karein
            curr_time = time.time()
            fps_display = 1.0 / max(1e-5, (curr_time - prev_time))
            prev_time = curr_time
            cv2.putText(frame, f"Mode: {self.mode.upper()} | FPS: {fps_display:.1f}",
                        (15, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

            if writer:
                writer.write(frame)

            cv2.imshow("AI Surveillance Pipeline", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

        cap.release()
        if writer:
            writer.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    # --- OPTION 1: LIVE RTSP STREAM KE LIYE ---
    # system = AISurveillanceSystem(mode="live", known_faces_dir="known_faces", threshold=0.50)
    # system.run(source="rtsp://admin:password@192.168.1.100:554/stream1", frame_skip=2)

    # --- OPTION 2: RECORDED CCTV VIDEO KE LIYE ---
