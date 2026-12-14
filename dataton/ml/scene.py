"""Сцена: кто внутри кассы, склейка кусков треков в людей, роли (кассир / клиент / инкассатор / посторонний).

Всё считается относительно размеров людей в самом видео, без пиксельных зон —
так логика переносится на другую расстановку мебели и другой ракурс камеры.
"""
from dataclasses import dataclass, field

import numpy as np

from .tracking import Track, hist_dist


@dataclass
class Person:
    pid: int
    parts: list[Track] = field(default_factory=list)
    role: str = "unknown"
    carries_bag: bool = False

    @property
    def start(self) -> float:
        return min(p.start for p in self.parts)

    @property
    def end(self) -> float:
        return max(p.end for p in self.parts)

    @property
    def visible_time(self) -> float:
        return sum(p.duration for p in self.parts)

    def box_at(self, t: float) -> list[float] | None:
        for p in self.parts:
            b = p.box_at(t)
            if b is not None:
                return b
        return None

    def samples(self):
        for p in self.parts:
            yield from zip(p.t, p.boxes)


def _height(b) -> float:
    return b[3] - b[1]


def _center(b) -> np.ndarray:
    return np.array([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2])


def link_tracks(tracks: list[Track], max_gap: float = 2.0, max_jump: float = 0.9,
                max_app: float = 0.6) -> list[Person]:
    """Склеивает куски треков одного человека: конец одного рядом по времени и месту с началом другого."""
    order = sorted(tracks, key=lambda t: t.start)
    people: list[Person] = []
    for tr in order:
        best, best_cost = None, None
        for person in people:
            last = max(person.parts, key=lambda p: p.end)
            gap = tr.start - last.end
            if gap < -0.3 or gap > max_gap:
                continue
            ref_h = max(_height(last.boxes[-1]), _height(tr.boxes[0]))
            jump = np.linalg.norm(_center(last.boxes[-1]) - _center(tr.boxes[0])) / ref_h
            app = hist_dist(last.hist, tr.hist)
            if jump > max_jump or app > max_app:
                continue
            cost = jump + app + 0.2 * gap
            if best_cost is None or cost < best_cost:
                best, best_cost = person, cost
        if best is None:
            people.append(Person(len(people) + 1, [tr]))
        else:
            best.parts.append(tr)
    return people


def inside_tracks(tracks: list[Track], min_ratio: float = 0.55) -> tuple[list[Track], float]:
    """Внутри кассы — куски треков, у которых медианный рост ≥ min_ratio от «эталонного» человека
    (90-й перцентиль роста в видео, обычно кассир у камеры). Люди за стеклом заметно мельче,
    а сидящий за столом клиент частично закрыт столом, но всё равно крупнее.
    Считается по куску, а не по склеенному человеку: дверь в стеклянной стене, и входящий
    проходит «сквозь» людей за стеклом — склейка до фильтра их бы перепутала."""
    heights = [_height(b) for tr in tracks for b in tr.boxes]
    if not heights:
        return [], 0.0
    ref = float(np.percentile(heights, 90))
    return [tr for tr in tracks if np.median([_height(b) for b in tr.boxes]) >= min_ratio * ref], ref


def assign_roles(people: list[Person], frames: list[dict]) -> None:
    """Кассир — дольше всех присутствует; инкассатор — входит с сумкой и уходит быстро;
    клиент — остальные; посторонним человек становится по ситуации (это решают правила)."""
    if not people:
        return
    cashier = max(people, key=lambda p: (p.visible_time, -p.start))
    cashier.role = "cashier"
    bag_cls = {"handbag", "backpack", "suitcase"}
    by_t = {round(f["t"], 2): f["dets"] for f in frames}
    for p in people:
        if p is cashier:
            continue
        hits = 0
        for t, b in list(p.samples())[: max(5, len(list(p.samples())) // 3)]:
            for d in by_t.get(round(t, 2), []):
                if d["cls"] in bag_cls and d["score"] > 0.3 and _overlap(d["box"], b) > 0.5:
                    hits += 1
                    break
        p.carries_bag = hits >= 2
        p.role = "collector" if p.carries_bag and p.visible_time < 30 else "client"


def _overlap(inner, outer) -> float:
    """Доля площади inner, лежащая внутри outer."""
    x1, y1 = max(inner[0], outer[0]), max(inner[1], outer[1])
    x2, y2 = min(inner[2], outer[2]), min(inner[3], outer[3])
    area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    return max(0.0, x2 - x1) * max(0.0, y2 - y1) / area if area > 0 else 0.0
