"""
NAJDA - Envoi d'alertes par email avec Resend (https://resend.com)

Les emails partent dans un thread séparé : le robot n'est jamais bloqué,
même si le Wi-Fi est lent ou coupé. Aucune bibliothèque à installer (urllib).
"""
import base64
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

API_URL = "https://api.resend.com/emails"


class Notifier(threading.Thread):
    def __init__(self, cfg, capture_dir, base_url, on_result=None):
        super().__init__(daemon=True)
        self.cfg = dict(cfg)
        self.capture_dir = capture_dir
        self.base_url = base_url
        self.on_result = on_result          # callback(ok, message) -> journal
        self.q = queue.Queue(maxsize=20)
        self.last_sent = {}                 # type -> time.monotonic()
        self.sent = 0
        self.failed = 0
        self.last = None                    # {"time", "ok", "subject", "error"}

    # ---------------- réglages ----------------
    @property
    def configured(self):
        return bool(self.cfg.get("api_key")) and bool(self.cfg.get("to"))

    def set_options(self, **opts):
        for k in ("enabled", "on_victim", "on_danger", "to"):
            if k in opts and opts[k] is not None:
                self.cfg[k] = opts[k]

    def status(self):
        return {"configured": self.configured, "enabled": self.cfg["enabled"],
                "on_victim": self.cfg["on_victim"], "on_danger": self.cfg["on_danger"],
                "to": self.cfg["to"], "sent": self.sent, "failed": self.failed,
                "last": self.last, "pending": self.q.qsize()}

    # ---------------- demandes d'envoi ----------------
    def _allowed(self, kind, force):
        if force:
            return True
        if not (self.cfg["enabled"] and self.configured):
            return False
        now = time.monotonic()
        if now - self.last_sent.get(kind, -1e9) < self.cfg.get("min_interval", 60):
            return False
        self.last_sent[kind] = now
        return True

    def victim(self, conf, photo, mode, distance):
        if not self.cfg["on_victim"] or not self._allowed("victim", False):
            return False
        t = datetime.now().strftime("%d/%m/%Y à %H:%M:%S")
        rows = [("Confiance de l'IA", f"{conf * 100:.0f} %"), ("Heure", t),
                ("Mode", "automatique" if mode == "auto" else "manuel"),
                ("Distance devant", "—" if distance is None else f"{distance:.0f} cm")]
        self._push(f"🚨 NAJDA : personne détectée ({conf * 100:.0f} %)",
                   "Victime détectée", "#dc2626",
                   "Le robot a détecté une personne. En mode automatique, il s'est arrêté "
                   "et attend votre confirmation sur le tableau de bord.", rows, photo)
        return True

    def danger(self, label, photo, mode):
        if not self.cfg["on_danger"] or not self._allowed("danger", False):
            return False
        t = datetime.now().strftime("%d/%m/%Y à %H:%M:%S")
        rows = [("Capteur", label), ("Heure", t),
                ("Mode", "automatique" if mode == "auto" else "manuel")]
        self._push(f"🔥 NAJDA : {label}", "Danger détecté", "#ea580c",
                   "Le robot a détecté un danger. En mode automatique, il recule et quitte la zone.",
                   rows, photo)
        return True

    def test(self):
        if not self.configured:
            return False
        rows = [("Heure", datetime.now().strftime("%d/%m/%Y à %H:%M:%S")),
                ("Tableau de bord", self.base_url)]
        self._push("✅ NAJDA : email de test", "Email de test", "#2563eb",
                   "Les alertes email du robot NAJDA fonctionnent.", rows, None)
        return True

    def _push(self, subject, title, color, text, rows, photo):
        try:
            self.q.put_nowait((subject, title, color, text, rows, photo))
        except queue.Full:
            pass

    # ---------------- construction + envoi ----------------
    def _html(self, title, color, text, rows, photo):
        trs = "".join(f"<tr><td style='padding:6px 12px;color:#64748b'>{k}</td>"
                      f"<td style='padding:6px 12px;font-weight:600'>{v}</td></tr>" for k, v in rows)
        img = ""
        if photo:
            url = f"{self.base_url}/captures/{photo}"
            img = (f"<p style='margin:16px 0 6px'>Photo en pièce jointe "
                   f"(<a href='{url}'>ouvrir sur le robot</a>).</p>")
        return f"""<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;
border:1px solid #e2e8f0;border-radius:12px;overflow:hidden">
<div style="background:{color};color:#fff;padding:16px 20px;font-size:20px;font-weight:700">
NAJDA · {title}</div>
<div style="padding:18px 20px;color:#0f172a;font-size:14px">
<p style="margin-top:0">{text}</p>
<table style="border-collapse:collapse;background:#f8fafc;border-radius:8px">{trs}</table>
{img}
<p style="margin-bottom:0"><a href="{self.base_url}" style="display:inline-block;background:{color};
color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:700">
Ouvrir le tableau de bord</a></p>
<p style="color:#94a3b8;font-size:12px">Le lien fonctionne si vous êtes sur le même réseau Wi-Fi que le robot.</p>
</div></div>"""

    def _send(self, subject, title, color, text, rows, photo):
        payload = {"from": self.cfg["from"], "to": [self.cfg["to"]], "subject": subject,
                   "html": self._html(title, color, text, rows, photo)}
        if photo:
            path = os.path.join(self.capture_dir, photo)
            if os.path.exists(path):
                with open(path, "rb") as f:
                    payload["attachments"] = [{"filename": photo,
                                               "content": base64.b64encode(f.read()).decode()}]
        req = urllib.request.Request(
            API_URL, data=json.dumps(payload).encode(), method="POST",
            headers={"Authorization": f"Bearer {self.cfg['api_key']}",
                     "Content-Type": "application/json", "User-Agent": "najda-robot/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode() or "{}")

    def run(self):
        while True:
            item = self.q.get()
            subject = item[0]
            t = datetime.now().strftime("%H:%M:%S")
            try:
                self._send(*item)
                self.sent += 1
                self.last = {"time": t, "ok": True, "subject": subject, "error": None}
                msg, ok = f"Email envoyé : {subject}", True
            except urllib.error.HTTPError as e:
                try:
                    detail = json.loads(e.read().decode()).get("message", "")
                except Exception:
                    detail = ""
                err = f"HTTP {e.code} {detail}".strip()
                self.failed += 1
                self.last = {"time": t, "ok": False, "subject": subject, "error": err}
                msg, ok = f"Échec de l'email ({err})", False
            except Exception as e:
                err = "pas d'Internet" if isinstance(e, urllib.error.URLError) else str(e)
                self.failed += 1
                self.last = {"time": t, "ok": False, "subject": subject, "error": err}
                msg, ok = f"Échec de l'email ({err})", False
            if self.on_result:
                self.on_result(ok, msg)
