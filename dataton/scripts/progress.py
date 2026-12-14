"""Лоадер прогона: python scripts/progress.py [runs/vlm_v1.json] — обновляется каждые 3 с, Ctrl+C для выхода."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
run = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "runs/vlm_v1.json")
labels = json.loads((ROOT / "data" / "labels.json").read_text())
total_dur = sum(v["duration"] for v in labels)

while True:
    try:
        preds = json.loads(run.read_text()) if run.exists() else {}
    except json.JSONDecodeError:
        time.sleep(1)
        continue
    done = [v for v in labels if v["id"] in preds]
    spent = sum(preds[v["id"]]["debug"]["seconds"] for v in done)
    done_dur = sum(v["duration"] for v in done)
    eta = spent / done_dur * (total_dur - done_dur) if done_dur else 0
    frac = done_dur / total_dur
    bar = "█" * int(30 * frac) + "░" * (30 - int(30 * frac))
    last = done[-1]["id"] if done else "—"
    sys.stdout.write(f"\r[{bar}] {len(done)}/{len(labels)} видео | {frac:4.0%} | "
                     f"осталось ~{eta / 60:4.1f} мин | последнее: {last}   ")
    sys.stdout.flush()
    if len(done) == len(labels):
        print("\nготово")
        break
    time.sleep(3)
