"""
NAJDA - Configuration générale du robot
Toutes les broches et tous les réglages sont ici.
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CAPTURE_DIR = os.path.join(BASE_DIR, "captures")
DATASET_DIR = os.path.join(BASE_DIR, "dataset")
MODEL_DIR = os.path.join(BASE_DIR, "models")
REPORT_DIR = os.path.join(BASE_DIR, "reports")
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "journal.csv")

# ------------------------------------------------------------
# MOTEURS (L298N) - surchargé par motor_config.json s'il existe
# ------------------------------------------------------------
DEFAULT_MOTORS = {
    "left":  {"forward": 5,  "backward": 6,  "enable": 12},
    "right": {"forward": 19, "backward": 26, "enable": 13},
}

# ------------------------------------------------------------
# ULTRASON (US-100 / HC-SR04) : Trig pin 16, Echo (pont diviseur) pin 18
# ------------------------------------------------------------
ULTRASONIC = {"trigger": 23, "echo": 24}

# ------------------------------------------------------------
# SERVO SG90 (oriente le capteur ultrason) : signal pin 12
# Si le capteur regarde à droite quand on demande "gauche",
# inverser : SERVO_LEFT = -70 et SERVO_RIGHT = 70
# ------------------------------------------------------------
SERVO_PIN = 18
SERVO_LEFT = 70
SERVO_RIGHT = -70
SERVO_SETTLE = 0.6

# ------------------------------------------------------------
# CAPTEURS NUMÉRIQUES (sortie DO / OUT des modules, alimentés en 3,3 V)
# active_low : True si le module met sa sortie à 0 quand il détecte.
#              (modifiable aussi depuis le tableau de bord : bouton « Inverser »)
# role :
#   "danger" -> en mode auto, le robot recule, fait demi-tour, s'arrête si ça persiste
#   "rear"   -> capteur arrière : le robot ne recule jamais s'il y a un obstacle derrière
# ------------------------------------------------------------
SENSORS = {
    "fire": {"enabled": True, "pin": 22, "active_low": True, "role": "danger",
             "label": "Feu / chaleur", "on": "FEU DÉTECTÉ", "off": "Normal"},
    "rear": {"enabled": True, "pin": 17, "active_low": True, "role": "rear",
             "label": "Obstacle arrière (IR)", "on": "Obstacle derrière", "off": "Libre"},
}
# Câblage :
#   feu (HW-484)   : + -> pin 1 (3,3 V), G -> pin 9 (GND), DO  -> pin 15 (GPIO22)
#   IR (HW-201)    : VCC -> pin 17 (3,3 V), GND -> pin 20, OUT -> pin 11 (GPIO17)

# ------------------------------------------------------------
# ACTIONNEURS D'ALERTE (optionnels)
# ------------------------------------------------------------
BUZZER = {"enabled": False, "pin": 7}     # pin 26 (via transistor pour le SFM-27)
ALERT_LED = {"enabled": False, "pin": 14}  # pin 8 (avec résistance 220 ohms)

# ------------------------------------------------------------
# COMPORTEMENT
# ------------------------------------------------------------
SAFE_CM = 30            # obstacle devant si distance < SAFE_CM
CLEAR_CM = 40           # un côté est "libre" si distance >= CLEAR_CM
MANUAL_STOP_CM = 15     # en manuel, avancer est bloqué sous cette distance
DEFAULT_SPEED = 0.5
TURN_SPEED = 0.65
BACKOFF_TIME = 0.3
TURN_TIME = 0.45
ESCAPE_BACK_TIME = 0.8
TURN_AROUND_TIME = 1.0
MAX_ATTEMPTS = 3

# Conduite intelligente (mode auto)
SLOW_CM = 70            # ralentit progressivement entre SLOW_CM et SAFE_CM
MIN_AUTO_SPEED = 0.38   # vitesse minimale (en dessous, les moteurs calent)
STUCK_TIME = 3.0        # s : distance qui ne change pas en avançant -> robot coincé
STUCK_DELTA_CM = 3.0
STUCK_MAX_CM = 150      # au-delà, la mesure est trop lointaine pour juger
DEAD_END_COUNT = 4      # obstacles en peu de temps -> zone sans issue -> demi-tour
DEAD_END_WINDOW = 20.0  # s
MAX_ESCAPES = 4         # demi-tours de suite sans passage -> arrêt (robot piégé)
MANUAL_TIMEOUT = 0.4
LOOP_PERIOD = 0.05

# ------------------------------------------------------------
# CAMÉRA
# rotation : 0, 90, 180, 270 (modifiable depuis le tableau de bord)
# ------------------------------------------------------------
CAMERA = {
    "enabled": True,
    "size": (640, 480),
    "fps": 15,
    "quality": 70,
    "rotation": 0,
    "mirror": False,
}

# ------------------------------------------------------------
# IA - détection de victimes (YOLOv8n, classe "person")
# ------------------------------------------------------------
AI = {
    "enabled": True,
    "threshold": 0.50,      # confiance minimale pour compter une personne
    "imgsz": 320,           # taille d'entrée du modèle (320 = rapide sur Pi 5)
    "max_fps": 4,           # analyses par seconde maximum
    "confirm_frames": 2,    # images consécutives avant de déclarer une victime
    "cooldown": 8.0,        # secondes sans nouvelle alerte après confirmation
}

# ------------------------------------------------------------
# EMAIL (Resend - https://resend.com)
# La clé peut aussi être donnée par la variable d'environnement RESEND_API_KEY.
# Avec l'expéditeur de test "onboarding@resend.dev", Resend n'envoie qu'à
# l'adresse du compte Resend.
# ------------------------------------------------------------
EMAIL = {
    "enabled": True,
    "api_key": os.environ.get("RESEND_API_KEY", "re_MRy8qXtQ_Ks5QJ6ZhNyrAa4o1HG1BseqT"),
    "from": "NAJDA Robot <onboarding@resend.dev>",
    "to": "mohamedbelaliap@gmail.com",
    "on_victim": True,      # email quand une personne est détectée
    "on_danger": True,      # email quand le feu est détecté
    "min_interval": 60,     # secondes minimum entre deux emails du même type
}

# Adresse du tableau de bord utilisée dans les emails et le CSV
# (None = automatique : http://<nom-du-pi>.local:5000)
PUBLIC_URL = None
