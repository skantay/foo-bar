"""Ответ модели (любой) -> готовый ответ API жюри с кадрами и нормами.
python scripts/make_report.py raw.json video.mov [out.json]   (raw.json — формат из docs/contract.md)"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.report import build_report  # noqa: E402

raw = json.loads(Path(sys.argv[1]).read_text())
res = build_report(raw, Path(sys.argv[2]))
out = sys.argv[3] if len(sys.argv) > 3 else "report.json"
Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1))
print(f"{res['verdict']}: {[(v['type'], v['timecode_sec']) for v in res['violations']]} -> {out}")
