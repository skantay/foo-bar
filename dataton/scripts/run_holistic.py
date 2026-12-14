"""Прогон «общего взгляда» по обучающим видео: python scripts/run_holistic.py runs/holistic.json [id ...]"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.holistic import holistic_findings  # noqa: E402
from ml.video import video_info  # noqa: E402
from ml.vlm import VLM  # noqa: E402

out = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "runs/holistic.json")
ids = set(sys.argv[2:])
vlm = VLM()
preds = json.loads(out.read_text()) if out.exists() else {}
for v in json.loads((ROOT / "data" / "labels.json").read_text()):
    if (ids and v["id"] not in ids) or v["id"] in preds:
        continue
    t0 = time.time()
    f, raw = holistic_findings(ROOT / v["file"], vlm, video_info(ROOT / v["file"])["duration"])
    preds[v["id"]] = {"verdict": "violation" if f else "no_violation",
                      "violations": [{"type": x.type, "timecode_sec": x.t} for x in f],
                      "debug": {"seconds": round(time.time() - t0, 1), "raw": raw}}
    out.write_text(json.dumps(preds, ensure_ascii=False, indent=1))
    print(v["id"], preds[v["id"]]["verdict"], [(x.type, round(x.t)) for x in f], f"{time.time() - t0:.0f}s", flush=True)
