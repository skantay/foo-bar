"""Тестер API так, как его будет проверять жюри (ТЗ, раздел 10 + FAQ).

  python scripts/api_tester.py --url https://team.example.kz --key SECRET open/videos/Х-20.mov open/videos/X-1.mov
  python scripts/api_tester.py --url http://localhost:8000 --key SECRET --concurrent 5 open/videos/*.mov

Проверяет: ключ X-API-Key (без ключа/с чужим — отказ), POST /api/v1/analyze -> job_id,
GET /api/v1/jobs/{id} со статусами processing/done/failed, точную схему результата, JPEG в base64,
таймкоды внутри длины видео, лимит 5 минут (в т.ч. при одновременной отправке), и — если есть
data/labels.json — совпадение вердикта с разметкой.
Зависимости: requests, opencv-python-headless, numpy.
"""
import argparse
import base64
import binascii
import concurrent.futures as cf
import json
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import requests

LIMIT = 300.0  # 5 минут на видео (FAQ п.14)
ROOT = Path(__file__).resolve().parents[1]


class Report:
    def __init__(self):
        self.items: list[tuple[str, str, str]] = []  # (уровень, где, что)

    def fail(self, where, msg):
        self.items.append(("FAIL", where, msg))

    def warn(self, where, msg):
        self.items.append(("WARN", where, msg))

    def ok(self, where, msg):
        self.items.append(("OK", where, msg))


def video_duration(path: Path) -> float:
    cap = cv2.VideoCapture(str(path))
    fps, n = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT)
    cap.release()
    return n / fps if fps else 0.0


def label_for(path: Path) -> dict | None:
    lab = ROOT / "data" / "labels.json"
    if not lab.exists():
        return None
    m = re.search(r"(\d+)", path.stem)
    if not m:
        return None
    vid = f"X-{m.group(1)}"
    for v in json.loads(lab.read_text()):
        if v["id"] == vid or vid in v.get("aliases", []):
            return v
    return None


def check_auth(base: str, key: str, sample: Path, r: Report):
    url = f"{base}/api/v1/analyze"
    for name, headers in (("без ключа", {}), ("с неверным ключом", {"X-API-Key": key + "_wrong"})):
        try:
            with sample.open("rb") as fh:
                resp = requests.post(url, headers=headers, files={"file": (sample.name, fh, "video/quicktime")},
                                     timeout=120)
            if resp.status_code in (401, 403):
                r.ok("auth", f"POST {name}: отказ {resp.status_code}")
            else:
                r.fail("auth", f"POST {name}: ожидали 401/403, получили {resp.status_code} — ТЗ: «запросы без верного "
                               f"ключа сервис отклоняет»")
        except requests.RequestException as e:
            r.fail("auth", f"POST {name}: ошибка соединения {e}")
    try:
        resp = requests.get(f"{base}/api/v1/jobs/nonexistent-job-id", timeout=30)
        r.ok("auth", f"GET без ключа: {resp.status_code}") if resp.status_code in (401, 403) else \
            r.warn("auth", f"GET без ключа вернул {resp.status_code} (лучше 401/403)")
        resp = requests.get(f"{base}/api/v1/jobs/nonexistent-job-id", headers={"X-API-Key": key}, timeout=30)
        r.ok("api", f"GET несуществующей задачи: {resp.status_code}") if resp.status_code == 404 else \
            r.warn("api", f"GET несуществующей задачи вернул {resp.status_code} (ожидали 404)")
    except requests.RequestException as e:
        r.fail("auth", f"GET: ошибка соединения {e}")


def validate_result(data: dict, job_id: str, duration: float, where: str, r: Report):
    if data.get("job_id") != job_id:
        r.fail(where, f"job_id в ответе {data.get('job_id')!r} != {job_id!r}")
    if data.get("status") != "done":
        r.fail(where, f"status={data.get('status')!r}, ожидали 'done'")
    verdict = data.get("verdict")
    if verdict not in ("violation", "no_violation"):
        r.fail(where, f"verdict={verdict!r}: допустимо только 'violation' или 'no_violation'")
    viols = data.get("violations")
    if not isinstance(viols, list):
        r.fail(where, "violations отсутствует или не список")
        return
    if verdict == "no_violation" and viols:
        r.fail(where, "verdict=no_violation, но violations не пустой (ТЗ: «пустой, если нарушений нет»)")
    if verdict == "violation" and not viols:
        r.fail(where, "verdict=violation, но violations пустой — нет типа/таймкода/кадров")
    for k, v in enumerate(viols):
        w = f"{where} violations[{k}]"
        if not isinstance(v.get("type"), str) or not v["type"].strip():
            r.fail(w, "type пустой или не строка")
        t = v.get("timecode_sec")
        if not isinstance(t, (int, float)) or isinstance(t, bool):
            r.fail(w, f"timecode_sec={t!r} не число")
        elif not (0 <= t <= duration + 0.5):
            r.fail(w, f"timecode_sec={t} вне длины видео {duration:.1f}s")
        if not isinstance(v.get("description"), str) or len(v["description"].strip()) < 10:
            r.fail(w, "description пустой/слишком короткий (нужно: что видно и почему это может быть нарушением)")
        frames = v.get("evidence_frames")
        if not isinstance(frames, list) or not 1 <= len(frames) <= 3:
            r.fail(w, f"evidence_frames: нужно 1–3 кадра, получено {len(frames) if isinstance(frames, list) else frames!r}")
            continue
        for j, fr in enumerate(frames):
            wf = f"{w}.evidence_frames[{j}]"
            ts = fr.get("timestamp_sec")
            if not isinstance(ts, (int, float)) or not (0 <= ts <= duration + 0.5):
                r.fail(wf, f"timestamp_sec={ts!r} не число или вне видео")
            b64 = fr.get("image_base64")
            if not isinstance(b64, str):
                r.fail(wf, "image_base64 не строка")
                continue
            if b64.startswith("data:"):
                r.warn(wf, "image_base64 с префиксом data:...; в примере ТЗ — чистый base64 ('/9j/...')")
                b64 = b64.split(",", 1)[-1]
            try:
                raw = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                r.fail(wf, "image_base64 не декодируется как base64")
                continue
            if raw[:2] != b"\xff\xd8":
                r.fail(wf, "это не JPEG (ТЗ: «кадры в формате JPEG»)")
            img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                r.fail(wf, "JPEG не открывается")
            elif min(img.shape[:2]) < 120:
                r.warn(wf, f"кадр очень маленький {img.shape[1]}x{img.shape[0]} — проверяющему будет плохо видно")


def run_one(base: str, key: str, path: Path, poll: float, r: Report) -> dict:
    where = path.name
    duration = video_duration(path)
    t0 = time.time()
    try:
        with path.open("rb") as fh:
            resp = requests.post(f"{base}/api/v1/analyze", headers={"X-API-Key": key},
                                 files={"file": (path.name, fh, "video/quicktime")}, timeout=LIMIT)
    except requests.RequestException as e:
        r.fail(where, f"POST не прошёл: {e}")
        return {"video": where, "ok": False}
    upload = time.time() - t0
    if resp.status_code not in (200, 201, 202):
        r.fail(where, f"POST вернул {resp.status_code}: {resp.text[:200]}")
        return {"video": where, "ok": False}
    try:
        job_id = resp.json().get("job_id")
    except ValueError:
        r.fail(where, f"POST вернул не JSON: {resp.text[:200]}")
        return {"video": where, "ok": False}
    if not job_id:
        r.fail(where, f"в ответе POST нет job_id: {resp.text[:200]}")
        return {"video": where, "ok": False}
    statuses, data = [], {}
    while time.time() - t0 < LIMIT + 10:
        try:
            g = requests.get(f"{base}/api/v1/jobs/{job_id}", headers={"X-API-Key": key}, timeout=30)
            data = g.json()
        except (requests.RequestException, ValueError) as e:
            r.warn(where, f"GET статуса упал: {e}")
            time.sleep(poll)
            continue
        st = data.get("status")
        if not statuses or statuses[-1] != st:
            statuses.append(st)
        if st not in ("processing", "done", "failed"):
            r.fail(where, f"недопустимый status={st!r} (ТЗ: processing, done, failed)")
        if st in ("done", "failed"):
            break
        time.sleep(poll)
    elapsed = time.time() - t0
    res = {"video": where, "job_id": job_id, "seconds": round(elapsed, 1), "upload_s": round(upload, 1),
           "statuses": statuses, "verdict": data.get("verdict"),
           "violations": [(v.get("type"), v.get("timecode_sec")) for v in data.get("violations") or []]}
    if data.get("status") == "failed":
        r.fail(where, f"обработка завершилась failed за {elapsed:.0f}s")
        return {**res, "ok": False}
    if data.get("status") != "done":
        r.fail(where, f"не успел за {LIMIT:.0f}s (FAQ: видео засчитывается как необработанное)")
        return {**res, "ok": False}
    if elapsed > LIMIT:
        r.fail(where, f"результат за {elapsed:.0f}s > {LIMIT:.0f}s")
    elif elapsed > 0.8 * LIMIT:
        r.warn(where, f"результат за {elapsed:.0f}s — близко к лимиту 5 минут")
    validate_result(data, job_id, duration, where, r)
    lab = label_for(path)
    if lab:
        res["gt"] = lab["verdict"]
        res["gt_events"] = [(e["type"], e["t"]) for e in lab["events"]]
    return {**res, "ok": True}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--url", required=True, help="базовый адрес сервиса, без /api/v1")
    ap.add_argument("--key", required=True, help="API-ключ для жюри")
    ap.add_argument("--concurrent", type=int, default=1, help="сколько видео отправлять одновременно")
    ap.add_argument("--poll", type=float, default=3.0)
    ap.add_argument("--skip-auth", action="store_true")
    ap.add_argument("--out", default="runs/api_test.json")
    a = ap.parse_args()
    base = a.url.rstrip("/")
    videos = [Path(v) for v in a.videos]
    r = Report()
    if not a.skip_auth:
        print("== проверка ключа и маршрутов")
        check_auth(base, a.key, videos[0], r)
    print(f"== отправка {len(videos)} видео, одновременно {a.concurrent}")
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=a.concurrent) as ex:
        results = list(ex.map(lambda p: run_one(base, a.key, p, a.poll, r), videos))
    total = time.time() - t0

    print(f"\n{'видео':22} {'сек':>6} {'статусы':28} {'вердикт':14} {'разметка':14} нарушения")
    for x in results:
        gt = x.get("gt", "")
        mark = "" if not gt or not x.get("verdict") else ("✓" if gt == x["verdict"] else "✗")
        print(f"{x['video'][:22]:22} {x.get('seconds', '-'):>6} {'→'.join(map(str, x.get('statuses', [])))[:28]:28} "
              f"{str(x.get('verdict')):14} {gt:12}{mark:2} {x.get('violations', '')}")
    fails = [i for i in r.items if i[0] == "FAIL"]
    warns = [i for i in r.items if i[0] == "WARN"]
    print("\n== проблемы")
    for lvl, where, msg in fails + warns:
        print(f"[{lvl}] {where}: {msg}")
    labeled = [x for x in results if x.get("gt") and x.get("verdict")]
    if labeled:
        acc = sum(x["gt"] == x["verdict"] for x in labeled) / len(labeled)
        print(f"\nвердикт совпал с разметкой: {acc:.0%} ({len(labeled)} видео)")
    print(f"\nвсего {total:.0f}s; FAIL: {len(fails)}, WARN: {len(warns)} -> {'ГОТОВО К ЖЮРИ' if not fails else 'ЕСТЬ БЛОКЕРЫ'}")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"results": results, "issues": r.items}, ensure_ascii=False, indent=1))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
