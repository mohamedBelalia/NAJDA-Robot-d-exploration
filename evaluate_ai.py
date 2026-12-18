"""
NAJDA - Évaluation du modèle de détection de victimes (pour le rapport)

Jeu de test (photos prises par la caméra du robot, boutons du tableau de bord) :
  dataset/person/     -> images AVEC une personne
  dataset/no_person/  -> images SANS personne

Calcule : précision, rappel, F1, exactitude, matrice de confusion, latence.
Résultats : reports/metrics.json, reports/predictions.csv et 3 graphiques PNG.

Lancer (arrêter app.py avant) :  python evaluate_ai.py
"""
import csv
import glob
import json
import os
import statistics
import sys
import time

import config
from ai import detect_persons, load_model

THRESHOLDS = [round(0.30 + 0.05 * i, 2) for i in range(11)]   # 0.30 -> 0.80


def load_images():
    data = []
    for label, folder in ((1, "person"), (0, "no_person")):
        for ext in ("*.jpg", "*.jpeg", "*.png"):
            for path in sorted(glob.glob(os.path.join(config.DATASET_DIR, folder, ext))):
                data.append((path, label))
    return data


def metrics_at(preds, thr):
    tp = sum(1 for p in preds if p["label"] == 1 and p["score"] >= thr)
    fn = sum(1 for p in preds if p["label"] == 1 and p["score"] < thr)
    fp = sum(1 for p in preds if p["label"] == 0 and p["score"] >= thr)
    tn = sum(1 for p in preds if p["label"] == 0 and p["score"] < thr)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    acc = (tp + tn) / len(preds) if preds else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    return {"threshold": thr, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(precision, 3), "recall": round(recall, 3),
            "f1": round(f1, 3), "accuracy": round(acc, 3),
            "false_alarm_rate": round(fpr, 3)}


def make_charts(preds, table, chosen, latencies):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib absent : graphiques non générés (pip install matplotlib)")
        return []
    files = []

    # 1. Matrice de confusion
    m = chosen
    fig, ax = plt.subplots(figsize=(4.6, 4))
    grid = [[m["tp"], m["fn"]], [m["fp"], m["tn"]]]
    ax.imshow(grid, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, grid[i][j], ha="center", va="center", fontsize=18,
                    color="white" if grid[i][j] > max(max(r) for r in grid) / 2 else "black")
    ax.set_xticks([0, 1], ["Personne", "Pas de personne"])
    ax.set_yticks([0, 1], ["Personne", "Pas de personne"])
    ax.set_xlabel("Prédiction")
    ax.set_ylabel("Réalité")
    ax.set_title(f"Matrice de confusion (seuil {m['threshold']})")
    fig.tight_layout()
    files.append(os.path.join(config.REPORT_DIR, "confusion_matrix.png"))
    fig.savefig(files[-1], dpi=150)
    plt.close(fig)

    # 2. Précision / rappel / F1 selon le seuil
    fig, ax = plt.subplots(figsize=(6, 3.8))
    thr = [r["threshold"] for r in table]
    ax.plot(thr, [r["precision"] for r in table], marker="o", label="Précision")
    ax.plot(thr, [r["recall"] for r in table], marker="o", label="Rappel")
    ax.plot(thr, [r["f1"] for r in table], marker="o", label="F1")
    ax.axvline(chosen["threshold"], color="gray", linestyle="--", linewidth=1)
    ax.set_xlabel("Seuil de confiance")
    ax.set_ylim(0, 1.05)
    ax.set_title("Performance selon le seuil")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    files.append(os.path.join(config.REPORT_DIR, "threshold_curve.png"))
    fig.savefig(files[-1], dpi=150)
    plt.close(fig)

    # 3. Latence
    fig, ax = plt.subplots(figsize=(6, 3.5))
    ax.hist(latencies, bins=20, color="#1f3a5f")
    ax.axvline(statistics.mean(latencies), color="#e8590c", linestyle="--",
               label=f"moyenne {statistics.mean(latencies):.0f} ms")
    ax.set_xlabel("Latence d'inférence (ms)")
    ax.set_ylabel("Nombre d'images")
    ax.set_title("Latence sur Raspberry Pi 5")
    ax.legend()
    fig.tight_layout()
    files.append(os.path.join(config.REPORT_DIR, "latency.png"))
    fig.savefig(files[-1], dpi=150)
    plt.close(fig)
    return files


def main():
    import cv2
    os.makedirs(config.REPORT_DIR, exist_ok=True)
    data = load_images()
    n_pos = sum(1 for _, l in data if l == 1)
    n_neg = len(data) - n_pos
    print(f"Jeu de test : {n_pos} images avec personne, {n_neg} sans personne")
    if n_pos == 0 or n_neg == 0:
        print("Il faut des images dans dataset/person ET dataset/no_person "
              "(boutons du tableau de bord).")
        sys.exit(1)

    model, backend = load_model(config.MODEL_DIR)
    imgsz = config.AI["imgsz"]
    print(f"Modèle : {backend}, entrée {imgsz} px\n")
    detect_persons(model, cv2.imread(data[0][0]), imgsz)   # préchauffage

    preds, latencies = [], []
    for i, (path, label) in enumerate(data, 1):
        img = cv2.imread(path)
        t0 = time.perf_counter()
        boxes = detect_persons(model, img, imgsz, min_conf=0.05)
        ms = (time.perf_counter() - t0) * 1000
        latencies.append(ms)
        score = boxes[0]["conf"] if boxes else 0.0
        preds.append({"file": os.path.relpath(path, config.BASE_DIR), "label": label,
                      "score": round(score, 4), "latency_ms": round(ms, 1)})
        print(f"[{i:3d}/{len(data)}] {'personne' if label else 'vide    '} "
              f"score {score:.2f}  {ms:5.0f} ms  {os.path.basename(path)}")

    table = [metrics_at(preds, t) for t in THRESHOLDS]
    current = metrics_at(preds, config.AI["threshold"])
    best = max(table, key=lambda r: (r["f1"], -r["false_alarm_rate"]))

    print("\nSeuil | Précision | Rappel |  F1   | Exactitude | Fausses alertes")
    for r in table:
        mark = "  <- meilleur F1" if r is best else ""
        print(f" {r['threshold']:.2f} |   {r['precision']:.2f}    |  {r['recall']:.2f}  | "
              f"{r['f1']:.2f}  |    {r['accuracy']:.2f}    |      {r['false_alarm_rate']:.2f}{mark}")

    lat = {"mean_ms": round(statistics.mean(latencies), 1),
           "median_ms": round(statistics.median(latencies), 1),
           "p95_ms": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 1),
           "fps_equivalent": round(1000 / statistics.mean(latencies), 1)}
    print(f"\nSeuil actuel ({current['threshold']}) : précision {current['precision']}, "
          f"rappel {current['recall']}, F1 {current['f1']}, "
          f"TP={current['tp']} FP={current['fp']} FN={current['fn']} TN={current['tn']}")
    print(f"Latence : moyenne {lat['mean_ms']} ms, médiane {lat['median_ms']} ms, "
          f"p95 {lat['p95_ms']} ms (~{lat['fps_equivalent']} img/s)")

    with open(os.path.join(config.REPORT_DIR, "predictions.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "label", "score", "latency_ms"])
        w.writeheader()
        w.writerows(preds)
    with open(os.path.join(config.REPORT_DIR, "metrics.json"), "w") as f:
        json.dump({"model": backend, "imgsz": imgsz, "n_person": n_pos, "n_no_person": n_neg,
                   "current_threshold": current, "best_threshold": best,
                   "by_threshold": table, "latency": lat}, f, indent=2, ensure_ascii=False)
    charts = make_charts(preds, table, current, latencies)
    print("\nFichiers créés dans reports/ : metrics.json, predictions.csv"
          + "".join(f", {os.path.basename(c)}" for c in charts))
    print(f"Conseil : seuil avec le meilleur F1 = {best['threshold']} "
          f"(à reporter dans config.py ou depuis le tableau de bord).")


if __name__ == "__main__":
    main()
