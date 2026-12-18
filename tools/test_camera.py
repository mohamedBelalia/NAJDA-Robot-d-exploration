"""
NAJDA - Test de la caméra Raspberry Pi (Picamera2)
Prend 3 photos dans le dossier captures/ et affiche les infos de la caméra.

Lancer :  python test_camera.py
"""
import os
import time
from datetime import datetime

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "captures")
os.makedirs(OUT, exist_ok=True)

try:
    from picamera2 import Picamera2
except ImportError:
    print("ERREUR : picamera2 n'est pas installé.")
    print("  -> sudo apt install -y python3-picamera2")
    print("  -> et créer le venv avec --system-site-packages")
    raise SystemExit(1)

cams = Picamera2.global_camera_info()
if not cams:
    print("ERREUR : aucune caméra détectée.")
    print("  -> Pi éteint, vérifier la nappe : contacts dorés du bon côté, loquet bien fermé.")
    print("  -> Sur Pi 5, il faut une nappe 22 broches (fine) côté Pi.")
    print("  -> Tester aussi : rpicam-hello --list-cameras")
    raise SystemExit(1)

print("Caméra(s) détectée(s) :")
for i, c in enumerate(cams):
    print(f"  [{i}] {c.get('Model')}  ({c.get('Location', '')})")

picam = Picamera2()
picam.configure(picam.create_still_configuration(main={"size": (1280, 960)}))
picam.start()
print("\nMise au point / exposition (2 s)...")
time.sleep(2)

for i in range(3):
    name = datetime.now().strftime(f"test_%Y%m%d_%H%M%S_{i + 1}.jpg")
    path = os.path.join(OUT, name)
    picam.capture_file(path)
    print(f"Photo {i + 1}/3 -> {path} ({os.path.getsize(path) // 1024} Ko)")
    time.sleep(1)

picam.stop()
picam.close()
print("\nRESULTAT : caméra OK. Copier une photo sur le PC pour la voir :")
print(f"  scp mohamed@najda-robot.local:{OUT}/{name} .")
