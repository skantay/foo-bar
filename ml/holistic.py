"""«Общий взгляд»: VLM смотрит кадры всего видео с подписанными секундами и каталогом типов нарушений.
Нужен для полноты (FAQ п.16: «пропуск нарушения недопустим») — объединяется по ИЛИ с точными модулями."""
import cv2
import numpy as np

from .rules import TYPES
from .video import read_frame_at

SIGNS = {
    "outsider_in_room": "во время обслуживания в кассу/дверной проём заходит второй посетитель, или кто-то заходит без кассира",
    "door_left_open": "человек вошёл в кассу и не закрыл за собой стеклянную дверь",
    "valuables_left_unattended": "кассир уходит, а на столе остаются деньги, сумка, документы",
    "workstation_unlocked": "кассир уходит, экран ноутбука горит рабочим окном",
    "key_left_in_safe": "кассир уходит, ключ остаётся в замке сейфа",
    "safe_open_during_work": "кассир сидит и работает при открытой дверце сейфа",
    "cash_not_secured_before_next_client": "деньги предыдущего клиента лежат на столе, входит следующий клиент",
    "client_left_before_count": "клиент уходит, а кассир только начинает пересчёт его денег",
    "collector_no_id_check": "инкассатор с сумкой: сумку забирают/отдают сразу, удостоверение не показывают",
    "client_no_id_check": "клиент сразу передаёт деньги, удостоверение личности не показывает",
    "count_without_machine": "кассир пересчитывает купюры руками/веером, без счётной машинки",
    "personal_items": "на кассовом столе личные вещи: сумка, пиджак, смартфон",
    "food_drink": "на рабочем месте кофе, бутылка, еда; кассир пьёт/ест",
    "cash_returned_outside_procedure": "после пересчёта кассир отдаёт деньги обратно клиенту",
}

PROMPT = """Ты проверяешь видео с камеры над кассой банка на нарушения кассовой дисциплины.
Ниже кадры видео по порядку, у каждого подписано время в секундах.
Слева стеклянная стена: люди ЗА стеклом — в соседнем офисе, они не участники.
Правильная работа: клиент входит, закрывает дверь, показывает удостоверение, передаёт деньги, кассир считает
на счётной машинке, убирает деньги в сейф и закрывает его; уходя, кассир убирает всё со стола, закрывает сейф,
забирает ключ, блокирует ноутбук.

Возможные нарушения (код: как выглядит):
{catalog}

Найди ВСЕ нарушения, которые видны на кадрах. Для каждого укажи код, секунду начала и что именно видно.
Если нарушений нет — пустой список.
{{"violations": [{{"type": "код", "t": секунда, "evidence": "что видно"}}]}}"""


def sample_times(duration: float, max_frames: int = 12, step: float = 2.0) -> list[float]:
    n = int(min(max_frames, max(4, duration // step)))
    return [round(float(t), 1) for t in np.linspace(0.5, max(0.6, duration - 0.5), n)]


def holistic_findings(video, vlm, duration: float, side: int = 448):
    from .pipeline import Finding
    times = sample_times(duration)
    frames = []
    for t in times:
        rgb = read_frame_at(video, t)
        h, w = rgb.shape[:2]
        s = side / max(h, w)
        rgb = cv2.resize(rgb, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        cv2.putText(rgb, f"t={t:.0f}s", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 0, 0), 2)
        frames.append(rgb)
    catalog = "\n".join(f"- {c}: {s}" for c, s in SIGNS.items())
    old_side = vlm.max_side
    vlm.max_side = side
    try:
        ans = vlm.ask_json(frames, PROMPT.format(catalog=catalog), max_tokens=500)
    finally:
        vlm.max_side = old_side
    out = []
    for v in ans.get("violations") or []:
        code = str(v.get("type", "")).strip()
        if code not in TYPES:
            continue
        try:
            t = float(v.get("t", 0))
        except (TypeError, ValueError):
            t = 0.0
        ev = str(v.get("evidence") or SIGNS[code]).strip()
        out.append(Finding(code, float(np.clip(t, 0, duration)), f"на {t:.0f}-й секунде: {ev}", 0.4,
                           [t, t + 1.5]))
    return out, ans
