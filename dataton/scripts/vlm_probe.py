"""Проверка VLM на конкретных моментах: python scripts/vlm_probe.py X-28:7 X-23:15 [--check scan|left]"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.checks import CASHIER_LEFT, SCAN  # noqa: E402
from ml.video import read_frame_at  # noqa: E402
from ml.vlm import VLM  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("moments", nargs="+")
    ap.add_argument("--check", default="scan", choices=["scan", "left"])
    ap.add_argument("--offsets", default="-1,0,1")
    args = ap.parse_args()
    labels = {v["id"]: v for v in json.loads((ROOT / "data" / "labels.json").read_text())}
    t0 = time.time()
    vlm = VLM()
    print(f"загрузка модели {time.time() - t0:.1f}s")
    prompt = SCAN if args.check == "scan" else CASHIER_LEFT
    offsets = [float(x) for x in args.offsets.split(",")]
    for m in args.moments:
        vid, t = m.split(":")
        v = labels[vid]
        frames = [read_frame_at(ROOT / v["file"], min(max(0.0, float(t) + o), v["duration"] - 0.1)) for o in offsets]
        t1 = time.time()
        ans = vlm.ask_json(frames, prompt)
        print(f"\n{vid}@{t}s ({time.time() - t1:.1f}s) gt={[(e['t'], e['type']) for e in v['events']]}")
        print(json.dumps(ans, ensure_ascii=False))


if __name__ == "__main__":
    main()
