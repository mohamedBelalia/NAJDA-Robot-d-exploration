"""
NAJDA - Caméra Raspberry Pi (Picamera2)
- flux vidéo MJPEG pour le tableau de bord
- images numpy (BGR) pour l'IA
- orientation : rotation 0 / 90 / 180 / 270 + miroir
  * 0 / 180 / miroir : corrigés par la caméra elle-même (aucun coût CPU)
  * 90 / 270         : rotation logicielle (OpenCV)
"""
import io
import os
import threading
from datetime import datetime

try:
    import numpy as np
except ImportError:          # numpy est toujours présent avec picamera2
    np = None

try:
    import cv2
except ImportError:
    cv2 = None


class _FrameBuffer(io.BufferedIOBase):
    """Reçoit chaque image JPEG de l'encodeur."""

    def __init__(self, camera):
        self.camera = camera
        self.frame = None
        self.condition = threading.Condition()

    def write(self, buf):
        data = bytes(buf)
        rot = self.camera.rotation
        if rot in (90, 270) and cv2 is not None:
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE if rot == 90
                                 else cv2.ROTATE_90_COUNTERCLOCKWISE)
                ok, enc = cv2.imencode(".jpg", img,
                                       [cv2.IMWRITE_JPEG_QUALITY, self.camera.quality])
                if ok:
                    data = enc.tobytes()
        with self.condition:
            self.frame = data
            self.condition.notify_all()
        return len(buf)


class Camera:
    def __init__(self, cfg, capture_dir):
        self.cfg = cfg
        self.capture_dir = capture_dir
        os.makedirs(capture_dir, exist_ok=True)
        self.size = tuple(cfg["size"])
        self.quality = cfg["quality"]
        self.rotation = cfg.get("rotation", 0)
        self.mirror = cfg.get("mirror", False)
        self.available = False
        self.error = "désactivée" if not cfg["enabled"] else "non démarrée"
        self.picam = None
        self.encoder_cls = None
        self.buffer = _FrameBuffer(self)
        self.lock = threading.Lock()

    # ---------------- démarrage / orientation ----------------
    def _hw_flips(self):
        """Retournements réalisés par le capteur pour la rotation demandée."""
        rot180 = self.rotation == 180
        return (self.mirror != rot180), rot180   # hflip, vflip

    def _configure_and_start(self):
        from picamera2.outputs import FileOutput
        kwargs = {"main": {"size": self.size, "format": "XRGB8888"},
                  "controls": {"FrameRate": self.cfg["fps"]}}
        hflip, vflip = self._hw_flips()
        if hflip or vflip:
            from libcamera import Transform
            kwargs["transform"] = Transform(hflip=int(hflip), vflip=int(vflip))
        self.picam.configure(self.picam.create_video_configuration(**kwargs))
        try:
            encoder = self.encoder_cls(q=self.quality)
        except TypeError:
            encoder = self.encoder_cls()
        self.picam.start_recording(encoder, FileOutput(self.buffer))

    def start(self):
        if not self.cfg["enabled"]:
            return
        try:
            from picamera2 import Picamera2
            try:
                from picamera2.encoders import JpegEncoder as Enc
            except ImportError:
                from picamera2.encoders import MJPEGEncoder as Enc
            self.encoder_cls = Enc
            self.picam = Picamera2()
            self._configure_and_start()
            self.available, self.error = True, None
        except Exception as exc:
            self.available, self.error, self.picam = False, str(exc), None

    def set_orientation(self, rotation, mirror):
        rotation = int(rotation) % 360
        if rotation not in (0, 90, 180, 270):
            raise ValueError("rotation doit être 0, 90, 180 ou 270")
        if rotation in (90, 270) and cv2 is None:
            raise ValueError("rotation 90/270 : OpenCV requis (sudo apt install python3-opencv)")
        with self.lock:
            self.rotation, self.mirror = rotation, bool(mirror)
            if self.picam is None:
                return
            try:
                self.picam.stop_recording()
            except Exception:
                pass
            self._configure_and_start()

    def stop(self):
        if self.picam is not None:
            try:
                self.picam.stop_recording()
                self.picam.close()
            except Exception:
                pass

    # ---------------- images ----------------
    def frame_size(self):
        w, h = self.size
        return (h, w) if self.rotation in (90, 270) else (w, h)

    def latest_jpeg(self, timeout=2.0):
        with self.buffer.condition:
            self.buffer.condition.wait(timeout=timeout)
            return self.buffer.frame

    def get_array(self):
        """Image courante en BGR (numpy), orientée comme le flux vidéo."""
        if not self.available or self.picam is None:
            return None
        with self.lock:
            arr = self.picam.capture_array("main")
        img = np.ascontiguousarray(arr[:, :, :3])          # XRGB8888 -> BGR
        if self.rotation == 90:
            img = np.ascontiguousarray(np.rot90(img, k=-1))
        elif self.rotation == 270:
            img = np.ascontiguousarray(np.rot90(img, k=1))
        return img

    def save_jpeg(self, folder, prefix):
        frame = self.buffer.frame
        if not self.available or not frame:
            return None
        os.makedirs(folder, exist_ok=True)
        base = datetime.now().strftime(f"{prefix}_%Y%m%d_%H%M%S")
        name, i = base + ".jpg", 1
        while os.path.exists(os.path.join(folder, name)):
            i += 1
            name = f"{base}_{i}.jpg"
        with open(os.path.join(folder, name), "wb") as f:
            f.write(frame)
        return name

    def save_annotated(self, img, boxes, label="Personne"):
        """Enregistre une image BGR avec les boîtes de détection dessinées."""
        name = datetime.now().strftime("victime_%Y%m%d_%H%M%S.jpg")
        path = os.path.join(self.capture_dir, name)
        if cv2 is None or img is None:
            return self.save_jpeg(self.capture_dir, "victime")
        out = img.copy()
        h, w = out.shape[:2]
        for b in boxes:
            x1, y1 = int(b["x1"] * w), int(b["y1"] * h)
            x2, y2 = int(b["x2"] * w), int(b["y2"] * h)
            cv2.rectangle(out, (x1, y1), (x2, y2), (40, 40, 230), 3)
            txt = f"{label} {b['conf'] * 100:.0f}%"
            cv2.rectangle(out, (x1, max(0, y1 - 24)), (x1 + 11 * len(txt), y1), (40, 40, 230), -1)
            cv2.putText(out, txt, (x1 + 4, max(14, y1 - 7)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55, (255, 255, 255), 2)
        stamp = datetime.now().strftime("NAJDA  %d/%m/%Y %H:%M:%S")
        cv2.putText(out, stamp, (8, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)
        cv2.imwrite(path, out)
        return name
