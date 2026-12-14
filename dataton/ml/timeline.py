"""Таймлайн состояний сцены и ключевые события (вход, выход, уход кассира) из детекций и треков."""
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .scene import Person, assign_roles, inside_tracks, link_tracks
from .tracking import iou, track_people


@dataclass
class Event:
    t: float
    kind: str                 # entry | exit | cashier_leave | cashier_return | crowd
    pid: int | None = None
    info: dict = field(default_factory=dict)


@dataclass
class SceneTimeline:
    times: np.ndarray                 # секунды кадров анализа
    n_inside: np.ndarray              # число людей внутри кассы
    cashier_present: np.ndarray       # bool
    people: list[Person]
    events: list[Event]
    static_objects: list[dict]        # мебель и техника, стоящие на месте (машинка, ноутбук, сейф-«tvmonitor»)
    ref_height: float


def find_static(frames: list[dict], min_share: float = 0.4, min_iou: float = 0.5) -> list[dict]:
    """Объекты, которые есть на одном месте в большой доле кадров, — обстановка, а не вещи людей."""
    clusters: list[dict] = []
    for fr in frames:
        for d in fr["dets"]:
            if d["cls"] == "person" or d["score"] < 0.3:
                continue
            for c in clusters:
                if c["cls"] == d["cls"] and iou(c["box"], d["box"]) >= min_iou:
                    c["n"] += 1
                    break
            else:
                clusters.append({"cls": d["cls"], "box": d["box"], "n": 1})
    return [c for c in clusters if c["n"] >= min_share * len(frames)]


def smooth_bool(x: np.ndarray, k: int) -> np.ndarray:
    """Медианное сглаживание булевого ряда окном k (нечётное)."""
    pad = k // 2
    xp = np.pad(x.astype(float), pad, mode="edge")
    return np.array([np.median(xp[i:i + k]) for i in range(len(x))]) > 0.5


def cashier_seat_times(cashier: Person) -> np.ndarray:
    """Моменты, когда кассир на рабочем месте: центр бокса рядом с её обычной позицией (медиана за видео)."""
    samples = list(cashier.samples())
    boxes = np.array([b for _, b in samples])
    centers = np.stack([(boxes[:, 0] + boxes[:, 2]) / 2, (boxes[:, 1] + boxes[:, 3]) / 2], axis=1)
    seat = np.median(centers, axis=0)
    seat_h = np.median(boxes[:, 3] - boxes[:, 1])
    near = np.linalg.norm(centers - seat, axis=1) < 0.4 * seat_h
    return np.array([t for (t, _), ok in zip(samples, near) if ok])


def build_timeline(det: dict, frame_dir: Path) -> SceneTimeline:
    frames, fps = det["frames"], det["fps"]
    tracks = track_people(frames, fps, frame_loader=lambda i: cv2.imread(str(frame_dir / f"{i:06d}.jpg")))
    kept, ref = inside_tracks(tracks)
    inside = link_tracks(kept)
    static = find_static(frames)
    moving = [{**f, "dets": [d for d in f["dets"]
                             if not any(s["cls"] == d["cls"] and iou(s["box"], d["box"]) > 0.5 for s in static)]}
              for f in frames]
    assign_roles(inside, moving)

    times = np.array([f["t"] for f in frames])
    n_inside = np.array([sum(p.box_at(t) is not None for p in inside) for t in times])
    cashier = next((p for p in inside if p.role == "cashier"), None)
    present = np.array([cashier is not None and cashier.box_at(t) is not None for t in times])
    present = smooth_bool(present, max(3, int(fps)) | 1)

    events: list[Event] = []
    for p in inside:
        if p.role != "cashier" and p.start > 0.5:
            events.append(Event(p.start, "entry", p.pid, {"role": p.role}))
        if p.role != "cashier" and p.end < times[-1] - 0.5:
            events.append(Event(p.end, "exit", p.pid, {"role": p.role}))
    seat_t = cashier_seat_times(cashier) if cashier else np.array([])
    for i in range(1, len(times)):
        if present[i - 1] and not present[i]:
            events.append(Event(times[i], "cashier_leave"))
            # разметка ставит уход на момент, когда кассир встаёт и уходит от стола, а не исчезает за дверью
            before = seat_t[seat_t < times[i]]
            if len(before):
                events.append(Event(float(before[-1]), "cashier_off_seat", info={"gone_at": float(times[i])}))
        if present[i] and not present[i - 1]:
            events.append(Event(times[i], "cashier_return"))
    crowd = smooth_bool(n_inside >= 3, max(5, int(2 * fps)) | 1)
    for i in range(len(times)):
        if crowd[i] and (i == 0 or not crowd[i - 1]):
            events.append(Event(times[i], "crowd"))
    events.sort(key=lambda e: e.t)
    return SceneTimeline(times, n_inside, present, inside, events, static, ref)
