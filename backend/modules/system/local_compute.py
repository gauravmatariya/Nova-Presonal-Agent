"""Local-only ONNX inference with per-profile CPU budgets and GPU fallback."""
import json
import logging
import os
from pathlib import Path
import shutil
import threading

import psutil

CPU = "CPUExecutionProvider"
ACCELERATORS = ("DmlExecutionProvider", "CUDAExecutionProvider")
_active = {}
_log = logging.getLogger(__name__)


def mode_path():
    home = Path(os.environ.get("NOVA_USER_DATA") or Path(__file__).resolve().parents[2])
    return home / "resource_mode.json"


def mode():
    try:
        key = str(json.loads(mode_path().read_text(encoding="utf-8")).get("mode")).lower()
        if key in ("eco", "balanced", "performance"):
            return key
    except (OSError, ValueError, AttributeError):
        pass
    return "balanced"


def thread_budget(profile):
    return min({"eco": 1, "balanced": 2, "performance": 4}[profile],
               max(1, (os.cpu_count() or 1) - 1))


def can_warm():
    return mode() != "eco" and psutil.virtual_memory().available >= 1536 * 1024**2


def diagnostics():
    try:
        free_mb = shutil.disk_usage(mode_path().parent).free // 1024**2
    except OSError:
        free_mb = None
    return {"profile_free_mb": free_mb, "active_models": _active.copy(),
            "model_thread_limit": thread_budget(mode())}


class LocalSession:
    """Serialize DirectML runs. Switch to CPU once if the adapter fails."""
    def __init__(self, path, name):
        import onnxruntime as ort
        self._ort = ort
        self._model_path = str(path)
        self._name = name
        self._lock = threading.Lock()
        self._profile = None
        self._failed = False
        self._configure(mode())

    def _open(self, profile, providers):
        options = self._ort.SessionOptions()
        options.intra_op_num_threads = thread_budget(profile)
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        if providers[0] == "DmlExecutionProvider":
            options.enable_mem_pattern = False
            options.execution_mode = self._ort.ExecutionMode.ORT_SEQUENTIAL
        self._session = self._ort.InferenceSession(
            self._model_path, sess_options=options, providers=providers)
        self._profile = profile
        _active[self._name] = self.get_providers()[0]

    def _configure(self, profile):
        # Only the text transformer is validated with DirectML. The current vision
        # graph can crash the native driver on load and Kokoro uses dynamic ConvTranspose.
        if profile != "eco" and self._name == "text" and not self._failed:
            available = self._ort.get_available_providers()
            for provider in ACCELERATORS:
                if provider in available:
                    try:
                        self._open(profile, [provider, CPU])
                        return
                    except Exception as exc:
                        _log.warning("%s unavailable for %s (%s)", provider, self._name, type(exc).__name__)
        self._open(profile, [CPU])

    def get_modelmeta(self):
        return self._session.get_modelmeta()

    def get_inputs(self):
        return self._session.get_inputs()

    def get_outputs(self):
        return self._session.get_outputs()

    def get_providers(self):
        return self._session.get_providers()

    def run(self, *args, **kwargs):
        with self._lock:
            profile = mode()
            if profile != self._profile:
                self._configure(profile)
            try:
                return self._session.run(*args, **kwargs)
            except Exception as exc:
                if self.get_providers()[0] not in ACCELERATORS:
                    raise
                _log.warning("Retrying %s on CPU (%s)", self._name, type(exc).__name__)
                self._failed = True
                self._open(profile, [CPU])
                return self._session.run(*args, **kwargs)
