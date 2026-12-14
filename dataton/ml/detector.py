"""Детектор объектов RT-DETRv2 (Apache-2.0, COCO) на MPS/CPU."""
import os
from pathlib import Path

import numpy as np
import torch
from transformers import AutoImageProcessor, RTDetrV2ForObjectDetection

MODEL_NAME = "PekingU/rtdetr_v2_r18vd"
os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parents[1] / "models" / "hf"))

# COCO-классы, которые нужны правилам; остальное (кровать, пульт и т.п.) — шум от ракурса сверху
KEEP = {"person", "handbag", "backpack", "suitcase", "cell phone", "laptop", "cup", "bottle", "book",
        "chair", "diningtable", "keyboard", "tvmonitor", "remote", "sandwich", "donut", "cake", "banana", "apple"}


def pick_device() -> str:
    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


class Detector:
    def __init__(self, threshold: float = 0.25, device: str | None = None):
        self.device = device or pick_device()
        self.proc = AutoImageProcessor.from_pretrained(MODEL_NAME)
        self.model = RTDetrV2ForObjectDetection.from_pretrained(MODEL_NAME).to(self.device).eval()
        self.labels = self.model.config.id2label
        self.threshold = threshold

    @torch.no_grad()
    def __call__(self, images: list[np.ndarray]) -> list[list[dict]]:
        inputs = self.proc(images=images, return_tensors="pt").to(self.device)
        out = self.model(**inputs)
        results = self.proc.post_process_object_detection(
            out, threshold=self.threshold, target_sizes=[im.shape[:2] for im in images])
        batch = []
        for r in results:
            dets = []
            for score, label, box in zip(r["scores"].tolist(), r["labels"].tolist(), r["boxes"].tolist()):
                name = self.labels[label]
                if name in KEEP:
                    dets.append({"cls": name, "score": round(score, 3), "box": [round(x, 1) for x in box]})
            batch.append(dets)
        return batch
