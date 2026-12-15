"""Prototype classification for ambiguous compound commands using the local transformer."""
from functools import lru_cache
import logging
import re

from modules.intelligence.local_text_encoder import embed_text

# Examples express the object of a command as well as its action.
_EXAMPLES = {
    "CODE": ("edit the web page layout and colors", "landing page redesign karo", "fix javascript functions"),
    "FILE": ("rename a document on the desktop", "report ki copy bana do", "move this pdf to downloads"),
    "APP": ("launch a desktop application", "spotify chalao", "open firefox browser"),
    "DATA": ("sort the rows of the sales table", "sales sheet ke column sort karo", "calculate totals from sales records"),
    "SYSTEM": ("change the laptop brightness", "display ki roshni kam karo", "check the laptop charge"),
    "RESEARCH": ("compare prices and summarize results", "history samjhao", "look up recent news"),
    "GENERAL": ("continue what we were doing", "iske baare mein", "keep it just like before"),
}


@lru_cache(maxsize=1)
def _prototypes():
    import numpy as np

    vectors = []
    for examples in _EXAMPLES.values():
        prototype = np.mean([embed_text(example) for example in examples], axis=0)
        vectors.append(prototype)
    vectors = np.stack(vectors)
    center = vectors.mean(axis=0)
    vectors -= center
    return center, vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-8)


def infer_domain(text):
    """Return a task-family hint or abstain. This never supplies commands or arguments."""
    if len(text.split()) < 2 or not re.search(r'[\w]', text):
        return "GENERAL"
    try:
        import numpy as np

        center, prototypes = _prototypes()
        vector = embed_text(text) - center
        scores = prototypes @ (vector / max(float(np.linalg.norm(vector)), 1e-8))
        runner_up, best = scores.argsort()[-2:]
        if scores[best] >= 0.28 and scores[best] - scores[runner_up] >= 0.10:
            return tuple(_EXAMPLES)[best]
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        logging.getLogger(__name__).debug("Local intent model unavailable: %s", type(exc).__name__)
    return "GENERAL"
