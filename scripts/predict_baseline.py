"""Baseline без VLM: правила только по событиям таймлайна. Нужен как нижняя планка метрик."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.timeline import build_timeline  # noqa: E402

RULES = {"cashier_off_seat": "valuables_left_unattended", "crowd": "outsider_in_room"}


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "runs" / "baseline.json")
    preds = {}
    for v in json.loads((ROOT / "data" / "labels.json").read_text()):
        tl = build_timeline(json.loads((ROOT / "cache" / "det" / f"{v['id']}.json").read_text()),
                            ROOT / "cache" / "frames" / v["id"])
        viol = [{"type": RULES[e.kind], "timecode_sec": e.t} for e in tl.events if e.kind in RULES]
        preds[v["id"]] = {"verdict": "violation" if viol else "no_violation", "violations": viol}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(preds, ensure_ascii=False, indent=1))
    print(out)


if __name__ == "__main__":
    main()
