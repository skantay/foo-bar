"""Печатает людей внутри кассы и их роли по каждому видео (для проверки глазами)."""
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.scene import assign_roles, inside_tracks, link_tracks  # noqa: E402
from ml.tracking import track_people  # noqa: E402


def analyze(vid: str):
    data = json.loads((ROOT / "cache" / "det" / f"{vid}.json").read_text())
    fd = ROOT / "cache" / "frames" / vid
    tracks = track_people(data["frames"], data["fps"], frame_loader=lambda i: cv2.imread(str(fd / f"{i:06d}.jpg")))
    kept, ref = inside_tracks(tracks)
    inside = link_tracks(kept)
    assign_roles(inside, data["frames"])
    return inside, ref


def main():
    labels = {v["id"]: v for v in json.loads((ROOT / "data" / "labels.json").read_text())}
    ids = sys.argv[1:] or [p.stem for p in sorted((ROOT / "cache" / "det").glob("*.json"))]
    for vid in ids:
        inside, ref = analyze(vid)
        ev = [(e["t"], e["type"]) for e in labels[vid]["events"]]
        print(f"\n{vid} ({labels[vid]['duration']:.0f}s) gt={ev or 'нет нарушений'}")
        for p in sorted(inside, key=lambda p: p.start):
            print(f"   {p.role:9} {p.start:5.1f}-{p.end:5.1f}s parts={len(p.parts)}")


if __name__ == "__main__":
    main()
