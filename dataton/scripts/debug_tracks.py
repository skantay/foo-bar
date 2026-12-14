"""Контактный лист: кадры раз в N секунд с боксами треков. python scripts/debug_tracks.py X-18 [шаг_сек]"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.tracking import track_people  # noqa: E402

COLORS = [(230, 25, 75), (60, 180, 75), (0, 130, 200), (245, 130, 48), (145, 30, 180), (70, 240, 240),
          (240, 50, 230), (210, 245, 60), (128, 0, 0), (0, 0, 128)]


def main():
    vid, step = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    data = json.loads((ROOT / "cache" / "det" / f"{vid}.json").read_text())
    frame_dir = ROOT / "cache" / "frames" / vid
    tracks = track_people(data["frames"], data["fps"],
                          frame_loader=lambda i: cv2.imread(str(frame_dir / f"{i:06d}.jpg")))
    for tr in tracks:
        print(f"track {tr.tid}: {tr.start:.1f}-{tr.end:.1f}s, median box {np.median(tr.arr(), axis=0).round()}")
    tiles, next_t = [], 0.0
    for fr in data["frames"]:
        if fr["t"] < next_t:
            continue
        next_t = fr["t"] + step
        img = cv2.imread(str(ROOT / "cache" / "frames" / vid / f"{fr['i']:06d}.jpg"))
        for d in fr["dets"]:
            if d["cls"] not in ("person", "chair", "diningtable") and d["score"] > 0.35:
                x1, y1, x2, y2 = map(int, d["box"])
                cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 255), 1)
                cv2.putText(img, d["cls"], (x1, y1 - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
        for tr in tracks:
            box = tr.box_at(fr["t"])
            if box is not None:
                x1, y1, x2, y2 = map(int, box)
                c = COLORS[tr.tid % len(COLORS)]
                cv2.rectangle(img, (x1, y1), (x2, y2), c, 2)
                cv2.putText(img, str(tr.tid), (x1 + 3, y1 + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.7, c, 2)
        cv2.putText(img, f"{fr['t']:.1f}s", (5, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
        tiles.append(cv2.resize(img, (232, 424)))
    cols = 8
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    sheet = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
    out = ROOT / "cache" / "debug" / f"{vid}_tracks.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    print(out)


if __name__ == "__main__":
    main()
