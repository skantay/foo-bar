"""Прогон полного пайплайна (с VLM) по обучающим видео: python scripts/run_vlm_eval.py [out.json] [id ...]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.pipeline import main_eval  # noqa: E402

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="runs/vlm_v1.json")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--reuse", help="взять ответы скана VLM из прошлого прогона (быстрая перенастройка правил)")
    ap.add_argument("--labels", default="data/labels.json")
    a = ap.parse_args()
    main_eval(a.ids or None, a.out, reuse=a.reuse, labels_file=a.labels)
