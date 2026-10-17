"""Роли и сессии обслуживания по детекциям.

Кассир — тот, кто дольше всех занимает рабочее место (стул за столом).
Посетитель — человек у стола, не на месте кассира. Роль посетителя:
  инкассатор — пришёл с сумкой; клиент — обслуживается один; посторонний — зашёл, когда у стола уже
  есть посетитель или когда кассира нет на месте.
Всё в координатах самого видео (стол и место кассира находятся автоматически), без ручных зон.
"""
from dataclasses import dataclass, field
from pathlib import Path

import cv2

import numpy as np

from .timeline import find_static
from .tracking import clothes_hist, hist_dist, iou, track_people

BAGS = {"handbag", "backpack", "suitcase"}


@dataclass
class Visit:
    start: float
    end: float
    role: str = "client"
    with_bag: bool = False
    peak_visitors: int = 1


@dataclass
class Scene:
    times: np.ndarray
    seat: np.ndarray                    # бокс рабочего места кассира
    desk: np.ndarray | None             # бокс стола
    cashier_at_seat: np.ndarray         # bool по кадрам
    visitors: np.ndarray                # число посетителей у стола по кадрам
    visits: list[Visit] = field(default_factory=list)
    outsider_events: list[tuple[float, str]] = field(default_factory=list)


def _overlap(inner, outer) -> float:
    x1, y1 = max(inner[0], outer[0]), max(inner[1], outer[1])
    x2, y2 = min(inner[2], outer[2]), min(inner[3], outer[3])
    area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    return max(0.0, x2 - x1) * max(0.0, y2 - y1) / area if area > 0 else 0.0


def _runs(mask: np.ndarray, times: np.ndarray, min_len: float) -> list[tuple[float, float]]:
    out, i = [], 0
    while i < len(mask):
        if mask[i]:
            j = i
            while j < len(mask) and mask[j]:
                j += 1
            if times[j - 1] - times[i] >= min_len:
                out.append((float(times[i]), float(times[j - 1])))
            i = j
        else:
            i += 1
    return out


def _smooth(x: np.ndarray, k: int) -> np.ndarray:
    pad = k // 2
    xp = np.pad(x.astype(float), pad, mode="edge")
    return np.array([np.median(xp[i:i + k]) for i in range(len(x))])


def build_scene(det: dict, frame_dir: Path | None = None) -> Scene:
    frames, fps = det["frames"], det["fps"]
    times = np.array([f["t"] for f in frames])
    tracks = track_people(frames, fps)
    cashier = max(tracks, key=lambda t: t.duration)
    seat = np.median(cashier.arr(), axis=0)
    seat_h = seat[3] - seat[1]
    static = find_static(frames)
    tables = [s for s in static if s["cls"] == "diningtable"]
    # стол кассира — ближайший к её месту (на переднем плане бывает большой посторонний стол)
    sc_ = np.array([(seat[0] + seat[2]) / 2, (seat[1] + seat[3]) / 2])

    def dist(tb):
        b = tb["box"]
        cx, cy = min(max(sc_[0], b[0]), b[2]), min(max(sc_[1], b[1]), b[3])
        return np.hypot(sc_[0] - cx, sc_[1] - cy) - 0.001 * tb["n"]

    desk = np.array(min(tables, key=dist)["box"]) if tables else None
    if desk is None:  # запасной вариант: зона вокруг места кассира
        desk = np.array([seat[0] - seat_h, seat[1], seat[2] + seat_h, seat[3] + 0.3 * seat_h])
    # зона посетителей — относительно места кассира (стол детектор находит не всегда):
    # по горизонтали ±1.6 роста, ноги не выше верхнего края места кассира (люди за стеклом «стоят» выше)
    zone = np.array([seat[0] - 1.6 * seat_h, seat[1] - 0.35 * seat_h, seat[2] + 1.6 * seat_h, seat[3] + 1.0 * seat_h])
    # машинку детектор называет то handbag, то suitcase, то backpack — неподвижность проверяем по всем «сумкам» вместе
    bag_static = find_static([{**f, "dets": [{**d, "cls": "bag"} for d in f["dets"] if d["cls"] in BAGS]}
                              for f in frames], min_share=0.2)

    # «образец» одежды кассира — по кадрам самого длинного трека (лица не используются)
    def img(i):
        return cv2.imread(str(frame_dir / f"{i:06d}.jpg")) if frame_dir else None

    idx_by_t = {f["t"]: f["i"] for f in frames}
    cashier_hist = None
    if frame_dir:
        hs = [clothes_hist(img(idx_by_t[t]), b) for t, b in list(zip(cashier.t, cashier.boxes))[::10]]
        hs = [h for h in hs if h is not None]
        cashier_hist = np.median(hs, axis=0) if hs else None

    at_seat, n_vis, bag_near, max_h = [], [], [], []
    for f in frames:
        people = [d for d in f["dets"] if d["cls"] == "person" and d["score"] > 0.35]
        on_seat = [p for p in people if iou(p["box"], seat) > 0.25]
        at_seat.append(bool(on_seat))
        vis = []
        frame_img = None
        for p in people:
            b = p["box"]
            if p in on_seat or (b[3] - b[1]) < 0.5 * seat_h:  # мелкие — за стеклом
                continue
            foot = ((b[0] + b[2]) / 2, b[3])
            if not (zone[0] <= foot[0] <= zone[2] and zone[1] <= foot[1] <= zone[3]):
                continue
            if cashier_hist is not None:  # кассир встала со стула — это не посетитель
                frame_img = frame_img if frame_img is not None else img(f["i"])
                if hist_dist(cashier_hist, clothes_hist(frame_img, b)) < 0.35:
                    continue
            vis.append(b)
        n_vis.append(len(vis))
        max_h.append(max([(b[3] - b[1]) / seat_h for b in vis] + [0.0]))
        moving_bags = [d["box"] for d in f["dets"] if d["cls"] in BAGS and d["score"] > 0.3
                       and not any(iou(s["box"], d["box"]) > 0.3 for s in bag_static + static)]
        bag_near.append(any(_overlap(bg, v) > 0.4 for bg in moving_bags for v in vis))

    k = max(3, int(fps)) | 1
    at_seat = _smooth(np.array(at_seat), k) > 0.5
    visitors = np.round(_smooth(np.array(n_vis), k)).astype(int)
    bag_near = np.array(bag_near)
    scene = Scene(times, seat, desk, at_seat, visitors)

    max_h = np.array(max_h)
    for s, e in _runs(visitors >= 1, times, 1.0):
        m = (times >= s) & (times <= e)
        # настоящий посетитель хоть раз «крупный» (входит в полный рост); люди за стеклом всегда мелкие
        if max_h[m].max() < 0.85:
            visitors[m] = 0
            continue
        with_bag = bag_near[m].sum() >= 2
        scene.visits.append(Visit(s, e, "collector" if with_bag else "client", with_bag, int(visitors[m].max())))
    # посторонний: второй человек у стола во время обслуживания
    for s, e in _runs(visitors >= 2, times, 1.5):
        scene.outsider_events.append((s, "второй посетитель у стола во время обслуживания"))
    # посторонний: посетитель у стола, а кассира нет на месте
    for s, e in _runs((visitors >= 1) & ~at_seat, times, 2.0):
        if s > times[0] + 0.5:
            scene.outsider_events.append((s, "посетитель у стола, кассира нет на рабочем месте"))
    return scene
