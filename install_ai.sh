#!/bin/bash
# NAJDA - Installation de l'IA (YOLOv8n) sur le Raspberry Pi 5
# Lancer depuis le dossier du projet :  bash install_ai.sh
# Durée : 20 à 40 minutes (téléchargement ~1 Go). Connexion Internet nécessaire.
set -e
cd "$(dirname "$0")"

# Activer l'environnement virtuel (~/najda/venv)
if [ -f ../venv/bin/activate ]; then source ../venv/bin/activate
elif [ -f venv/bin/activate ]; then source venv/bin/activate
else echo "venv introuvable : créer-le avec  python3 -m venv --system-site-packages ~/najda/venv"; exit 1
fi

echo "== 1/4 Paquets système (OpenCV, numpy) =="
sudo apt update
sudo apt install -y python3-opencv python3-numpy

echo "== 2/4 Version de numpy du système =="
NP_MAJOR=$(/usr/bin/python3 -c "import numpy; print(numpy.__version__.split('.')[0])")
echo "numpy système : version $NP_MAJOR.x"
if [ "$NP_MAJOR" = "1" ]; then
  PIN='numpy<2'      # garder numpy 1.x pour rester compatible avec picamera2
else
  PIN='numpy'
fi

echo "== 3/4 Installation d'ultralytics + ncnn + matplotlib =="
pip install --upgrade pip
pip install "$PIN" ultralytics ncnn matplotlib flask

echo "== 4/4 Téléchargement et conversion du modèle YOLOv8n en NCNN (rapide sur Pi 5) =="
mkdir -p models
cd models
python -c "from ultralytics import YOLO; m = YOLO('yolov8n.pt'); m.export(format='ncnn', imgsz=320)"
cd ..

echo
echo "Vérification de la caméra (picamera2) avec le numpy installé :"
python -c "import picamera2, numpy; print('picamera2 OK, numpy', numpy.__version__)" || \
  echo "ATTENTION : picamera2 ne se charge plus -> me contacter avec ce message."
echo
echo "Installation terminée. Modèle prêt dans models/yolov8n_ncnn_model"
echo "Lancer le robot :  python app.py"
