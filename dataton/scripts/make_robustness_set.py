"""Стресс-тест «другой угол камеры» (критерий 5): искажённые копии обучающих видео с той же разметкой.
Не заменяет реальную съёмку с другого ракурса, но ловит хрупкие пиксельные эвристики.
python scripts/make_robustness_set.py  ->  open_aug/videos/*.mov + data/labels_aug.json"""
import json
import random
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "open_aug" / "videos"

TRANSFORMS = {
    # поворот камеры + кроп чёрных углов
    "rot": lambda r: f"rotate={r.choice([-1, 1]) * r.uniform(6, 10):.1f}*PI/180:fillcolor=black,crop=iw*0.82:ih*0.82",
    # «камера выше/сбоку»: перспективное искажение
    "persp": lambda r: (f"perspective=x0={r.randint(30, 70)}:y0=0:x1=W-{r.randint(0, 30)}:y1={r.randint(20, 60)}"
                        f":x2=0:y2=H:x3=W:y3=H-{r.randint(20, 60)}"),
    # другой кадр: кроп с увеличением
    "crop": lambda r: f"crop=iw*{r.uniform(0.75, 0.85):.2f}:ih*{r.uniform(0.75, 0.85):.2f},scale=464:848",
    # камера с другой стороны
    "flip": lambda r: "hflip",
    # другое освещение
    "light": lambda r: f"eq=brightness={r.uniform(-0.15, -0.05):.2f}:saturation={r.uniform(0.6, 0.9):.2f}",
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)
    labels = json.loads((ROOT / "data" / "labels.json").read_text())
    aug = []
    for v in labels:
        kind = rng.choice(list(TRANSFORMS))
        vf = TRANSFORMS[kind](rng) + ",scale=trunc(iw/2)*2:trunc(ih/2)*2"
        dst = OUT / f"{v['id']}_{kind}.mov"
        if not dst.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(ROOT / v["file"]), "-vf", vf, "-an",
                            "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", str(dst)], check=True)
        aug.append({**v, "id": f"{v['id']}_{kind}", "file": str(dst.relative_to(ROOT)), "transform": kind, "source": v["id"]})
        print(dst.name, flush=True)
    (ROOT / "data" / "labels_aug.json").write_text(json.dumps(aug, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
