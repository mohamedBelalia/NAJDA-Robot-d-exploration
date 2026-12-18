"""
NAJDA - Journal de mission enregistré en CSV (ouvrable avec Excel)

Chaque événement est ajouté immédiatement dans logs/journal.csv :
  date ; heure ; niveau ; type ; message ; mode ; etat ; distance_cm ; photo
Le tableau de bord télécharge le CSV avec en plus une colonne « lien_photo »
(adresse complète de l'image, cliquable dans Excel).
"""
import csv
import io
import os
import shutil
import threading
from datetime import datetime

FIELDS = ["date", "heure", "niveau", "type", "message", "mode", "etat", "distance_cm", "photo"]
LEVELS = {"info": "info", "warning": "attention", "danger": "danger"}


class Logbook:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            self._new_file()

    def _new_file(self):
        # utf-8-sig + ";" : s'ouvre directement avec les accents dans Excel (FR)
        with open(self.path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f, delimiter=";").writerow(FIELDS)

    def write(self, level, kind, message, mode="", state="", distance=None, photo=None):
        now = datetime.now()
        row = [now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), LEVELS.get(level, level),
               kind, message, mode, state,
               "" if distance is None else f"{distance:.0f}", photo or ""]
        with self.lock:
            try:
                with open(self.path, "a", newline="", encoding="utf-8") as f:
                    csv.writer(f, delimiter=";").writerow(row)
            except OSError:
                pass

    def count(self):
        with self.lock:
            try:
                with open(self.path, encoding="utf-8-sig") as f:
                    return max(0, sum(1 for _ in f) - 1)
            except OSError:
                return 0

    def export(self, base_url):
        """CSV complet avec une colonne lien_photo (adresse absolue de chaque image)."""
        out = io.StringIO()
        w = csv.writer(out, delimiter=";")
        w.writerow(FIELDS + ["lien_photo"])
        with self.lock:
            with open(self.path, newline="", encoding="utf-8-sig") as f:
                reader = csv.reader(f, delimiter=";")
                next(reader, None)
                for row in reader:
                    row = (row + [""] * len(FIELDS))[:len(FIELDS)]
                    photo = row[-1]
                    w.writerow(row + [f"{base_url}/captures/{photo}" if photo else ""])
        return "﻿" + out.getvalue()

    def archive(self):
        """Nouvelle mission : l'ancien journal est gardé sous logs/mission_<date>.csv."""
        with self.lock:
            name = None
            if os.path.exists(self.path) and os.path.getsize(self.path) > 0:
                name = datetime.now().strftime("mission_%Y%m%d_%H%M%S.csv")
                shutil.move(self.path, os.path.join(os.path.dirname(self.path), name))
            self._new_file()
        return name

    def archives(self):
        folder = os.path.dirname(self.path)
        return sorted((f for f in os.listdir(folder) if f.startswith("mission_")), reverse=True)
