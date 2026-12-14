"""Сравнение стратегий объединения точных модулей и «общего взгляда» по recall/ложным.
python scripts/combine.py runs/v10.json runs/holistic.json"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
L = json.loads((ROOT / "data" / "labels.json").read_text())


def metrics(P, name):
    tp = fp = fn = tn = strict = 0
    for v in L:
        p = P.get(v["id"], {"verdict": "no_violation", "violations": []})
        pv, gv = p["verdict"] == "violation", v["verdict"] == "violation"
        tp += pv and gv; fp += pv and not gv; fn += gv and not pv; tn += not pv and not gv
        if gv:
            strict += any(x["type"] == e["type"] and abs(x["timecode_sec"] - e["t"]) <= 3
                          for e in v["events"] for x in p["violations"])
    missed = [v["id"] for v in L if v["verdict"] == "violation" and P.get(v["id"], {}).get("verdict") != "violation"]
    print(f"{name:34} acc {(tp + tn) / 40:.2f} | recall {tp / (tp + fn):.2f} ({tp}/{tp + fn}) | "
          f"ложные {fp}/{fp + tn} | тип+время {strict}/21 | пропуски {missed}")


def merge(*runs, filt=lambda x, k: True):
    out = {}
    for v in L:
        viol = [x for r in runs for x in r.get(v["id"], {}).get("violations", []) if filt(x, v["id"])]
        out[v["id"]] = {"verdict": "violation" if viol else "no_violation", "violations": viol}
    return out


precise, hol = (json.loads((ROOT / a).read_text()) for a in sys.argv[1:3])
metrics(precise, "точные модули")
metrics(hol, "общий взгляд")
metrics(merge(precise, hol), "ИЛИ")
# общий взгляд: тип упомянут ≥2 раз (устойчивее к случайной галлюцинации)
cnt = {k: {} for k in hol}
for k, p in hol.items():
    for x in p["violations"]:
        cnt[k][x["type"]] = cnt[k].get(x["type"], 0) + 1
metrics(merge(precise, hol, filt=lambda x, k: k not in hol or x["type"] not in cnt.get(k, {}) or cnt[k][x["type"]] >= 2
              or x in precise.get(k, {}).get("violations", [])), "ИЛИ, общий взгляд ≥2 упоминаний")
for drop in ["client_left_before_count", "client_no_id_check", "count_without_machine", "outsider_in_room"]:
    metrics(merge(precise, hol, filt=lambda x, k, d=drop: not (x["type"] == d and x not in precise.get(k, {}).get("violations", []))),
            f"ИЛИ без «{drop[:18]}» от общего")
