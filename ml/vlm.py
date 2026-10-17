"""Локальная VLM (Qwen3-VL, Apache-2.0) через MLX на Apple Silicon. Никаких облачных вызовов."""
import json
import os
import re
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HOME", str(ROOT / "models" / "hf"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # после загрузки весов интернет не нужен

MODEL_ID = os.environ.get("VLM_MODEL", "mlx-community/Qwen3-VL-4B-Instruct-4bit")


class VLM:
    def __init__(self, model_id: str = MODEL_ID, max_side: int = 640):
        from mlx_vlm import load
        from mlx_vlm.utils import load_config

        local = ROOT / "models" / model_id.split("/")[-1]
        path = str(local) if local.exists() else model_id
        self.model, self.processor = load(path)
        self.config = load_config(path)
        self.max_side = max_side
        self._tmp = Path(tempfile.mkdtemp(prefix="vlm_"))

    def _save(self, images: list[np.ndarray]) -> list[str]:
        paths = []
        for k, rgb in enumerate(images):
            h, w = rgb.shape[:2]
            s = self.max_side / max(h, w)
            if s < 1:
                rgb = cv2.resize(rgb, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
            p = self._tmp / f"{k}.jpg"
            cv2.imwrite(str(p), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
            paths.append(str(p))
        return paths

    def ask(self, images: list[np.ndarray], prompt: str, max_tokens: int = 300) -> str:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template

        formatted = apply_chat_template(self.processor, self.config, prompt, num_images=len(images))
        res = generate(self.model, self.processor, formatted, self._save(images), max_tokens=max_tokens,
                       temperature=0.0, verbose=False)
        return getattr(res, "text", res)

    def ask_json(self, images: list[np.ndarray], prompt: str, max_tokens: int = 300) -> dict:
        text = self.ask(images, prompt + "\nОтветь только JSON-объектом без пояснений.", max_tokens)
        return parse_json(text)


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"_raw": text}
    try:
        return json.loads(m.group())
    except json.JSONDecodeError:
        return {"_raw": text}
