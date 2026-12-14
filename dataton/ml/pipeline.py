"""Полный анализ одного видео: детекция → таймлайн событий → чек-листы VLM → правила → ответ по схеме API."""
import base64
import json
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from .checks import DESK_EXTRA, DESK_MONEY, OUTSIDER, SCAN
from .rules import TYPES, rule_text
from .timeline import find_static
from .video import iter_frames, read_frame_at, video_info


@dataclass
class Finding:
    type: str
    t: float
    facts: str                       # что видно, по-русски, только наблюдаемое
    confidence: float = 0.5
    evidence_t: list[float] = field(default_factory=list)


def run_detection(video: Path, frame_dir: Path, detector, fps: float = 5.0) -> dict:
    frame_dir.mkdir(parents=True, exist_ok=True)
    records, buf = [], []

    def flush():
        for fr, dets in zip(buf, detector([f.rgb for f in buf])):
            records.append({"i": fr.index, "t": round(fr.t, 3), "dets": dets})
        buf.clear()

    for fr in iter_frames(video, fps):
        cv2.imwrite(str(frame_dir / f"{fr.index:06d}.jpg"), cv2.cvtColor(fr.rgb, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 90])
        buf.append(fr)
        if len(buf) == 16:
            flush()
    if buf:
        flush()
    return {"fps": fps, "frames": records}


def _frames(video: Path, times: list[float], duration: float) -> list[np.ndarray]:
    return [read_frame_at(video, float(np.clip(t, 0, duration - 0.1))) for t in times]


def _yes(ans: dict, key: str) -> bool:
    return ans.get(key) is True or str(ans.get(key)).lower() == "true"


def seat_box(det: dict) -> np.ndarray | None:
    """Рабочее место кассира = медианный бокс самого длинного трека (кассир сидит дольше всех)."""
    from .tracking import seated_box, track_people
    tracks = track_people(det["frames"], det["fps"])
    if not tracks:
        return None
    return seated_box(max(tracks, key=lambda t: t.duration))


def seat_empty_intervals(det: dict, seat: np.ndarray, min_len: float = 2.0) -> list[tuple[float, float]]:
    """Интервалы, когда ни один человек не пересекается с рабочим местом кассира.
    Проще и надёжнее склейки треков: не важно, кто именно ушёл, важно, что место пустует."""
    from .tracking import iou
    frames = det["frames"]
    t = np.array([f["t"] for f in frames])
    occ = np.array([any(iou(seat, d["box"]) > 0.25 for d in f["dets"] if d["cls"] == "person" and d["score"] > 0.3)
                    for f in frames])
    # пустое место до первого появления кассира — она ещё не пришла, это не уход
    first = int(np.argmax(occ)) if occ.any() else len(occ)
    out, i = [], max(1, first)
    while i < len(occ):
        if not occ[i]:
            j = i
            while j < len(occ) and not occ[j]:
                j += 1
            end = t[min(j, len(t) - 1)]
            if end - t[i] >= min_len:
                out.append((float(t[i]), float(end)))
            i = j
        else:
            i += 1
    return out


def workplace_box(seat: np.ndarray, shape) -> tuple[int, int, int, int]:
    """Область рабочего места вокруг позиции кассира: стол, ноутбук, сейф рядом."""
    h, cx, cy = seat[3] - seat[1], (seat[0] + seat[2]) / 2, (seat[1] + seat[3]) / 2
    H, W = shape[:2]
    return (int(max(0, cx - 1.3 * h)), int(max(0, cy - 1.1 * h)), int(min(W, cx + 1.3 * h)), int(min(H, cy + 0.9 * h)))


def screen_unlocked(rgb: np.ndarray, laptop_box) -> bool:
    """Экран ноутбука светится рабочим окном (а не погашен / не экран блокировки).
    На обучающих видео доля тёмных пикселей экрана: ~0.06–0.10 у включённого, ~0.35 у заблокированного."""
    x1, y1, x2, y2 = map(int, laptop_box)
    screen = rgb[y1:y1 + int(0.6 * (y2 - y1)), x1:x2]
    if screen.size == 0:
        return False
    v = cv2.cvtColor(screen, cv2.COLOR_RGB2HSV)[..., 2]
    return float(np.mean(v < 70)) < 0.2


def check_cashier_left(video: Path, det: dict, static: list[dict], vlm, duration: float) -> list[Finding]:
    """В каждый момент, когда рабочее место кассира пустеет, смотрим, что осталось на столе."""
    seat = seat_box(det)
    if seat is None:
        return []
    laptops = sorted([s for s in static if s["cls"] == "laptop"], key=lambda s: -s["n"])
    out = []
    for t_start, t_end in seat_empty_intervals(det, seat):
        t_off = max(0.0, t_start - 0.5)
        t_look = min(t_start + 2.0, t_end, duration - 0.1)
        frame = read_frame_at(video, t_look)
        left = f"на {t_off:.0f}-й секунде кассир покидает рабочее место"
        x1, y1, x2, y2 = workplace_box(seat, frame.shape)
        crop = cv2.resize(frame[y1:y2, x1:x2], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        ans = vlm.ask_json([crop], DESK_EXTRA)
        items = [str(x) for x in ans.get("extra_items") or [] if str(x).strip()]
        if items or _yes(ans, "money_visible"):
            what = ", ".join(items) if items else "наличные деньги"
            out.append(Finding("valuables_left_unattended", t_off,
                               f"{left}; на столе без присмотра остаются предметы: {what}", 0.7, [t_off, t_look]))
        if laptops and screen_unlocked(frame, laptops[0]["box"]):
            out.append(Finding("workstation_unlocked", t_off,
                               f"{left}; экран ноутбука остаётся включённым, без блокировки", 0.7, [t_off, t_look]))
    return out


def check_food(det: dict, seat: np.ndarray, min_share: float = 0.35, hold: float = 2.0) -> list[Finding]:
    """Напиток/еда на рабочем месте кассира большую часть видео (п. 12 по смыслу).
    «Телефон» детектора не используем: он путает с ним стационарный телефон и калькулятор."""
    food = {"cup", "bottle", "sandwich", "donut", "cake", "banana", "apple", "wine glass"}
    x1, y1, x2, y2 = workplace_box(seat, (10 ** 6, 10 ** 6))
    frames = det["frames"]
    present = np.array([any(d["cls"] in food and d["score"] > 0.3 and x1 <= (d["box"][0] + d["box"][2]) / 2 <= x2
                            and y1 <= (d["box"][1] + d["box"][3]) / 2 <= y2 for d in f["dets"]) for f in frames])
    if present.mean() < min_share:
        return []
    k = int(hold * det["fps"])
    for i in range(len(present) - k):
        if present[i:i + k].all():
            t = frames[i]["t"]
            return [Finding("food_drink", t, f"с {t:.0f}-й секунды на рабочем месте кассира стоит напиток/еда",
                            0.5, [t, t + 2])]
    return []


def check_next_client(video: Path, scene, vlm, duration: float) -> list[Finding]:
    """Начало второго и следующих визитов: на столе не должно оставаться денег предыдущего клиента (п. 20)."""
    out = []
    seat = scene.seat
    for prev, cur in zip(scene.visits, scene.visits[1:]):
        if cur.start - prev.end > 60:
            continue
        t = cur.start
        frame = read_frame_at(video, t)
        x1, y1, x2, y2 = workplace_box(seat, frame.shape)
        crop = cv2.resize(frame[y1:y2, x1:x2], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        ans = vlm.ask_json([crop], DESK_MONEY)
        if _yes(ans, "money_visible"):
            out.append(Finding("cash_not_secured_before_next_client", t,
                               f"на {t:.0f}-й секунде входит следующий посетитель, а на столе кассира остаются "
                               f"наличные предыдущего клиента", 0.6, [t, t + 1.5]))
    return out


def scan_windows(video: Path, vlm, duration: float, step: float, span: float = 1.2,
                 max_calls: int = 22) -> list[tuple[float, dict]]:
    """Скан видео окнами. Шаг растёт для длинных видео, чтобы уложиться в лимит 5 минут на видео."""
    res = []
    step = max(step, duration / max_calls)
    t = 0.5
    while t < duration - 0.3:
        frames = _frames(video, [t, t + span], duration)
        res.append((t, vlm.ask_json(frames, SCAN)))
        t += step
    return res


def rules_from_scan(scan: list[tuple[float, dict]]) -> list[Finding]:
    out: list[Finding] = []

    def persist(key, i, k=2):
        return all(_yes(scan[j][1], key) for j in range(i, min(i + k, len(scan))))

    id_seen = False
    for i, (t, a) in enumerate(scan):
        id_seen = id_seen or _yes(a, "id_document_shown")
        n = a.get("people_in_room")
        if isinstance(n, (int, float)) and n >= 3 and i + 1 < len(scan) and \
                isinstance(scan[i + 1][1].get("people_in_room"), (int, float)) and scan[i + 1][1]["people_in_room"] >= 3:
            out.append(Finding("outsider_in_room", t, f"в кассе одновременно находятся {int(n)} человека: "
                               "во время обслуживания в помещение заходит посторонний", 0.6, [t, t + 1]))
        if _yes(a, "someone_entering") and persist("door_open", i, 2) and i + 1 < len(scan):
            out.append(Finding("door_left_open", t, "человек входит в кассу, дверь после входа остаётся открытой",
                               0.5, [t, t + 2]))
        if _yes(a, "safe_door_open") and _yes(a, "cashier_at_desk") and persist("safe_door_open", i, 2):
            out.append(Finding("safe_open_during_work", t, "кассир работает за столом при открытой дверце сейфа",
                               0.5, [t, t + 1]))
        if _yes(a, "someone_entering") and _yes(a, "cash_on_desk"):
            out.append(Finding("cash_not_secured_before_next_client", t,
                               "на столе лежат наличные, при этом в кассу входит следующий посетитель", 0.5, [t, t + 1]))
        # пересчёт, удостоверения, инкассатор: 4B-модель на полном кадре их не различает (см. vlm_probe) —
        # правила включаются после проверки на увеличенных фрагментах, иначе дают ложные срабатывания
        if persist("food_or_drink", i, 2):
            out.append(Finding("food_drink", t, "на рабочем месте кассира еда или напитки", 0.5, [t]))
        if persist("personal_items_on_desk", i, 2) or persist("cashier_phone", i, 2):
            what = "телефон в руках кассира" if _yes(a, "cashier_phone") else "личные вещи на кассовом столе"
            out.append(Finding("personal_items", t, f"на рабочем месте {what}", 0.5, [t]))
    return out


def merge(findings: list[Finding], window: float = 6.0) -> list[Finding]:
    """Один тип — одно событие на окно: оставляем самое раннее (таймкод начала нарушения)."""
    kept: list[Finding] = []
    for f in sorted(findings, key=lambda f: (f.type, f.t)):
        if kept and kept[-1].type == f.type and f.t - kept[-1].t < window:
            continue
        kept.append(f)
    return sorted(kept, key=lambda f: f.t)


def evidence(video: Path, f: Finding, duration: float) -> list[dict]:
    out = []
    for t in (f.evidence_t or [f.t])[:3]:
        t = float(np.clip(t, 0, duration - 0.1))
        rgb = read_frame_at(video, t)
        ok, jpg = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
        out.append({"timestamp_sec": round(t, 2), "image_base64": base64.b64encode(jpg.tobytes()).decode()})
    return out


def to_api(findings: list[Finding], video: Path, duration: float, with_images: bool = True) -> dict:
    violations = []
    for f in findings:
        meta = TYPES[f.type]
        violations.append({
            "type": meta["title"],
            "type_code": f.type,
            "timecode_sec": round(f.t, 1),
            "description": f"{f.facts[0].upper() + f.facts[1:]}. Может указывать на нарушение: {rule_text(f.type)}.",
            "evidence_frames": evidence(video, f, duration) if with_images else [],
            "rule": meta["rules"],
            "basis_level": meta["level"],
            "confidence": f.confidence,
        })
    return {"verdict": "violation" if violations else "no_violation", "violations": violations}


def analyze(video: Path, detector, vlm, det_cache: dict | None = None, frame_dir: Path | None = None,
            scan_step: float = 3.0, with_images: bool = True,
            progress: Callable[[str], None] = lambda s: None, reuse_scan: list | None = None,
            use_scan: bool = False) -> dict:
    t0 = time.time()
    duration = video_info(video)["duration"]
    frame_dir = frame_dir or Path(tempfile.mkdtemp(prefix="frames_"))
    progress("detection")
    det = det_cache or run_detection(video, frame_dir, detector)
    progress("roles")
    from .roles import build_scene
    scene = build_scene(det, frame_dir)
    findings = []
    for t, why in scene.outsider_events:
        if not why.startswith("второй"):
            continue
        # детектор видит двоих у стола — VLM подтверждает, что это посторонний, а не кассир/клиент
        ans = vlm.ask_json(_frames(video, [t, t + 1.0, t + 2.0], duration), OUTSIDER)
        if _yes(ans, "outsider_present"):
            who = str(ans.get("who") or "").strip()
            findings.append(Finding("outsider_in_room", t, f"на {t:.0f}-й секунде во время обслуживания в кассе "
                                    f"находится посторонний ({who})" if who else f"на {t:.0f}-й секунде {why}",
                                    0.6, [t, t + 1.5]))
    for v in scene.visits:
        # Miro: X-17 — сумку приняли сразу, без удостоверения, визит < 10 с; X-16 — сначала удостоверение
        if v.role == "collector" and v.end - v.start < 12:
            findings.append(Finding("collector_no_id_check", v.start,
                                    f"на {v.start:.0f}-й секунде входит инкассатор с сумкой; визит длится "
                                    f"{v.end - v.start:.0f} с, предъявления удостоверения на видео не видно",
                                    0.5, [v.start, (v.start + v.end) / 2]))
    findings += check_food(det, scene.seat)
    progress("vlm_next_client")
    findings += check_next_client(video, scene, vlm, duration)
    progress("vlm_cashier_left")
    findings += check_cashier_left(video, det, find_static(det["frames"]), vlm, duration)
    scan = reuse_scan or []
    if use_scan:
        # общий скан полного кадра на 4B-модели не различает нарушения и норму (см. анализ v1) — по умолчанию выключен
        progress("vlm_scan")
        scan = scan or scan_windows(video, vlm, duration, scan_step)
        findings += rules_from_scan(scan)
    progress("report")
    result = to_api(merge(findings), video, duration, with_images)
    result["debug"] = {"seconds": round(time.time() - t0, 1),
                       "scan": [(round(t, 1), a) for t, a in scan]}
    return result


def main_eval(ids: list[str] | None = None, out: str = "runs/vlm.json", scan_step: float = 3.0,
              reuse: str | None = None, labels_file: str = "data/labels.json"):
    """Прогон по обучающим видео с кэшем детекций — для scripts/evaluate.py."""
    root = Path(__file__).resolve().parents[1]
    from .vlm import VLM
    vlm = VLM()
    labels = json.loads((root / labels_file).read_text())
    out_path = root / out
    preds = json.loads(out_path.read_text()) if out_path.exists() else {}
    old = json.loads((root / reuse).read_text()) if reuse else {}
    for v in labels:
        if ids and v["id"] not in ids:
            continue
        det = json.loads((root / "cache" / "det" / f"{v['id']}.json").read_text())
        scan = [(t, a) for t, a in old[v["id"]]["debug"]["scan"]] if v["id"] in old else None
        res = analyze(root / v["file"], None, vlm, det, root / "cache" / "frames" / v["id"], scan_step, False,
                      reuse_scan=scan)
        preds[v["id"]] = {"verdict": res["verdict"],
                          "violations": [{"type": x["type_code"], "timecode_sec": x["timecode_sec"]}
                                         for x in res["violations"]],
                          "debug": res["debug"]}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(preds, ensure_ascii=False, indent=1))
        print(f"{v['id']}: {res['verdict']} {[(x['type_code'], x['timecode_sec']) for x in res['violations']]} "
              f"({res['debug']['seconds']}s)", flush=True)
