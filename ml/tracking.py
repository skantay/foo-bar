"""Трекинг людей по кэшированным детекциям: IoU + сходство цвета одежды (без лиц)."""
from dataclasses import dataclass, field
from typing import Callable

import cv2
import numpy as np


@dataclass
class Track:
    tid: int
    t: list[float] = field(default_factory=list)
    boxes: list[list[float]] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    hist: np.ndarray | None = None  # скользящая гистограмма цвета одежды

    @property
    def start(self) -> float:
        return self.t[0]

    @property
    def end(self) -> float:
        return self.t[-1]

    @property
    def duration(self) -> float:
        return self.end - self.start

    def arr(self) -> np.ndarray:
        return np.asarray(self.boxes)

    def foot(self) -> np.ndarray:
        """Нижняя середина бокса — точка контакта с полом (или стулом), N x 2."""
        b = self.arr()
        return np.stack([(b[:, 0] + b[:, 2]) / 2, b[:, 3]], axis=1)

    def box_at(self, t: float) -> list[float] | None:
        if not self.t or t < self.start - 0.3 or t > self.end + 0.3:
            return None
        return self.boxes[int(np.argmin(np.abs(np.asarray(self.t) - t)))]


def iou(a, b) -> float:
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def nms(dets: list[dict], thr: float = 0.6) -> list[dict]:
    keep = []
    for d in sorted(dets, key=lambda d: -d["score"]):
        if all(iou(d["box"], k["box"]) < thr for k in keep):
            keep.append(d)
    return keep


def clothes_hist(bgr: np.ndarray, box: list[float]) -> np.ndarray | None:
    """HS-гистограмма центральной части торса: устойчива к позе, лицо не используется."""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    crop = bgr[int(y1 + 0.25 * h):int(y1 + 0.65 * h), int(x1 + 0.2 * w):int(x2 - 0.2 * w)]
    if crop.size < 30:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256])
    return cv2.normalize(hist, hist).flatten()


def hist_dist(a: np.ndarray | None, b: np.ndarray | None) -> float:
    if a is None or b is None:
        return 0.0
    return float(cv2.compareHist(a.astype(np.float32), b.astype(np.float32), cv2.HISTCMP_BHATTACHARYYA))


def track_people(frames: list[dict], fps: float, min_score: float = 0.35, min_duration: float = 1.0,
                 max_gap: float = 2.0, min_iou: float = 0.2, min_height: float = 0.06,
                 frame_loader: Callable[[int], np.ndarray] | None = None, max_app_dist: float = 0.5,
                 image_height: float = 848.0) -> list[Track]:
    """Жадный IoU-трекер: людей в кадре мало и они медленные, ByteTrack избыточен.
    Трек живёт max_gap секунд без детекций, чтобы переживать пропуски детектора.
    С frame_loader дополнительно сверяется цвет одежды, чтобы не склеивать разных людей у двери."""
    tracks: list[Track] = []
    next_id = 1
    for fr in frames:
        people = nms([d for d in fr["dets"] if d["cls"] == "person" and d["score"] >= min_score
                      and d["box"][3] - d["box"][1] >= min_height * image_height])
        hists = [None] * len(people)
        if frame_loader is not None and people:
            img = frame_loader(fr["i"])
            hists = [clothes_hist(img, d["box"]) for d in people]
        alive = [tr for tr in tracks if fr["t"] - tr.end <= max_gap]
        pairs = sorted(((iou(tr.boxes[-1], d["box"]), ti, di) for ti, tr in enumerate(alive)
                        for di, d in enumerate(people)), reverse=True)
        used_t, used_d = set(), set()
        for score, ti, di in pairs:
            if score < min_iou or ti in used_t or di in used_d:
                continue
            if hist_dist(alive[ti].hist, hists[di]) > max_app_dist:
                continue
            used_t.add(ti)
            used_d.add(di)
            tr, d = alive[ti], people[di]
            tr.t.append(fr["t"])
            tr.boxes.append(d["box"])
            tr.scores.append(d["score"])
            if hists[di] is not None:
                tr.hist = hists[di] if tr.hist is None else 0.8 * tr.hist + 0.2 * hists[di]
        for di, d in enumerate(people):
            if di not in used_d:
                tracks.append(Track(next_id, [fr["t"]], [d["box"]], [d["score"]], hists[di]))
                next_id += 1
    return [tr for tr in tracks if tr.duration >= min_duration]


def seated_box(track) -> np.ndarray:
    """Рабочее место = сидячее положение кассира: медиана её боксов из нижней части распределения роста
    (стоя у сейфа или в проходе она выше — эти кадры размывали бы место)."""
    boxes = track.arr()
    hs = boxes[:, 3] - boxes[:, 1]
    return np.median(boxes[hs <= np.percentile(hs, 60)], axis=0)
