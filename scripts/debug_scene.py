"""Контактный лист сцены: место кассира (синий), стол (жёлтый), зона посетителей (белый),
люди: кассир на месте (синий), посетитель (зелёный), прочие (серый). python scripts/debug_scene.py X-35 [шаг]"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.roles import build_scene  # noqa: E402
from ml.tracking import iou  # noqa: E402

vid, step = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
det = json.loads((ROOT / "cache" / "det" / f"{vid}.json").read_text())
sc = build_scene(det)
seat, desk = sc.seat, sc.desk
seat_h = seat[3] - seat[1]
dw, dh = desk[2] - desk[0], desk[3] - desk[1]
zone = [seat[0] - 1.6 * seat_h, seat[1] - 0.35 * seat_h, seat[2] + 1.6 * seat_h, seat[3] + 1.0 * seat_h]
tiles, nxt = [], 0.0
for k, f in enumerate(det["frames"]):
    if f["t"] < nxt:
        continue
    nxt = f["t"] + step
    img = cv2.imread(str(ROOT / "cache" / "frames" / vid / f"{f['i']:06d}.jpg"))
    for b, c in [(seat, (255, 0, 0)), (desk, (0, 255, 255)), (zone, (255, 255, 255))]:
        cv2.rectangle(img, tuple(map(int, b[:2])), tuple(map(int, b[2:])), c, 1)
    for d in f["dets"]:
        if d["cls"] in ("handbag", "backpack", "suitcase") and d["score"] > 0.3:
            x1, y1, x2, y2 = map(int, d["box"])
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 0, 255), 1)
            cv2.putText(img, d["cls"][:4], (x1, y1 - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
        if d["cls"] != "person" or d["score"] <= 0.35:
            continue
        b = d["box"]
        foot = ((b[0] + b[2]) / 2, b[3])
        if iou(b, seat) > 0.25:
            c = (255, 0, 0)
        elif (b[3] - b[1]) >= 0.5 * seat_h and zone[0] <= foot[0] <= zone[2] and zone[1] <= foot[1] <= zone[3]:
            c = (0, 200, 0)
        else:
            c = (150, 150, 150)
        cv2.rectangle(img, tuple(map(int, b[:2])), tuple(map(int, b[2:])), c, 2)
    cv2.putText(img, f"{f['t']:.0f}s v={sc.visitors[k]} seat={int(sc.cashier_at_seat[k])}", (5, 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    tiles.append(cv2.resize(img, (232, 424)))
cols = 8
while len(tiles) % cols:
    tiles.append(np.zeros_like(tiles[0]))
out = ROOT / "cache" / "debug" / f"{vid}_scene.jpg"
cv2.imwrite(str(out), np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]))
print(out)
