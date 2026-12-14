"""Оценка предсказаний против data/labels.json по критериям жюри.

Формат предсказаний: {"X-1": {"verdict": "violation", "violations": [{"type": "...", "timecode_sec": 22.0}]}, ...}
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.report import normalize_type  # noqa: E402


def evaluate(preds: dict, labels: list[dict], tol: float = 3.0) -> dict:
    tp = fp = fn = tn = 0
    dt_errors, type_hits, matched, gt_events, rows = [], 0, 0, 0, []
    for v in labels:
        p = preds.get(v["id"], {"verdict": "no_violation", "violations": []})
        p = {**p, "violations": [{**x, "type": normalize_type(str(x.get("type"))) or str(x.get("type"))}
                                 for x in p.get("violations") or []]}
        gt_pos, pred_pos = v["verdict"] == "violation", p["verdict"] == "violation"
        tp += gt_pos and pred_pos
        fn += gt_pos and not pred_pos
        fp += pred_pos and not gt_pos
        tn += not gt_pos and not pred_pos
        notes = []
        for e in (e for e in v["events"] if not e.get("extra")):
            gt_events += 1
            cands = sorted(p["violations"], key=lambda x: abs(x["timecode_sec"] - e["t"]))
            if cands and abs(cands[0]["timecode_sec"] - e["t"]) <= tol:
                matched += 1
                dt_errors.append(abs(cands[0]["timecode_sec"] - e["t"]))
                type_hits += cands[0]["type"] == e["type"]
                notes.append(f"{e['type']}@{e['t']} -> {cands[0]['type']}@{cands[0]['timecode_sec']:.1f}")
            else:
                notes.append(f"{e['type']}@{e['t']} -> MISS")
        if gt_pos != pred_pos or any("MISS" in n for n in notes):
            rows.append(f"{v['id']:6} gt={v['verdict']:12} pred={p['verdict']:12} {'; '.join(notes)}"
                        + ("" if gt_pos else f" preds={[(x['type'], round(x['timecode_sec'], 1)) for x in p['violations']]}"))
    n = len(labels)
    return {
        "verdict_acc": (tp + tn) / n, "recall": tp / max(tp + fn, 1), "fp_rate": fp / max(fp + tn, 1),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "events_localized": f"{matched}/{gt_events} (±{tol}s)",
        "timecode_mae": sum(dt_errors) / max(len(dt_errors), 1),
        "type_acc_on_localized": type_hits / max(matched, 1),
        "errors": rows,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("preds")
    ap.add_argument("--tol", type=float, default=3.0)
    ap.add_argument("--labels", default="data/labels.json")
    args = ap.parse_args()
    labels = json.loads((ROOT / args.labels).read_text())
    res = evaluate(json.loads(Path(args.preds).read_text()), labels, args.tol)
    for k, val in res.items():
        if k != "errors":
            print(f"{k:24} {val:.3f}" if isinstance(val, float) else f"{k:24} {val}")
    print("\nОшибки:")
    print("\n".join(res["errors"]) or "нет")


if __name__ == "__main__":
    main()
