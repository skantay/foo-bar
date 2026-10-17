"""Чтение видео с прореживанием до заданного fps и точными таймкодами."""
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass
class Frame:
    index: int        # номер кадра в исходном видео
    t: float          # секунды от начала
    rgb: np.ndarray   # H x W x 3, uint8


def video_info(path: str | Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    info = {"fps": cap.get(cv2.CAP_PROP_FPS), "frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
            "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}
    cap.release()
    info["duration"] = info["frames"] / info["fps"] if info["fps"] else 0.0
    return info


def iter_frames(path: str | Path, target_fps: float = 5.0):
    """Отдаёт кадры с шагом ~1/target_fps. OpenCV сам применяет поворот из метаданных .mov."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise IOError(f"не удалось открыть {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, round(fps / target_fps))
    index = 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if index % step == 0:
            ok, bgr = cap.retrieve()
            if ok:
                yield Frame(index, index / fps, cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        index += 1
    cap.release()


def read_frame_at(path: str | Path, t: float) -> np.ndarray:
    """Точный кадр на секунде t (для кадров-доказательств)."""
    cap = cv2.VideoCapture(str(path))
    # у конца файла заявленная длительность бывает больше реальной — отступаем назад
    for back in (0.0, 0.2, 0.5, 1.0, 2.0):
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t - back) * 1000)
        ok, bgr = cap.read()
        if ok:
            cap.release()
            return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    cap.release()
    raise IOError(f"нет кадра {t:.2f}s в {path}")
