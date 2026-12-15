"""Device-profile coverage without loading models or touching a user's files."""
import json
import sys
from types import SimpleNamespace

import pytest

from modules.system import local_compute as lc


@pytest.fixture()
def runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    monkeypatch.setattr(lc, "_active", {})
    monkeypatch.setattr(lc.os, "cpu_count", lambda: 8)
    sessions = []

    class Session:
        def __init__(self, path, sess_options, providers):
            self.options = sess_options
            self.providers = providers
            sessions.append(self)

        def get_providers(self):
            return self.providers

        def run(self, data):
            if self.providers[0] != lc.CPU and data == "fail":
                raise RuntimeError("adapter lost")
            return data

    fake = SimpleNamespace(
        get_available_providers=lambda: ["AzureExecutionProvider", "DmlExecutionProvider", lc.CPU],
        SessionOptions=lambda: SimpleNamespace(add_session_config_entry=lambda *_: None),
        InferenceSession=Session, ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL=0))
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    return sessions


def test_mode_changes_on_next_inference(runtime):
    model = lc.LocalSession("fake", "text")
    assert model.get_providers() == ["DmlExecutionProvider", lc.CPU]
    assert not runtime[0].options.enable_mem_pattern
    for profile, threads in (("eco", 1), ("performance", 4), ("balanced", 2)):
        lc.mode_path().write_text(json.dumps({"mode": profile}))
        assert model.run("input") == "input"
        assert runtime[-1].options.intra_op_num_threads == threads
        assert (model.get_providers() == [lc.CPU]) == (profile == "eco")
    assert lc.diagnostics()["profile_free_mb"] >= 0


def test_failed_adapter_retries_once_and_stays_on_cpu(runtime):
    model = lc.LocalSession("fake", "text")
    assert model.run("fail") == "fail"
    assert model.run("next") == "next"
    assert lc.diagnostics()["active_models"] == {"text": lc.CPU}
    assert len(runtime) == 2


@pytest.mark.parametrize("name", ["voice", "vision"])
def test_incompatible_graphs_avoid_gpu(name, runtime):
    model = lc.LocalSession("fake", name)
    assert model.get_providers() == [lc.CPU]


def test_warmup_requires_memory_and_non_eco_profile(runtime, monkeypatch):
    monkeypatch.setattr(lc.psutil, "virtual_memory", lambda: SimpleNamespace(available=2**30))
    assert not lc.can_warm()
    monkeypatch.setattr(lc.psutil, "virtual_memory", lambda: SimpleNamespace(available=2**32))
    assert lc.can_warm()
    lc.mode_path().write_text('{"mode":"eco"}')
    assert not lc.can_warm()
