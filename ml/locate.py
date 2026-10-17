"""Поиск крупных объектов сцены по текстовому описанию (Grounding DINO, Apache-2.0): сейф, дверь.
Выполняется один раз на видео — дальше состояние объекта оценивается по увеличенному фрагменту."""
import os
from pathlib import Path

import cv2
import numpy as np
import torch

os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parents[1] / "models" / "hf"))
NAME = "IDEA-Research/grounding-dino-base"


class Locator:
    def __init__(self, device: str = "mps" if torch.backends.mps.is_available() else "cpu"):
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        self.proc = AutoProcessor.from_pretrained(NAME)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(NAME).to(device).eval()
        self.device = device

    @torch.no_grad()
    def boxes(self, rgb: np.ndarray, text: str, thr: float = 0.2) -> list[tuple[list[int], float]]:
        inp = self.proc(images=rgb, text=text, return_tensors="pt").to(self.device)
        out = self.model(**inp)
        r = self.proc.post_process_grounded_object_detection(out, inp.input_ids, threshold=thr, text_threshold=thr,
                                                             target_sizes=[rgb.shape[:2]])[0]
        return [([int(x) for x in b], float(s)) for b, s in zip(r["boxes"].tolist(), r["scores"].tolist())]

    def safe(self, rgb: np.ndarray) -> list[int] | None:
        """Сейф: из кандидатов берём самый «серый металлический» (машинка чёрная, тумбы белые)."""
        cands = self.boxes(rgb, "grey metal safe cabinet.")

        def grey(b):
            x1, y1, x2, y2 = b
            hsv = cv2.cvtColor(rgb[y1:y2, x1:x2], cv2.COLOR_RGB2HSV).reshape(-1, 3)
            return float(np.mean((hsv[:, 1] < 40) & (hsv[:, 2] > 90) & (hsv[:, 2] < 215))) if len(hsv) else 0.0

        return max(cands, key=lambda c: c[1] + grey(c[0]))[0] if cands else None


def zoom(rgb: np.ndarray, box, pad: float = 0.25, scale: float = 3.0) -> np.ndarray:
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    H, W = rgb.shape[:2]
    crop = rgb[max(0, int(y1 - pad * h)):min(H, int(y2 + pad * h)), max(0, int(x1 - pad * w)):min(W, int(x2 + pad * w))]
    return cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
