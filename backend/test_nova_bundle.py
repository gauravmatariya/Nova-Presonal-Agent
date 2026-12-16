"""Dry-run packaging checks. No installer, browser, microphone or speaker required."""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

from nova_bundle import (DICTIONARIES, PLAYWRIGHT_NODE, VOICE_FILE, can_share_node,
                         compact_assets, omit, select_voice)


BASE = Path(__file__).resolve().parent
APP = BASE.parent / "frontend" / "dist_electron" / "win-unpacked"
INTERNAL = APP / "resources" / "backend" / "_internal"


def test_compact_toc_preserves_required_assets_and_origin(tmp_path):
    bank = tmp_path / "original.bin"
    with ZipFile(bank, "w") as source:
        source.writestr("hf_alpha.npy", b"Nova")
        source.writestr("other.npy", b"unselected")
    kept = ["models/vosk/am/final.mdl", "models/vosk-hi/am/final.mdl",
            "models/kokoro/kokoro-v1.0.onnx", "models/clip-vit-base-patch32/vision_model_quantized.onnx",
            "onnxruntime/capi/DirectML.dll", "cv2/opencv_videoio_ffmpeg500_64.dll",
            "playwright/driver/package/cli.js", "playwright/driver/package/LICENSE",
            DICTIONARIES + "hi_dict", DICTIONARIES + "en_dict", DICTIONARIES + "phondata"]
    entries = [(name, "unused", "DATA") for name in kept]
    entries.extend([(VOICE_FILE, str(bank), "DATA"), (PLAYWRIGHT_NODE, "", "BINARY"),
                    ("playwright/driver/package/types/types.d.ts", "", "DATA"),
                    (DICTIONARIES + "ru_dict", "", "DATA")])
    result = compact_assets(entries, tmp_path, True)
    assert [row[0] for row in result] == kept + [VOICE_FILE]
    with ZipFile(result[-1][1]) as reduced:
        assert reduced.namelist() == ["hf_alpha.npy"]
        assert reduced.read("hf_alpha.npy") == b"Nova"
    assert not omit(PLAYWRIGHT_NODE, False)
    assert not can_share_node(tmp_path / "missing")
    assert not can_share_node(bank)
    with pytest.raises(ValueError):
        select_voice(bank, bank)
    with ZipFile(bank) as original:
        assert len(original.namelist()) == 2


def test_voice_selection_tracks_runtime():
    """Catch language/voice changes before shipping a compact build."""
    for module, expected in [("local_voice", {"hf_alpha", "hi", "en-us"}),
                             ("hinglish_speech", {"hi", "en-us"})]:
        source = (BASE / "modules" / "voice" / (module + ".py")).read_text(encoding="utf8")
        literals = {n.value for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Constant)
                    and isinstance(n.value, str)}
        assert expected <= literals
        assert not {s for s in literals if len(s) > 3 and s[1:3] in ("f_", "m_")} - {"hf_alpha"}


@pytest.mark.skipif(not (APP / "Nova.exe").is_file(), reason="Windows package required")
def test_actual_electron_can_run_packaged_playwright_driver(tmp_path):
    assert can_share_node(APP / "Nova.exe")
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"SYSTEMROOT", "PATH", "WINDIR", "APPDATA", "LOCALAPPDATA", "USERPROFILE",
                              "TEMP", "TMP", "COMSPEC"}}
    env["PYTHONPATH"] = str(BASE)
    # Synthetic frozen layout. No browser is launched. No network request is sent.
    probe = """
from pathlib import Path
import os, sys
root = Path(sys.argv[1])
real_executable = sys.executable
sys.frozen = True
sys.executable = str(root / 'resources/backend/nova_core.exe')
sys._MEIPASS = str(root / 'resources/backend/_internal')
import nova_playwright_runtime
sys.executable = real_executable
from playwright.sync_api import sync_playwright
from playwright._impl._transport import compute_driver_executable, get_driver_env
assert compute_driver_executable()[0] == str(root / 'Nova.exe')
assert get_driver_env()['ELECTRON_RUN_AS_NODE'] == '1'
with sync_playwright() as pw:
    context = pw.request.new_context()
    assert pw.chromium.name == 'chromium'
    context.dispose()
assert 'ELECTRON_RUN_AS_NODE' not in os.environ
"""
    subprocess.run([sys.executable, "-c", probe, str(APP)], cwd=tmp_path, env=env,
                   timeout=25, check=True, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


@pytest.mark.skipif(not (INTERNAL / VOICE_FILE).exists(), reason="Offline voice assets required")
def test_compact_voice_matches_full_bank_and_dictionaries(tmp_path):
    bank = INTERNAL / VOICE_FILE
    reduced = tmp_path / "voices.bin"
    select_voice(bank, reduced)
    dictionaries = INTERNAL / DICTIONARIES
    small = tmp_path / "espeak-ng-data"
    shutil.copytree(dictionaries, small, ignore=lambda _, names: [
        n for n in names if omit(DICTIONARIES + n, True)])
    # Separate interpreters are necessary because eSpeak has global process state.
    probe = """
import hashlib, sys
from pathlib import Path
import numpy as np
from kokoro_onnx import Kokoro
from kokoro_onnx.config import EspeakConfig
from modules.system.local_compute import LocalSession
from modules.voice.hinglish_speech import speech_runs
root, voices, data = map(Path, sys.argv[1:])
session = LocalSession(root / 'models/kokoro/kokoro-v1.0.onnx','voice')
config = EspeakConfig(data_path=str(data),lib_path=str(root/'espeakng_loader/espeak-ng.dll'))
engine = Kokoro.from_session(session, str(voices), espeak_config=config)
try:
    text = 'Namaste, main Nova hoon. Coffee website ready hai.'
    runs = speech_runs(text)
    assert {lang for lang, _ in runs} == {'hi','en-us'}
    phonemes = ' '.join(engine.tokenizer.phonemize(part,lang) for lang,part in runs)
    samples, rate = engine.create(phonemes,voice='hf_alpha',speed=1.0,lang='hi',is_phonemes=True)
    assert rate == 24000 and len(samples) > 12000 and np.abs(samples).max() > .01
    print(hashlib.sha256(phonemes.encode() + engine.get_voice_style('hf_alpha').tobytes()).hexdigest())
finally:
    engine.voices.close()
"""
    def check(voices, data):
        env = dict(os.environ, NOVA_USER_DATA=str(tmp_path), PYTHONPATH=str(BASE), PYTHONUTF8="1")
        return subprocess.check_output([sys.executable, "-c", probe, str(INTERNAL), str(voices),
                                      str(data)], cwd=tmp_path, env=env, timeout=60).splitlines()[-1]
    assert check(reduced, small) == check(bank, dictionaries)
