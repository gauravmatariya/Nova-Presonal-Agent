"""Shared local inference for Nova's bundled CLIP text transformer."""
from functools import lru_cache
from pathlib import Path
import os


@lru_cache(maxsize=1)
def text_model():
    from modules.system.local_compute import LocalSession
    from tokenizers import Tokenizer

    folder = Path(os.getenv("NOVA_MODELS", Path(__file__).resolve().parents[3] / "models")) / "clip-vit-base-patch32"
    if not (folder / "text_model_quantized.onnx").is_file() or not (folder / "tokenizer.json").is_file():
        raise FileNotFoundError("Local text transformer assets are unavailable")
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=77)
    session = LocalSession(folder / "text_model_quantized.onnx", "text")
    return session, tokenizer


def embed_text(text):
    """Return a normalized float32 text embedding for cosine similarity."""
    import numpy as np

    session, tokenizer = text_model()
    ids = np.asarray([tokenizer.encode(text).ids], dtype=np.int64)
    vector = session.run(["text_embeds"], {"input_ids": ids})[0][0]
    return vector / max(float(np.linalg.norm(vector)), 1e-8)
