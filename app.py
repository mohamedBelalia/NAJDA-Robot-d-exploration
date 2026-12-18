"""
NAJDA - Robot d'exploration et d'assistance en situation de catastrophe
Raspberry Pi 5 - Flask + gpiozero + Picamera2 + YOLOv8n + Resend

Lancer :  python app.py
Ouvrir :  http://najda-robot.local:5000

Mode automatique (conduite intelligente) :
  - avance en ralentissant à l'approche d'un obstacle
  - obstacle (ultrason) ou robot coincé -> recule, regarde gauche / droite, choisit le meilleur côté
  - ne recule jamais s'il y a un obstacle derrière (capteur IR arrière)
  - zone sans issue (obstacles répétés) -> demi-tour
  - feu / chaleur -> recule, fait demi-tour, s'arrête si le danger persiste, email
  - personne détectée par l'IA -> arrêt, photo, email, attend la confirmation
Tout est enregistré dans logs/journal.csv (téléchargeable depuis le tableau de bord).
"""
import json
import os
import socket
import statistics
import threading
import time
import warnings
from collections import deque
from datetime import datetime

from flask import (Flask, Response, abort, jsonify, render_template, request,
                   send_from_directory)
from gpiozero import (AngularServo, Buzzer, DigitalInputDevice, DistanceSensor, LED,
                      Motor, Robot)

import config as C
from camera import Camera
from logbook import Logbook
from notifier import Notifier

warnings.filterwarnings("ignore")

BASE_URL = (C.PUBLIC_URL or f"http://{socket.gethostname()}.local:5000").rstrip("/")


# ============================================================
# RÉGLAGES PERSISTANTS (settings.json)
# ============================================================
def load_settings():
    s = {"speed": C.DEFAULT_SPEED,
         "camera": {"rotation": C.CAMERA["rotation"], "mirror": C.CAMERA["mirror"]},
         "ai": {"enabled": C.AI["enabled"], "threshold": C.AI["threshold"]},
         "invert": {k: False for k in C.SENSORS},
         "email": {k: C.EMAIL[k] for k in ("enabled", "on_victim", "on_danger")}}
    if os.path.exists(C.SETTINGS_FILE):
        try:
            with open(C.SETTINGS_FILE) as f:
                saved = json.load(f)
            s["speed"] = saved.get("speed", s["speed"])
            for key in ("camera", "ai", "invert", "email"):
                s[key].update({k: v for k, v in saved.get(key, {}).items()
                               if key != "invert" or k in C.SENSORS})
        except Exception:
            pass
    return s


def save_settings():
    data = {"speed": status["speed"],
            "camera": {"rotation": camera.rotation, "mirror": camera.mirror},
            "ai": {"enabled": detector.enabled if detector else C.AI["enabled"],
                   "threshold": detector.threshold if detector else C.AI["threshold"]},
            "invert": settings["invert"],
            "email": {k: notifier.cfg[k] for k in ("enabled", "on_victim", "on_danger")}}
    try:
        with open(C.SETTINGS_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


settings = load_settings()


def load_motor_config():
    for path in (os.path.join(C.BASE_DIR, "motor_config.json"),
                 os.path.join(os.path.dirname(C.BASE_DIR), "motor_config.json")):
        if os.path.exists(path):
            with open(path) as f:
                return json.load(f)
    return C.DEFAULT_MOTORS


# ============================================================
# MATÉRIEL
# ============================================================
motor_cfg = load_motor_config()
robot = Robot(left=Motor(**motor_cfg["left"]), right=Motor(**motor_cfg["right"]))
distance_sensor = DistanceSensor(echo=C.ULTRASONIC["echo"], trigger=C.ULTRASONIC["trigger"],
                                 max_distance=2.0, queue_len=1)
servo = AngularServo(C.SERVO_PIN, min_angle=-90, max_angle=90,
                     min_pulse_width=0.0005, max_pulse_width=0.0025, initial_angle=None)
inputs = {k: DigitalInputDevice(v["pin"], pull_up=None, active_state=not v["active_low"])
          for k, v in C.SENSORS.items() if v["enabled"]}
buzzer = Buzzer(C.BUZZER["pin"]) if C.BUZZER["enabled"] else None
alert_led = LED(C.ALERT_LED["pin"]) if C.ALERT_LED["enabled"] else None

cam_cfg = dict(C.CAMERA)
cam_cfg.update(settings["camera"])
camera = Camera(cam_cfg, C.CAPTURE_DIR)
detector = None   # créé au démarrage (voir start())
logbook = Logbook(C.LOG_FILE)

# ============================================================
# ÉTAT PARTAGÉ
# ============================================================
lock = threading.Lock()
STATS0 = {"obstacles": 0, "scans": 0, "u_turns": 0, "stuck": 0, "rear_stops": 0,
          "victims": 0, "dangers": 0}
status = {
    "mode": "manual",
    "state": "PRÊT",
    "estop": False,
    "speed": settings["speed"],
    "drive_speed": 0.0,
    "motion": "stop",
    "distance_cm": None,
    "servo_angle": 0,
    "scan": {"left": None, "center": None, "right": None, "time": None},
    "decision": "—",
    "stats": dict(STATS0),
    "sensors": {k: None for k in C.SENSORS},
    "victim": {"pending": False, "conf": None, "time": None, "photo": None},
}
events = deque(maxlen=120)
victims = deque(maxlen=30)
started_at = time.time()
mission = {"start": time.time()}

manual_cmd = {"cmd": "stop", "time": 0.0}
auto_ctx = {"phase": "forward", "until": 0.0, "turn": None, "attempts": 0, "last_turn": "right",
            "escapes": 0}
scan_ctx = {"active": False, "idx": 0, "until": 0.0, "results": {}}
servo_ctx = {"detach_at": None}
victim_ctx = {"cooldown_until": 0.0}
stuck_ctx = {"ref": None, "since": 0.0}
obstacle_times = deque(maxlen=10)
rear_ctx = {"warned": False}
edge_skip = set()          # capteurs dont on ignore le prochain changement (après « Inverser »)
SCAN_STEPS = [("left", C.SERVO_LEFT), ("right", C.SERVO_RIGHT), ("center", 0)]
DANGER_PHASES = ("danger_back", "danger_turn", "danger_hold")
SIDE_FR = {"left": "gauche", "right": "droite"}


def add_event(message, level="info", kind="système", photo=None):
    events.appendleft({"time": datetime.now().strftime("%H:%M:%S"), "message": message,
                       "level": level, "kind": kind, "photo": photo})
    logbook.write(level, kind, message, status["mode"], status["state"],
                  status["distance_cm"], photo)


def fmt(d):
    return "?" if d is None else f"{d:.0f} cm"


def on_email_result(ok, message):
    add_event(message, "info" if ok else "warning", "email")


notifier = Notifier(C.EMAIL, C.CAPTURE_DIR, BASE_URL, on_email_result)
notifier.set_options(**settings["email"])


# ============================================================
# DISTANCE (thread séparé + médiane des 3 dernières mesures)
# ============================================================
dist_lock = threading.Lock()
dist_hist = deque(maxlen=3)
dist_last = {"time": 0.0}


def distance_loop():
    while True:
        try:
            cm = round(distance_sensor.distance * 100, 1)
            with dist_lock:
                dist_hist.append(cm)
                dist_last["time"] = time.monotonic()
        except Exception:
            pass
        time.sleep(0.05)


def current_distance():
    with dist_lock:
        if time.monotonic() - dist_last["time"] > 1.0 or not dist_hist:
            return None
        return statistics.median(dist_hist)


def sensor_alive():
    return time.monotonic() - dist_last["time"] < 1.0


def clear_distance():
    with dist_lock:
        dist_hist.clear()


# ============================================================
# SERVO + BALAYAGE
# ============================================================
def servo_to(angle, hold=C.SERVO_SETTLE + 0.2):
    servo.angle = angle
    status["servo_angle"] = angle
    clear_distance()
    servo_ctx["detach_at"] = time.monotonic() + hold


def servo_update(now):
    if servo_ctx["detach_at"] and now >= servo_ctx["detach_at"]:
        servo.detach()
        servo_ctx["detach_at"] = None


def start_scan(now):
    scan_ctx.update(active=True, idx=0, results={}, until=now + C.SERVO_SETTLE)
    servo_to(SCAN_STEPS[0][1])
    status["stats"]["scans"] += 1


def cancel_scan():
    if scan_ctx["active"]:
        scan_ctx["active"] = False
        servo_to(0)


def scan_update(now):
    if not scan_ctx["active"]:
        return True
    if now < scan_ctx["until"]:
        return False
    name, _ = SCAN_STEPS[scan_ctx["idx"]]
    d = current_distance()
    scan_ctx["results"][name] = d if d is not None else 0.0
    scan_ctx["idx"] += 1
    if scan_ctx["idx"] >= len(SCAN_STEPS):
        scan_ctx["active"] = False
        r = scan_ctx["results"]
        status["scan"] = {"left": r.get("left"), "center": r.get("center"),
                          "right": r.get("right"), "time": datetime.now().strftime("%H:%M:%S")}
        return True
    scan_ctx["until"] = now + C.SERVO_SETTLE
    servo_to(SCAN_STEPS[scan_ctx["idx"]][1])
    return False


# ============================================================
# CAPTEURS NUMÉRIQUES (feu + IR arrière)
# ============================================================
def read_sensors():
    status["distance_cm"] = current_distance()
    values = {}
    for k in C.SENSORS:
        if k in inputs:
            values[k] = bool(inputs[k].is_active) != bool(settings["invert"].get(k))
        else:
            values[k] = None
    for key, value in values.items():
        cfg = C.SENSORS[key]
        was = status["sensors"].get(key)
        if key in edge_skip:
            edge_skip.discard(key)
            continue
        if cfg["role"] != "danger":
            continue
        if value and not was:
            status["stats"]["dangers"] += 1
            photo = camera.save_jpeg(C.CAPTURE_DIR, f"danger_{key}")
            add_event(f"{cfg['label']} : {cfg['on']}", "danger", "danger", photo)
            notifier.danger(cfg["on"], photo, status["mode"])
        elif value is False and was:
            add_event(f"{cfg['label']} : retour à la normale", "info", "danger")
    status["sensors"] = values


def active_dangers():
    return [k for k, v in status["sensors"].items() if v and C.SENSORS[k]["role"] == "danger"]


def rear_blocked():
    return any(v for k, v in status["sensors"].items() if v and C.SENSORS[k]["role"] == "rear")


# ============================================================
# ALERTES (buzzer / LED)
# ============================================================
def alert_on():
    if buzzer:
        buzzer.beep(on_time=0.2, off_time=0.2, background=True)
    if alert_led:
        alert_led.blink(on_time=0.2, off_time=0.2, background=True)


def alert_off():
    if buzzer:
        buzzer.off()
    if alert_led:
        alert_led.off()


# ============================================================
# MOUVEMENTS
# ============================================================
def move(motion, speed=None):
    """Applique un mouvement. Refuse de reculer s'il y a un obstacle derrière.
    Renvoie False si le mouvement a été refusé."""
    speed = status["speed"] if speed is None else speed
    if motion == "backward" and rear_blocked():
        if not rear_ctx["warned"]:
            status["stats"]["rear_stops"] += 1
            add_event("Recul refusé : obstacle derrière (IR)", "warning", "obstacle")
            rear_ctx["warned"] = True
        robot.stop()
        status["motion"], status["drive_speed"] = "stop", 0.0
        return False
    if motion != "backward":
        rear_ctx["warned"] = False
    if motion == "forward":
        robot.forward(speed)
    elif motion == "backward":
        robot.backward(speed)
    elif motion == "left":
        robot.left(speed)
    elif motion == "right":
        robot.right(speed)
    else:
        robot.stop()
        motion, speed = "stop", 0.0
    status["motion"], status["drive_speed"] = motion, round(speed, 2)
    return True


# ============================================================
# VICTIME DÉTECTÉE (appelé par le thread de l'IA)
# ============================================================
def on_victim(conf, img, boxes):
    with lock:
        now = time.monotonic()
        if status["victim"]["pending"] or now < victim_ctx["cooldown_until"]:
            return
        photo = camera.save_annotated(img, boxes)
        t = datetime.now().strftime("%H:%M:%S")
        status["victim"] = {"pending": True, "conf": round(conf, 3), "time": t, "photo": photo}
        status["stats"]["victims"] += 1
        victims.appendleft({"time": t, "conf": round(conf, 3), "photo": photo,
                            "mode": status["mode"], "distance": status["distance_cm"],
                            "count": len(boxes)})
        if status["mode"] == "auto" and not status["estop"]:
            cancel_scan()
            move("stop")
            auto_ctx.update(phase="victim")
            status["state"] = "VICTIME DÉTECTÉE"
        add_event(f"PERSONNE DÉTECTÉE (confiance {conf * 100:.0f} %)", "danger", "victime", photo)
        alert_on()
        if notifier.victim(conf, photo, status["mode"], status["distance_cm"]):
            add_event("Email d'alerte en cours d'envoi…", "info", "email")


def acknowledge_victim():
    status["victim"]["pending"] = False
    victim_ctx["cooldown_until"] = time.monotonic() + C.AI["cooldown"]
    alert_off()
    if auto_ctx["phase"] == "victim":
        auto_ctx.update(phase="forward", attempts=0)
        reset_stuck()
    add_event("Victime prise en charge : reprise de l'exploration", "info", "victime")


# ============================================================
# MODE MANUEL
# ============================================================
def manual_step(now):
    if scan_ctx["active"]:
        move("stop")
        status["state"] = "MANUEL - BALAYAGE"
        if scan_update(now):
            s = status["scan"]
            add_event(f"Balayage : gauche {fmt(s['left'])}, centre {fmt(s['center'])}, "
                      f"droite {fmt(s['right'])}", "info", "balayage")
        return
    cmd = manual_cmd["cmd"]
    if now - manual_cmd["time"] > C.MANUAL_TIMEOUT:
        cmd = "stop"
    front = current_distance()
    if (cmd == "forward" and status["servo_angle"] == 0
            and front is not None and front < C.MANUAL_STOP_CM):
        if status["motion"] == "forward":
            add_event(f"Avance bloquée : obstacle à {front:.0f} cm", "warning", "obstacle")
        move("stop")
        status["state"] = "MANUEL - OBSTACLE DEVANT"
        return
    if not move(cmd):
        status["state"] = "MANUEL - OBSTACLE DERRIÈRE"
        return
    names = {"forward": "AVANCE", "backward": "RECULE", "left": "GAUCHE", "right": "DROITE"}
    status["state"] = "MANUEL" if cmd == "stop" else f"MANUEL - {names[cmd]}"


# ============================================================
# MODE AUTOMATIQUE - conduite intelligente
# ============================================================
def reset_stuck():
    stuck_ctx.update(ref=None, since=time.monotonic())


def adaptive_speed(front):
    """Pleine vitesse quand c'est dégagé, ralentit progressivement près d'un obstacle."""
    base = status["speed"]
    if front is None or front >= C.SLOW_CM:
        return base
    frac = max(0.0, min(1.0, (front - C.SAFE_CM) / (C.SLOW_CM - C.SAFE_CM)))
    return max(min(base, C.MIN_AUTO_SPEED), base * (0.55 + 0.45 * frac))


def is_stuck(now, front):
    """Le robot avance mais la distance ne change pas : il est coincé
    (obstacle bas invisible pour l'ultrason, roue bloquée...)."""
    if front is None or front >= C.STUCK_MAX_CM or stuck_ctx["ref"] is None:
        stuck_ctx.update(ref=front, since=now)
        return False
    if abs(front - stuck_ctx["ref"]) > C.STUCK_DELTA_CM:
        stuck_ctx.update(ref=front, since=now)
        return False
    return now - stuck_ctx["since"] > C.STUCK_TIME


def start_escape(now, reason):
    """Zone sans issue : recule puis fait demi-tour vers le côté le plus dégagé.
    Après 4 demi-tours de suite sans trouver de passage, le robot s'arrête (piégé)."""
    auto_ctx["escapes"] += 1
    if auto_ctx["escapes"] > C.MAX_ESCAPES:
        auto_ctx.update(phase="trapped", escapes=0)
        move("stop")
        status["decision"] = "Aucun passage trouvé → arrêt, reprendre en manuel"
        status["state"] = "AUTO - PIÉGÉ (PASSER EN MANUEL)"
        add_event("Robot piégé : aucun passage après plusieurs demi-tours", "danger", "décision")
        return
    status["stats"]["u_turns"] += 1
    s = status["scan"]
    side = "left" if (s["left"] or 0) >= (s["right"] or 0) else "right"
    status["decision"] = f"{reason} → recule et fait demi-tour"
    add_event(status["decision"], "warning", "décision")
    auto_ctx.update(phase="escape", turn=side, attempts=0, until=now + C.ESCAPE_BACK_TIME)
    if move("backward"):
        status["state"] = "AUTO - RECUL (BLOQUÉ)"
    else:
        auto_ctx["until"] = now   # obstacle derrière : on tourne directement


def on_obstacle(now, reason):
    status["stats"]["obstacles"] += 1
    obstacle_times.append(now)
    recent = [t for t in obstacle_times if now - t < C.DEAD_END_WINDOW]
    if len(recent) >= C.DEAD_END_COUNT:
        obstacle_times.clear()
        add_event(f"{len(recent)} obstacles en {C.DEAD_END_WINDOW:.0f} s : zone sans issue",
                  "warning", "obstacle")
        start_escape(now, "Zone sans issue")
        return
    add_event(f"{reason} : analyse des côtés", "info", "obstacle")
    auto_ctx.update(phase="backoff", until=now + C.BACKOFF_TIME)
    move("backward")
    status["state"] = "AUTO - OBSTACLE"


def decide(now):
    s = status["scan"]
    left, center, right = s["left"] or 0.0, s["center"] or 0.0, s["right"] or 0.0
    txt = f"G {fmt(left)} · C {fmt(center)} · D {fmt(right)}"

    # 1) Après le recul, la voie devant est finalement la meilleure
    if center >= C.SLOW_CM and center >= max(left, right):
        status["decision"] = f"{txt} → tout droit"
        add_event(status["decision"], "info", "décision")
        auto_ctx.update(phase="forward", attempts=0, escapes=0)
        reset_stuck()
        return

    # 2) Les deux côtés sont bloqués
    if max(left, right) < C.CLEAR_CM:
        start_escape(now, f"{txt} : aucun côté libre")
        return

    # 3) Choix du côté : le plus dégagé ; si presque égal, pas le même que la dernière fois
    if abs(left - right) < 15 and min(left, right) >= C.CLEAR_CM:
        best = "left" if auto_ctx["last_turn"] == "right" else "right"
        why = "côtés équivalents, alterne"
    else:
        best = "left" if left > right else "right"
        why = "côté le plus dégagé"
    # tourne plus longtemps si le côté choisi est seulement un peu dégagé
    turn_time = C.TURN_TIME * (1.25 if max(left, right) < C.SLOW_CM else 1.0)
    status["decision"] = f"{txt} → tourne à {SIDE_FR[best]} ({why})"
    add_event(status["decision"], "info", "décision")
    auto_ctx.update(phase="turning", turn=best, last_turn=best, until=now + turn_time)
    move(best, C.TURN_SPEED)
    status["state"] = f"AUTO - TOURNE À {SIDE_FR[best].upper()}"


def danger_step(now, dangers):
    """Fuite d'une zone dangereuse (feu). Renvoie True si elle a la main."""
    phase = auto_ctx["phase"]
    names = ", ".join(C.SENSORS[d]["on"] for d in dangers) or "zone dangereuse"
    if dangers and phase not in DANGER_PHASES:
        cancel_scan()
        add_event(f"Danger ({names}) : le robot quitte la zone", "danger", "décision")
        status["decision"] = f"{names} → fuite de la zone"
        auto_ctx.update(phase="danger_back", until=now + C.ESCAPE_BACK_TIME)
        if not move("backward"):
            auto_ctx["until"] = now
        status["state"] = "DANGER - RECUL"
        return True
    if phase == "danger_back":
        if now >= auto_ctx["until"] or not move("backward"):
            auto_ctx.update(phase="danger_turn", until=now + C.TURN_AROUND_TIME)
            move("left", C.TURN_SPEED)
            status["state"] = "DANGER - DEMI-TOUR"
        return True
    if phase == "danger_turn":
        if now >= auto_ctx["until"]:
            move("stop")
            if dangers:
                auto_ctx["phase"] = "danger_hold"
                status["state"] = f"DANGER - {names} - ARRÊT"
                add_event("Danger toujours présent : robot arrêté", "danger", "décision")
            else:
                auto_ctx.update(phase="forward", attempts=0)
                reset_stuck()
        return True
    if phase == "danger_hold":
        move("stop")
        if dangers:
            status["state"] = f"DANGER - {names} - ARRÊT"
        else:
            add_event("Zone redevenue sûre : reprise de l'exploration", "info", "décision")
            auto_ctx.update(phase="forward", attempts=0)
            reset_stuck()
        return True
    return False


def auto_step(now):
    if danger_step(now, active_dangers()):
        return

    if auto_ctx["phase"] == "victim":
        move("stop")
        status["state"] = "VICTIME DÉTECTÉE"
        return

    if not sensor_alive():
        if status["state"] != "AUTO - CAPTEUR MUET":
            add_event("Ultrason sans réponse : arrêt par sécurité", "danger", "système")
        cancel_scan()
        move("stop")
        status["state"] = "AUTO - CAPTEUR MUET"
        auto_ctx.update(phase="forward", attempts=0)
        reset_stuck()
        return

    phase = auto_ctx["phase"]
    if phase == "trapped":
        move("stop")
        status["state"] = "AUTO - PIÉGÉ (PASSER EN MANUEL)"
        return
    if phase == "forward":
        front = current_distance()
        if front is None:
            move("stop")
            return
        if front < C.SAFE_CM:
            on_obstacle(now, f"Obstacle devant à {fmt(front)}")
        elif status["motion"] == "forward" and is_stuck(now, front):
            status["stats"]["stuck"] += 1
            reset_stuck()
            on_obstacle(now, "Robot coincé (la distance ne change plus)")
        else:
            if status["motion"] != "forward":
                reset_stuck()
            spd = adaptive_speed(front)
            move("forward", spd)
            status["state"] = ("AUTO - EXPLORATION" if spd >= status["speed"]
                               else "AUTO - RALENTIT")
    elif phase == "backoff":
        if now >= auto_ctx["until"] or not move("backward"):
            move("stop")
            start_scan(now)
            auto_ctx["phase"] = "scanning"
            status["state"] = "AUTO - REGARDE GAUCHE / DROITE"
    elif phase == "scanning":
        move("stop")
        if scan_update(now):
            decide(now)
    elif phase == "escape":
        if now >= auto_ctx["until"] or not move("backward"):
            auto_ctx.update(phase="turning", until=now + C.TURN_AROUND_TIME)
            move(auto_ctx["turn"], C.TURN_SPEED)
            status["state"] = "AUTO - DEMI-TOUR"
    elif phase == "turning":
        if now >= auto_ctx["until"]:
            move("stop")
            clear_distance()
            auto_ctx.update(phase="verify", until=now + 0.35)
            status["state"] = "AUTO - VÉRIFICATION"
    elif phase == "verify":
        if now >= auto_ctx["until"]:
            front = current_distance()
            if front is not None and front >= C.SAFE_CM + 5:
                auto_ctx.update(phase="forward", attempts=0, escapes=0)
                reset_stuck()
                status["state"] = "AUTO - EXPLORATION"
            else:
                auto_ctx["attempts"] += 1
                if auto_ctx["attempts"] >= C.MAX_ATTEMPTS:
                    start_escape(now, "Toujours bloqué après plusieurs essais")
                else:
                    start_scan(now)
                    auto_ctx["phase"] = "scanning"
                    status["state"] = "AUTO - REGARDE GAUCHE / DROITE"


# ============================================================
# BOUCLE DE CONTRÔLE (20 Hz)
# ============================================================
def control_loop():
    while True:
        try:
            now = time.monotonic()
            with lock:
                read_sensors()
                servo_update(now)
                if status["estop"]:
                    move("stop")
                    status["state"] = "ARRÊT D'URGENCE"
                elif status["mode"] == "auto":
                    auto_step(now)
                else:
                    manual_step(now)
        except Exception as exc:
            robot.stop()
            add_event(f"Erreur : {exc}", "danger", "système")
            time.sleep(0.5)
        time.sleep(C.LOOP_PERIOD)


# ============================================================
# SERVEUR WEB
# ============================================================
app = Flask(__name__)


def body():
    return request.get_json(silent=True) or {}


def count_dataset():
    out = {}
    for label in ("person", "no_person"):
        folder = os.path.join(C.DATASET_DIR, label)
        out[label] = len([f for f in os.listdir(folder) if f.lower().endswith(".jpg")]) \
            if os.path.isdir(folder) else 0
    return out


def list_photos(limit=18):
    if not os.path.isdir(C.CAPTURE_DIR):
        return []
    files = [f for f in os.listdir(C.CAPTURE_DIR) if f.endswith(".jpg")]
    files.sort(key=lambda f: os.path.getmtime(os.path.join(C.CAPTURE_DIR, f)), reverse=True)
    return files[:limit]


@app.route("/")
def index():
    sensors = {k: {"label": v["label"], "on": v["on"], "off": v["off"], "role": v["role"],
                   "pin": v["pin"]} for k, v in C.SENSORS.items()}
    return render_template("index.html", config_json=json.dumps({
        "safe_cm": C.SAFE_CM, "clear_cm": C.CLEAR_CM, "slow_cm": C.SLOW_CM,
        "servo_left": C.SERVO_LEFT, "servo_right": C.SERVO_RIGHT,
        "sensors": sensors}))


@app.route("/api/status")
def api_status():
    with lock:
        data = json.loads(json.dumps(status))
        data["events"] = list(events)
        data["victims"] = list(victims)
        data["enabled"] = {k: v["enabled"] for k, v in C.SENSORS.items()}
        data["invert"] = dict(settings["invert"])
        data["scanning"] = scan_ctx["active"]
        data["rear_blocked"] = rear_blocked()
    data["sensor_alive"] = sensor_alive()
    data["uptime"] = int(time.time() - started_at)
    data["mission_time"] = int(time.time() - mission["start"])
    w, h = camera.frame_size()
    data["camera"] = {"available": camera.available, "error": camera.error,
                      "rotation": camera.rotation, "mirror": camera.mirror,
                      "width": w, "height": h}
    data["ai"] = detector.status() if detector else {"available": False,
                                                       "error": "non démarrée"}
    data["email"] = notifier.status()
    data["log"] = {"count": logbook.count(), "archives": logbook.archives()[:10]}
    data["photos"] = list_photos()
    data["dataset"] = count_dataset()
    return jsonify(data)


@app.route("/api/mode", methods=["POST"])
def api_mode():
    mode = body().get("mode")
    if mode not in ("manual", "auto"):
        return jsonify({"error": "mode invalide"}), 400
    with lock:
        if status["mode"] != mode:
            status["mode"] = mode
            cancel_scan()
            auto_ctx.update(phase="victim" if status["victim"]["pending"] and mode == "auto"
                            else "forward", attempts=0, escapes=0)
            obstacle_times.clear()
            reset_stuck()
            manual_cmd["cmd"] = "stop"
            move("stop")
            servo_to(0)
            add_event("Mode automatique activé" if mode == "auto" else "Mode manuel activé",
                      "info", "mode")
    return jsonify({"ok": True})


@app.route("/api/move", methods=["POST"])
def api_move():
    cmd = body().get("cmd", "stop")
    if cmd not in ("forward", "backward", "left", "right", "stop"):
        return jsonify({"error": "commande invalide"}), 400
    with lock:
        if status["mode"] != "manual":
            return jsonify({"error": "passer en mode manuel"}), 409
        manual_cmd.update(cmd=cmd, time=time.monotonic())
    return jsonify({"ok": True})


@app.route("/api/look", methods=["POST"])
def api_look():
    where = body().get("dir")
    angles = {"left": C.SERVO_LEFT, "center": 0, "right": C.SERVO_RIGHT}
    with lock:
        if status["mode"] != "manual" or status["estop"]:
            return jsonify({"error": "disponible en mode manuel"}), 409
        if where == "scan":
            if not scan_ctx["active"]:
                start_scan(time.monotonic())
        elif where in angles:
            cancel_scan()
            servo_to(angles[where])
        else:
            return jsonify({"error": "direction invalide"}), 400
    return jsonify({"ok": True})


@app.route("/api/speed", methods=["POST"])
def api_speed():
    try:
        speed = max(0.3, min(1.0, float(body().get("speed"))))
    except (TypeError, ValueError):
        return jsonify({"error": "vitesse invalide"}), 400
    with lock:
        status["speed"] = speed
    save_settings()
    return jsonify({"ok": True})


@app.route("/api/estop", methods=["POST"])
def api_estop():
    on = bool(body().get("on"))
    with lock:
        status["estop"] = on
        cancel_scan()
        move("stop")
        auto_ctx.update(phase="forward", attempts=0)
        manual_cmd["cmd"] = "stop"
        if on:
            alert_off()
        add_event("ARRÊT D'URGENCE activé" if on else "Arrêt d'urgence désactivé",
                  "danger" if on else "info", "sécurité")
    return jsonify({"ok": True})


@app.route("/api/mission/new", methods=["POST"])
def api_mission_new():
    with lock:
        archived = logbook.archive()
        status["stats"] = dict(STATS0)
        events.clear()
        victims.clear()
        obstacle_times.clear()
        mission["start"] = time.time()
        add_event("Nouvelle mission" + (f" (ancien journal : {archived})" if archived else ""),
                  "info", "mission")
    return jsonify({"ok": True, "archived": archived})


@app.route("/api/victim/ack", methods=["POST"])
def api_victim_ack():
    with lock:
        acknowledge_victim()
    return jsonify({"ok": True})


@app.route("/api/sensor/invert", methods=["POST"])
def api_sensor_invert():
    key = body().get("key")
    if key not in C.SENSORS:
        return jsonify({"error": "capteur inconnu"}), 400
    with lock:
        settings["invert"][key] = not settings["invert"].get(key, False)
        edge_skip.add(key)              # évite une fausse alerte au basculement
        add_event(f"{C.SENSORS[key]['label']} : logique inversée", "info", "réglage")
    save_settings()
    return jsonify({"ok": True})


@app.route("/api/ai", methods=["POST"])
def api_ai():
    if detector is None:
        return jsonify({"error": "IA non démarrée"}), 503
    b = body()
    if "enabled" in b:
        detector.enabled = bool(b["enabled"])
        add_event("IA activée" if detector.enabled else "IA désactivée", "info", "ia")
    if "threshold" in b:
        try:
            detector.threshold = max(0.2, min(0.95, float(b["threshold"])))
        except (TypeError, ValueError):
            return jsonify({"error": "seuil invalide"}), 400
    save_settings()
    return jsonify({"ok": True})


@app.route("/api/email", methods=["POST"])
def api_email():
    b = body()
    notifier.set_options(**{k: bool(b[k]) for k in ("enabled", "on_victim", "on_danger")
                            if k in b})
    save_settings()
    return jsonify({"ok": True})


@app.route("/api/email/test", methods=["POST"])
def api_email_test():
    if not notifier.test():
        return jsonify({"error": "email non configuré (clé ou adresse manquante)"}), 400
    add_event(f"Email de test en cours d'envoi à {notifier.cfg['to']}", "info", "email")
    return jsonify({"ok": True})


@app.route("/api/camera/orientation", methods=["POST"])
def api_orientation():
    b = body()
    try:
        camera.set_orientation(int(b.get("rotation", camera.rotation)),
                               bool(b.get("mirror", camera.mirror)))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    save_settings()
    add_event(f"Caméra : rotation {camera.rotation}°" + (" + miroir" if camera.mirror else ""),
              "info", "caméra")
    return jsonify({"ok": True})


@app.route("/api/photo", methods=["POST"])
def api_photo():
    name = camera.save_jpeg(C.CAPTURE_DIR, "photo")
    if name is None:
        return jsonify({"error": "caméra non disponible"}), 503
    with lock:
        add_event("Photo enregistrée", "info", "photo", name)
    return jsonify({"ok": True, "file": name})


@app.route("/api/dataset", methods=["POST"])
def api_dataset():
    label = body().get("label")
    if label not in ("person", "no_person"):
        return jsonify({"error": "étiquette invalide"}), 400
    name = camera.save_jpeg(os.path.join(C.DATASET_DIR, label), label)
    if name is None:
        return jsonify({"error": "caméra non disponible"}), 503
    return jsonify({"ok": True, "file": name, "counts": count_dataset()})


def csv_response(text, filename):
    return Response(text, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.route("/api/logs.csv")
def api_logs_csv():
    base = request.host_url.rstrip("/")
    name = datetime.now().strftime("najda_journal_%Y%m%d_%H%M.csv")
    return csv_response(logbook.export(base), name)


@app.route("/api/logs/archive/<name>")
def api_logs_archive(name):
    if name not in logbook.archives():
        abort(404)
    return send_from_directory(C.LOG_DIR, name, as_attachment=True)


@app.route("/video_feed")
def video_feed():
    if not camera.available:
        abort(503)

    def stream():
        while True:
            frame = camera.latest_jpeg()
            if frame is None:
                continue
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")

    return Response(stream(), mimetype="multipart/x-mixed-replace; boundary=frame",
                    headers={"Cache-Control": "no-cache"})


@app.route("/captures/<path:name>")
def captures(name):
    return send_from_directory(C.CAPTURE_DIR, name)


# ============================================================
# DÉMARRAGE
# ============================================================
def start():
    global detector
    import logging
    logging.getLogger("werkzeug").setLevel(logging.WARNING)   # pas de ligne par requête
    add_event("Robot NAJDA démarré", "info", "système")
    camera.start()
    add_event("Caméra active" if camera.available
              else f"Caméra non disponible : {camera.error}",
              "info" if camera.available else "warning", "caméra")
    from ai import VictimDetector
    ai_cfg = dict(C.AI)
    ai_cfg.update(settings["ai"])
    detector = VictimDetector(camera, ai_cfg, C.MODEL_DIR, on_victim)
    detector.start()
    notifier.start()
    servo_to(0)
    threading.Thread(target=distance_loop, daemon=True).start()
    threading.Thread(target=control_loop, daemon=True).start()
    print(f"\n  NAJDA prêt : {BASE_URL}\n")


if __name__ == "__main__":
    start()
    try:
        app.run(host="0.0.0.0", port=5000, threaded=True, use_reloader=False)
    finally:
        robot.stop()
        servo.detach()
        alert_off()
        camera.stop()
