"""Прогоняет детектор по всем видео, кэширует детекции и кадры (5 fps) в cache/."""
import json
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.detector import Detector  # noqa: E402
from ml.video import iter_frames  # noqa: E402

FPS, BATCH = 5.0, 16


def main():
    args = sys.argv[1:]
    labels_file = "data/labels.json"
    if args and args[0].endswith(".json"):
        labels_file, args = args[0], args[1:]
    labels = json.loads((ROOT / labels_file).read_text())
    only = set(args)
    det = Detector()
    for v in labels:
        if only and v["id"] not in only:
            continue
        out = ROOT / "cache" / "det" / f"{v['id']}.json"
        if out.exists() and not only:
            continue
        frame_dir = ROOT / "cache" / "frames" / v["id"]
        frame_dir.mkdir(parents=True, exist_ok=True)
        t0, records, buf = time.time(), [], []

        def flush():
            for fr, dets in zip(buf, det([f.rgb for f in buf])):
                records.append({"i": fr.index, "t": round(fr.t, 3), "dets": dets})
            buf.clear()

        for fr in iter_frames(ROOT / v["file"], FPS):
            cv2.imwrite(str(frame_dir / f"{fr.index:06d}.jpg"), cv2.cvtColor(fr.rgb, cv2.COLOR_RGB2BGR),
                        [cv2.IMWRITE_JPEG_QUALITY, 90])
            buf.append(fr)
            if len(buf) == BATCH:
                flush()
        if buf:
            flush()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"id": v["id"], "fps": FPS, "frames": records}))
        print(f"{v['id']}: {len(records)} кадров за {time.time() - t0:.1f}s ({v['duration']:.0f}s видео)", flush=True)


if __name__ == "__main__":
    main()
