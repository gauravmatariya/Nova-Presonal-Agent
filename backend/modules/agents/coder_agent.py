"""
NOVA Coder Agent -- Sub-Agent 10 (Step 7)
===============================================================
Gives Nova the ability to write Python code and execute it
locally, then analyze the stdout/stderr output and speak
a professional Hinglish result summary.

Core Tool:
  execute_python_code(code_string, context_hint)
    -> saves to temp file -> subprocess.run() -> captures
       stdout + stderr -> returns structured result dict

Router Entry Point:
  handle(user_command) -- extracts/generates code, runs it

Design:
  All code runs in an ISOLATED temp file -- never pollutes main env.
  Timeout: 30s default (configurable).
  Stderr is captured and reported back so Nova knows about failures.
  Does NOT touch voice_engine, ElevenLabs, STT, or any existing agent.
"""

import os
import re
import sys
import uuid
import time
import logging
import tempfile
import subprocess
from pathlib import Path
from typing import Optional

logger = logging.getLogger("nova.coder_agent")

# ── Config ──────────────────────────────────────────────────────────
EXEC_TIMEOUT_SEC  = 30          # Max execution time before kill
MAX_OUTPUT_CHARS  = 4000        # Truncate very long outputs
TEMP_DIR          = tempfile.gettempdir()
PYTHON_EXEC       = sys.executable  # Always use same Python as Nova


# ── Singleton ────────────────────────────────────────────────────────
_instance = None

def get_coder_agent():
    global _instance
    if _instance is None:
        _instance = CoderAgent()
    return _instance


def execute_python_code(code_string: str, timeout: int = EXEC_TIMEOUT_SEC) -> dict:
    """
    Save code_string to a temp file and execute it.
    Returns:
      {success, stdout, stderr, returncode, exec_time_ms, temp_file}
    """
    temp_name = f"nova_exec_{uuid.uuid4().hex[:8]}.py"
    temp_path = Path(TEMP_DIR) / temp_name

    try:
        temp_path.write_text(code_string, encoding="utf-8")
        logger.info(f"[CODER] Executing: {temp_path} ({len(code_string)} chars)")

        t0 = time.perf_counter()
        result = subprocess.run(
            [PYTHON_EXEC, str(temp_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=TEMP_DIR,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000)

        stdout = result.stdout.strip()[:MAX_OUTPUT_CHARS]
        stderr = result.stderr.strip()[:MAX_OUTPUT_CHARS]
        success = (result.returncode == 0)

        logger.info(f"[CODER] Done: returncode={result.returncode} time={elapsed_ms}ms")
        if stderr:
            logger.warning(f"[CODER] stderr: {stderr[:200]}")

        return {
            "success":      success,
            "stdout":       stdout,
            "stderr":       stderr,
            "returncode":   result.returncode,
            "exec_time_ms": elapsed_ms,
            "temp_file":    str(temp_path),
            "code_length":  len(code_string),
        }

    except subprocess.TimeoutExpired:
        logger.warning(f"[CODER] Timeout after {timeout}s")
        return {
            "success":    False,
            "stdout":     "",
            "stderr":     f"Script timed out after {timeout} seconds.",
            "returncode": -1,
            "exec_time_ms": timeout * 1000,
            "temp_file":  str(temp_path),
            "code_length": len(code_string),
        }
    except Exception as e:
        logger.error(f"[CODER] Error: {e}", exc_info=True)
        return {
            "success":    False,
            "stdout":     "",
            "stderr":     str(e),
            "returncode": -1,
            "exec_time_ms": 0,
            "temp_file":  str(temp_path),
            "code_length": len(code_string),
        }
    finally:
        # Clean up temp file (silent fail is OK)
        try:
            temp_path.unlink(missing_ok=True)
        except Exception:
            pass


class CoderAgent:
    """SA-10: Generates, executes, and summarizes Python code."""

    # Patterns to extract code blocks from LLM responses or user messages
    _CODE_FENCE = re.compile(
        r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE
    )

    def extract_code(self, text: str) -> Optional[str]:
        """Extract the first Python code block from fenced markdown."""
        m = self._CODE_FENCE.search(text)
        return m.group(1).strip() if m else None

    def build_speak(self, result: dict, context_hint: str = "") -> str:
        """Build ONE professional Hinglish TTS sentence from execution result."""
        if result["success"]:
            stdout = result["stdout"]
            t = result["exec_time_ms"]

            # Try to extract a meaningful number/metric from output
            nums = re.findall(r"\d+(?:\.\d+)?", stdout)
            key_num = nums[0] if nums else None

            if "accuracy" in stdout.lower() and key_num:
                return f"Boss, ML model run kar diya! Accuracy {key_num} percent aayi. "
            if "error" in stdout.lower() or "exception" in stdout.lower():
                return f"Boss, code chala lekin kuch warnings hain. Output dekh lo."
            if stdout:
                # First line of output as summary
                first_line = stdout.split("\n")[0][:80]
                return f"Boss, code {t}ms mein run ho gaya. Result: {first_line}"
            return f"Boss, code successfully run ho gaya {t} milliseconds mein! "
        else:
            err = result["stderr"]
            if "ModuleNotFoundError" in err or "ImportError" in err:
                mod = re.search(r"No module named '(\S+)'", err)
                mod_name = mod.group(1) if mod else "ek dependency"
                return f"Boss, {mod_name} install nahi hai. Pip se install karna padega."
            if "TimeoutExpired" in err or "timed out" in err:
                return "Boss, script bahut zyada time le raha tha, main ne rok diya."
            if "SyntaxError" in err:
                return "Boss, code mein syntax error hai. Please check karo."
            return f"Boss, script mein error aaya: {err[:80]}"

    def handle(self, message: str, generated_code: Optional[str] = None) -> dict:
        """
        Main entry point from router.
        generated_code: code already written by the LLM (passed from chat endpoint).
        If None, tries to extract code from message itself.
        """
        code = generated_code or self.extract_code(message)

        if not code:
            # No code found -- generate a simple demo based on request
            code = self._infer_demo_code(message)

        logger.info(f"[CODER] handle(): code_len={len(code)} chars")

        result = execute_python_code(code)
        speak  = self.build_speak(result, context_hint=message[:80])

        return {
            "success":      result["success"],
            "action":       "execute_python_code",
            "code":         code[:500],        # Truncate for response
            "stdout":       result["stdout"],
            "stderr":       result["stderr"],
            "returncode":   result["returncode"],
            "exec_time_ms": result["exec_time_ms"],
            "speak":        speak,
        }

    def _infer_demo_code(self, message: str) -> str:
        """Heuristic: generate a minimal demo script based on keywords."""
        msg = message.lower()

        if any(k in msg for k in ["svm", "support vector", "machine learning", "ml model"]):
            return """
from sklearn.datasets import load_iris
from sklearn.svm import SVC
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score

data  = load_iris()
X, y  = data.data, data.target
Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42)
model = SVC(kernel='rbf', C=1.0)
model.fit(Xtr, ytr)
acc = accuracy_score(yte, model.predict(Xte)) * 100
print(f"SVM Accuracy: {acc:.2f}%")
print(f"Classes: {list(data.target_names)}")
""".strip()

        if any(k in msg for k in ["knn", "k-nearest", "k nearest"]):
            return """
from sklearn.datasets import load_iris
from sklearn.neighbors import KNeighborsClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score

data  = load_iris()
X, y  = data.data, data.target
Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42)
knn = KNeighborsClassifier(n_neighbors=5)
knn.fit(Xtr, ytr)
acc = accuracy_score(yte, knn.predict(Xte)) * 100
print(f"KNN Accuracy: {acc:.2f}%")
""".strip()

        if any(k in msg for k in ["pca", "principal component"]):
            return """
from sklearn.datasets import load_iris
from sklearn.decomposition import PCA
import numpy as np

data = load_iris()
X    = data.data
pca  = PCA(n_components=2)
X2d  = pca.fit_transform(X)
print(f"PCA: {X.shape} -> {X2d.shape}")
print(f"Explained variance: {[f'{v*100:.1f}%' for v in pca.explained_variance_ratio_]}")
""".strip()

        if any(k in msg for k in ["blockchain", "hash", "sha256", "crypto"]):
            return """
import hashlib, json, time

def make_block(data, prev_hash="0"*64):
    block = {"data": data, "prev": prev_hash, "time": time.time()}
    bhash = hashlib.sha256(json.dumps(block, sort_keys=True).encode()).hexdigest()
    return block, bhash

chain = []
for i, item in enumerate(["Genesis", "Transaction A", "Transaction B"]):
    _, prev = chain[-1] if chain else (None, "0"*64)
    chain.append(make_block(item, prev))
for b, h in chain:
    print(f"Block: {b['data'][:20]:20} | Hash: {h[:16]}...")
print(f"Chain length: {len(chain)}")
""".strip()

        if any(k in msg for k in ["regression", "svr", "linear regression"]):
            return """
from sklearn.datasets import make_regression
from sklearn.svm import SVR
from sklearn.metrics import r2_score
import numpy as np

X, y = make_regression(n_samples=100, n_features=1, noise=10, random_state=42)
svr  = SVR(kernel='rbf', C=100, epsilon=0.1)
svr.fit(X, y)
score = r2_score(y, svr.predict(X))
print(f"SVR R2 Score: {score:.4f}")
print(f"Samples: {len(X)} | Features: {X.shape[1]}")
""".strip()

        # Generic: just run a system info script
        return """
import sys, platform, os
print(f"Python: {sys.version.split()[0]}")
print(f"OS: {platform.system()} {platform.release()}")
print(f"CPU cores: {os.cpu_count()}")
print("Nova Code Executor: Ready!")
""".strip()
