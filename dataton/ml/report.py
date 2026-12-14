"""Слой отчёта: превращает сырые находки ЛЮБОЙ модели в ответ по схеме API жюри.

Вход (контракт, см. docs/contract.md):
    {"verdict": "violation"|"no_violation",
     "violations": [{"type": "<код или название>", "timecode_sec": 12.3, "description": "<что видно>"}]}
Выход: verdict + violations[type, timecode_sec, description, evidence_frames(1–3 JPEG base64)]
       + доп. поля: type_code, rule (документ, пункт, цитата, ссылка adilet), basis_level.

Нормы берутся только из проверенной базы rules.TYPES — модель ссылок не пишет (критерий 4 ТЗ).
"""
import base64
import re
from pathlib import Path

import cv2
import numpy as np

from .rules import TYPES
from .video import read_frame_at, video_info

# Синонимы, чтобы принять тип от любой модели: код, русское название, английские слова
ALIASES = {
    "outsider_in_room": ["посторон", "outsider", "third person", "второй клиент", "unauthorized"],
    "door_left_open": ["двер", "door"],
    "valuables_left_unattended": ["без присмотра", "оставлен", "unattended", "ценност", "left on desk"],
    "workstation_unlocked": ["ноутбук", "компьютер", "экран", "laptop", "screen", "unlocked", "заблокир"],
    "key_left_in_safe": ["ключ", "key"],
    "safe_open_during_work": ["сейф открыт", "открытый сейф", "safe open", "open safe"],
    "cash_not_secured_before_next_client": ["следующ", "next client", "не убраны", "предыдущ"],
    "client_left_before_count": ["ушёл до", "ушел до", "без клиента", "в отсутствие клиента", "left before"],
    "collector_no_id_check": ["инкасс", "collector"],
    "client_no_id_check": ["удостовер", "документ", "id check", "identity", "идентификац"],
    "count_without_machine": ["машинк", "пересчёт", "пересчет", "вручную", "by hand", "counting"],
    "personal_items": ["личн", "сумк", "телефон", "personal", "phone", "bag"],
    "food_drink": ["еда", "напит", "кофе", "чашк", "бутыл", "food", "drink", "cup", "coffee"],
    "cash_returned_outside_procedure": ["возврат", "вернул", "returned"],
}

PRIORITY = ["collector_no_id_check", "cash_not_secured_before_next_client", "client_left_before_count",
            "cash_returned_outside_procedure", "safe_open_during_work", "key_left_in_safe", "workstation_unlocked",
            "outsider_in_room", "door_left_open", "client_no_id_check", "count_without_machine", "food_drink",
            "personal_items", "valuables_left_unattended"]

# В описании от модели не оставляем юридических формулировок — норму подставляем сами
_LEGAL = re.compile(r"(нарушени[еяю]\s*)?(п\.|пункт|постановлен|правил[аео]? №|закон|статья|adilet)[^.;]*[.;]?"
                    r"|\bнарушение\.?\s*$", re.I)


def normalize_type(raw: str) -> str | None:
    s = (raw or "").strip().lower()
    if s in TYPES:
        return s
    for code, meta in TYPES.items():
        if s == meta["title"].lower():
            return code
    # порядок словаря = приоритет: специфичные типы раньше общих («инкассатор» раньше «удостоверения»)
    for code in PRIORITY:
        if any(a in s for a in ALIASES[code]):
            return code
    return None


def clean_description(text: str) -> str:
    text = _LEGAL.sub("", text or "").strip(" ;,.")
    return text[:1].upper() + text[1:] if text else ""


def best_frames(video: Path, t: float, duration: float, n: int = 3, span: float = 1.0) -> list[float]:
    """Кадры-доказательства: сам момент и соседние, с наибольшим движением рядом с моментом —
    так в кадр попадает действие, а не статичная пауза."""
    cands = [float(np.clip(t + d, 0, duration - 0.1)) for d in np.linspace(-span, span, 7)]
    imgs = [cv2.cvtColor(read_frame_at(video, c), cv2.COLOR_RGB2GRAY) for c in cands]
    motion = [0.0] + [float(np.mean(cv2.absdiff(imgs[i], imgs[i - 1]))) for i in range(1, len(imgs))]
    t_main = float(np.clip(t, 0, duration - 0.1))
    extra = [c for _, c in sorted(zip(motion, cands), reverse=True) if abs(c - t_main) > 0.3]
    picked = [t_main] + extra[: n - 1]
    return sorted(set(round(x, 2) for x in picked))


def encode_jpeg(rgb: np.ndarray, quality: int = 85) -> str:
    ok, jpg = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])
    return base64.b64encode(jpg.tobytes()).decode()


def build_report(raw: dict, video: Path, with_images: bool = True, merge_window: float = 5.0) -> dict:
    duration = video_info(video)["duration"]
    items = []
    for v in raw.get("violations") or []:
        code = normalize_type(str(v.get("type", "")))
        t = float(v.get("timecode_sec") or 0.0)
        items.append((code, t, clean_description(str(v.get("description") or ""))))
    # одинаковый тип в пределах окна — одно событие, таймкод самый ранний (начало нарушения)
    items.sort(key=lambda x: (x[0] or "", x[1]))
    merged = []
    for it in items:
        if merged and merged[-1][0] == it[0] and it[1] - merged[-1][1] < merge_window:
            continue
        merged.append(it)
    merged.sort(key=lambda x: x[1])

    violations = []
    for code, t, desc in merged:
        if code is None:
            # тип не из каталога: без выдуманной нормы, явно помечаем для проверки человеком
            meta = {"title": "Иное наблюдаемое отклонение (требует проверки)", "rules": [], "level": "C"}
            norm = "Открытая норма для этого случая не сопоставлена — требуется проверка по внутренним документам банка."
        else:
            meta = TYPES[code]
            r = meta["rules"][0]
            norm = (f"Может указывать на нарушение: {r['doc']}, {r['point']} — «{r['quote']}» ({r['url']})."
                    + (" Квалификация по смыслу нормы." if meta["level"] == "B" else ""))
        what = desc or f"На {t:.0f}-й секунде наблюдается: {meta['title'].lower()}"
        frames = []
        if with_images:
            frames = [{"timestamp_sec": ts, "image_base64": encode_jpeg(read_frame_at(video, ts))}
                      for ts in best_frames(video, t, duration)]
        violations.append({
            "type": meta["title"],
            "timecode_sec": round(t, 1),
            "description": f"{what.rstrip('.')}. {norm}",
            "evidence_frames": frames,
            "type_code": code or "other",
            "basis_level": meta["level"],
            "rule": meta["rules"],
        })
    verdict = "violation" if violations else "no_violation"
    if raw.get("verdict") == "violation" and not violations:
        verdict = "violation"  # модель уверена в нарушении, но не дала деталей — вердикт не теряем
    return {"verdict": verdict, "violations": violations}
