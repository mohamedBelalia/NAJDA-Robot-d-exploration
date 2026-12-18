# NAJDA - Robot d'exploration et d'assistance en situation de catastrophe

Raspberry Pi 5 · Flask · gpiozero · Picamera2 · YOLOv8n (IA embarquée)

## Contenu

| Fichier | Rôle |
|---|---|
| `app.py` | Programme principal : pilotage, mode automatique, serveur web |
| `config.py` | **Toutes les broches et tous les réglages** |
| `camera.py` | Caméra : vidéo en direct, photos, orientation (0/90/180/270° + miroir) |
| `ai.py` | IA : détection de victimes (personnes) avec YOLOv8n |
| `evaluate_ai.py` | Métriques de l'IA pour le rapport (précision, rappel, F1, latence, graphiques) |
| `install_ai.sh` | Installation de l'IA (une seule fois) |
| `notifier.py` | Alertes par email (Resend) : personne détectée, feu |
| `logbook.py` | Journal de mission en CSV (`logs/journal.csv`) |
| `templates/`, `static/` | Tableau de bord web |
| `tools/` | Tests et diagnostics (ultrason, feu, IR, caméra) |
| `captures/` | Photos (manuelles, victimes, dangers) |
| `dataset/` | Jeu de test de l'IA (`person/`, `no_person/`) |
| `logs/` | Journal CSV + missions archivées |
| `reports/` | Résultats de `evaluate_ai.py` |

## Installation

1. Copier le zip sur le Pi (PowerShell Windows, nouvelle fenêtre) :
   ```powershell
   cd $HOME\Downloads
   scp najda_dashboard.zip mohamed@najda-robot.local:~/najda/
   ```
2. Sur le Pi :
   ```bash
   cd ~/najda
   unzip -o najda_dashboard.zip
   cp motor_config.json najda_dashboard/        # réglage des moteurs (si présent)
   cd najda_dashboard
   bash install_ai.sh                           # une seule fois, 20-40 min
   ```
3. Lancer :
   ```bash
   source ~/najda/venv/bin/activate
   python app.py
   ```
   Ouvrir **http://najda-robot.local:5000**

Sans `install_ai.sh`, tout fonctionne sauf l'IA (le tableau de bord l'indique).

## Fonctionnement

**Mode automatique (conduite intelligente)**
1. Avance à la vitesse choisie et **ralentit progressivement** à moins de 70 cm d'un obstacle.
2. Obstacle à moins de 30 cm : recule, le servo regarde à gauche, à droite et au centre,
   puis choisit : tout droit si c'est devenu le plus dégagé, sinon le côté le plus libre
   (si les deux côtés se valent, il alterne pour ne pas tourner en rond).
3. **Robot coincé** (il avance mais la distance ne change plus pendant 3 s) : traité comme un obstacle.
4. **Capteur IR arrière** : le robot ne recule jamais s'il y a un obstacle derrière.
5. Les deux côtés bloqués, ou 4 obstacles en 20 s (zone sans issue) : demi-tour.
   Après 4 demi-tours sans passage : arrêt « PIÉGÉ », reprendre en manuel.
6. **Feu / chaleur** : recule, fait demi-tour, s'arrête si le danger persiste,
   photo + email. Repart quand la zone redevient sûre.
7. **Personne détectée par l'IA** (2 images de suite) : arrêt, alerte rouge, photo annotée,
   **email avec la photo**, attente du bouton « Prise en charge · reprendre ».

**Mode manuel** : pavé directionnel ou clavier (flèches / Z Q S D, espace = stop).
Avancer est bloqué à moins de 15 cm, reculer est bloqué si l'IR arrière voit un obstacle.

**Sécurité** : arrêt si plus de commande (bouton relâché, Wi-Fi coupé), arrêt si l'ultrason
ne répond plus, bouton ARRÊT D'URGENCE.

## Alertes par email (Resend)

Réglages dans `config.py`, section `EMAIL` (clé API, destinataire). Dans le tableau de bord,
carte « Alertes par email » : activer / désactiver, choisir personne et/ou feu,
**« Envoyer un email de test »**. Un email au maximum par minute et par type.
Avec l'expéditeur de test `onboarding@resend.dev`, Resend n'envoie qu'à l'adresse
du compte Resend. Le Pi doit avoir accès à Internet.

## Journal CSV

Chaque événement est écrit tout de suite dans `logs/journal.csv`
(date, heure, niveau, type, message, mode, état, distance, photo).
Bouton **« ⬇ Journal CSV »** : téléchargement avec une colonne `lien_photo`
(lien direct vers l'image). S'ouvre dans Excel.
**« Nouvelle mission »** archive le journal (`logs/mission_<date>.csv`) et remet les compteurs à zéro ;
les missions précédentes se téléchargent depuis la liste du journal.

## Caméra : orientation

Dans le tableau de bord, sous la vidéo : **0° / 90° / 180° / 270°** et **Miroir**.
Le choix est enregistré (`settings.json`) et réappliqué au prochain démarrage.
0°/180°/miroir sont corrigés par la caméra elle-même ; 90°/270° par OpenCV.

## IA : détection de victimes

- Modèle : **YOLOv8n** pré-entraîné sur COCO (classe « person »), converti en **NCNN**
  pour le Raspberry Pi 5, entrée 320 px, environ 3-5 analyses par seconde.
- Réglages dans le tableau de bord : activer / désactiver, **seuil de confiance**.
- Indicateurs en direct : images/s, latence, confiance, nombre d'analyses.

### Obtenir les métriques pour le rapport

1. Dans le tableau de bord, carte « Intelligence artificielle » : placer une personne (ou un
   mannequin, une photo imprimée) devant la caméra et cliquer **« + Avec personne »** ;
   faire de même sans personne avec **« + Sans personne »**. Viser **au moins 50 + 50 images**,
   dans des situations variées (debout, allongée, partiellement cachée, lumière faible...).
2. Arrêter `app.py` (Ctrl+C), puis :
   ```bash
   python evaluate_ai.py
   ```
3. Résultats dans `reports/` : `metrics.json`, `predictions.csv`,
   `confusion_matrix.png`, `threshold_curve.png`, `latency.png`.
   Le script indique aussi le seuil qui donne le meilleur F1.

## Câblage

| Élément | Raspberry Pi 5 |
|---|---|
| L298N ENA / IN1 / IN2 | pins 32 / 29 / 31 |
| L298N ENB / IN3 / IN4 | pins 33 / 35 / 37 |
| L298N GND | pin 39 |
| Ultrason VCC / GND | 5 V (rail +) / GND |
| Ultrason Trig | pin 16 (GPIO 23) |
| Ultrason Echo | rangée 10 -[1 kΩ]- rangée 15 -> pin 18 (GPIO 24) ; rangée 15 -[2 kΩ]- GND |
| Servo orange / rouge / marron | pin 12 (GPIO 18) / 5 V du L298N / GND |
| Feu / chaleur HW-484 : + / G / DO | pin 1 (3,3 V) / pin 9 (GND) / pin 15 (GPIO 22), sans résistance |
| IR arrière HW-201 : VCC / GND / OUT | pin 17 (3,3 V) / pin 20 (GND) / pin 11 (GPIO 17), sans résistance |
| Caméra | nappe sur CAM/DISP 0 ou 1 |

Capteurs : `config.py`, section `SENSORS`. Si un capteur affiche l'alerte alors que tout est normal,
cliquer « Inverser » dans la carte Capteurs (le choix est enregistré).

## Outils

```bash
python tools/diag_us100.py   # ultrason : mesures brutes + diagnostic
python tools/test_fire.py    # feu / chaleur : état de DO en direct
python tools/test_ir.py      # IR arrière : libre / obstacle en direct
python tools/test_camera.py  # caméra : détection + 3 photos
```
(Arrêter `app.py` avant de lancer un outil : ils utilisent les mêmes broches.)
