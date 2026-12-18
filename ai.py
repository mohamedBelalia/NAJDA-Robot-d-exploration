"""
NAJDA - IA embarquée : détection de victimes (personnes) avec YOLOv8n
Le modèle tourne directement sur le Raspberry Pi 5, sans Internet.

Ordre de recherche du modèle :
  1. models/yolov8n_ncnn_model   (format NCNN, le plus rapide sur Pi 5)
  2. models/yolov8n.pt           (format PyTorch)
  3. yolov8n.pt                  (téléchargé automatiquement la 1re fois)
Installation : bash install_ai.sh
"""
import os
import threading
import time
from collections import deque

import numpy as np

PERSON_CLASS = 0   # classe "person" du jeu de données COCO


def _to_numpy(t):
    return t.cpu().numpy() if hasattr(t, "cpu") else np.asarray(t)


def load_model(model_dir):
    """Charge YOLOv8n. Renvoie (modèle, nom du backend) ou lève une exception."""
    from ultralytics import YOLO
    ncnn = os.path.join(model_dir, "yolov8n_ncnn_model")
    pt = os.path.join(model_dir, "yolov8n.pt")
    if os.path.isdir(ncnn):
        return YOLO(ncnn, task="detect"), "YOLOv8n (NCNN)"
    if os.path.isfile(pt):
        return YOLO(pt), "YOLOv8n (PyTorch)"
    return YOLO("yolov8n.pt"), "YOLOv8n (PyTorch)"


def detect_persons(model, img, imgsz=320, min_conf=0.25):
    """Détecte les personnes dans une image BGR.
    Renvoie une liste de boîtes normalisées {x1, y1, x2, y2, conf} (0..1)."""
    res = model.predict(img, imgsz=imgsz, conf=min_conf, classes=[PERSON_CLASS],
                        verbose=False)[0]
    boxes = []
    if res.boxes is not None and len(res.boxes) > 0:
        xyxyn = _to_numpy(res.boxes.xyxyn)
        conf = _to_numpy(res.boxes.conf)
        cls = _to_numpy(res.boxes.cls) if res.boxes.cls is not None else np.zeros(len(conf))
        for (x1, y1, x2, y2), c, k in zip(xyxyn, conf, cls):
            if int(k) == PERSON_CLASS:
                boxes.append({"x1": float(x1), "y1": float(y1), "x2": float(x2),
                              "y2": float(y2), "conf": float(c)})
    boxes.sort(key=lambda b: b["conf"], reverse=True)
    return boxes


class VictimDetector(threading.Thread):
    """Analyse en continu les images de la caméra (quelques images par seconde)."""

    def __init__(self, camera, cfg, model_dir, on_victim):
        super().__init__(daemon=True)
        self.camera = camera
        self.cfg = dict(cfg)
        self.model_dir = model_dir
        self.on_victim = on_victim
        self.enabled = cfg["enabled"]
        self.threshold = cfg["threshold"]
        self.model = None
        self.backend = None
        self.available = False
        self.error = "chargement..."
        self.latencies = deque(maxlen=50)
        self.loop_times = deque(maxlen=20)
        self.inferences = 0
        self.streak = 0
        self.last = {"persons": [], "time": 0.0, "best": 0.0}
        self.lock = threading.Lock()

    # ---------------- chargement ----------------
    def load(self):
        try:
            self.model, self.backend = load_model(self.model_dir)
            dummy = np.zeros((self.cfg["imgsz"], self.cfg["imgsz"], 3), np.uint8)
            detect_persons(self.model, dummy, self.cfg["imgsz"])    # préchauffage
            self.available, self.error = True, None
        except ImportError:
            self.available = False
            self.error = "bibliothèque ultralytics non installée (lancer : bash install_ai.sh)"
        except Exception as exc:
            self.available, self.error = False, f"modèle non chargé : {exc}"

    # ---------------- boucle ----------------
    def run(self):
        self.load()
        period = 1.0 / max(0.5, self.cfg["max_fps"])
        while True:
            start = time.monotonic()
            if not (self.enabled and self.available and self.camera.available):
                self.streak = 0
                time.sleep(0.3)
                continue
            try:
                img = self.camera.get_array()
                if img is None:
                    time.sleep(0.2)
                    continue
                t0 = time.perf_counter()
                boxes = detect_persons(self.model, img, self.cfg["imgsz"])
                latency = (time.perf_counter() - t0) * 1000
                persons = [b for b in boxes if b["conf"] >= self.threshold]
                with self.lock:
                    self.latencies.append(latency)
                    self.inferences += 1
                    self.last = {"persons": persons, "time": time.time(),
                                 "best": boxes[0]["conf"] if boxes else 0.0}
                self.streak = self.streak + 1 if persons else 0
                if self.streak >= self.cfg["confirm_frames"]:
                    self.on_victim(persons[0]["conf"], img, persons)
                    self.streak = 0
            except Exception as exc:
                self.error = f"erreur d'analyse : {exc}"
                time.sleep(1.0)
            elapsed = time.monotonic() - start
            time.sleep(max(0.0, period - elapsed))
            self.loop_times.append(time.monotonic() - start)

    # ---------------- état pour le tableau de bord ----------------
    def status(self):
        with self.lock:
            lat = list(self.latencies)
            loops = list(self.loop_times)
            last = dict(self.last)
        age = time.time() - last["time"] if last["time"] else None
        return {
            "available": self.available,
            "backend": self.backend,
            "error": self.error,
            "enabled": self.enabled,
            "threshold": self.threshold,
            "latency_ms": round(sum(lat) / len(lat), 1) if lat else None,
            "fps": round(len(loops) / sum(loops), 1) if loops and sum(loops) > 0 else None,
            "inferences": self.inferences,
            "persons": last["persons"] if age is not None and age < 1.5 else [],
            "best": round(last["best"], 3),
        }
