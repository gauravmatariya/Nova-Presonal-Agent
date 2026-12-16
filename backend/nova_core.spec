# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import os
import sys
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs, copy_metadata
root = Path(SPECPATH)
dml = os.environ.get('NOVA_BUILD_DML')
sys.path.insert(0,str(root))
from nova_bundle import can_share_node, compact_assets
electron = root.parent / 'frontend' / 'node_modules' / 'electron' / 'dist' / 'electron.exe'
share_node = os.environ.get('NOVA_STANDALONE_NODE') != '1' and can_share_node(electron)
datas = [(str(root/'models'/'kokoro'), 'models/kokoro'),
         (str(root.parent/'models'/'clip-vit-base-patch32'), 'models/clip-vit-base-patch32'),
         (str(Path.home()/'.cache'/'vosk'/'vosk-model-small-en-us-0.15'), 'models/vosk'),
         (str(Path.home()/'.cache'/'vosk'/'vosk-model-small-hi-0.22'), 'models/vosk-hi'),
         (str(root/'release'/'nova.config.json'), '.')]
binaries = []
hiddenimports = ['_cffi_backend','win32timezone','pyautogui','pywinauto','comtypes','keyboard','soundfile','winrt.windows.media.ocr']
hiddenimports += ['.'.join(f.relative_to(root).with_suffix('').parts) for f in (root/'modules').rglob('*.py') if f.stem!='__init__']
for package in ['uvicorn','langgraph','langchain.tools','websockets','onnxruntime.capi','pywinauto','comtypes']:
    hiddenimports.extend(collect_submodules(package))
for package in ['espeakng_loader','kokoro_onnx','phonemizer','vosk','_soundfile_data','langchain_core','emoji']:
    datas.extend(collect_data_files(package))
    binaries.extend(collect_dynamic_libs(package))
datas.extend(copy_metadata('onnxruntime-directml' if dml else 'onnxruntime'))
for package in ['kokoro-onnx','phonemizer-fork','langgraph','langgraph-prebuilt','langchain','langchain-core','langsmith','pydantic','openai','vosk','soundfile','espeakng-loader']:
    try: datas.extend(copy_metadata(package))
    except Exception: pass

a = Analysis(
    ['main.py'],
    pathex=[dml] if dml else [],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(root/'nova_playwright_runtime.py')] if share_node else [],
    excludes=['pytest','IPython','matplotlib','tkinter.test','PyInstaller'],
    noarchive=False,
    optimize=0,
)
if dml:
    # The standard ONNX hook collects DLLs. Reject a mixed CPU/DirectML build.
    expected = {'directml.dll', 'onnxruntime_pybind11_state.pyd'}
    for dest, src, kind in a.binaries:
        name = Path(dest).name.lower()
        if name in expected and Path(src).resolve().is_relative_to(Path(dml).resolve()):
            expected.remove(name)
    if expected:
        raise RuntimeError(f'Incorrect DirectML runtime in packaged backend: {expected}')
a.datas = [
    item for item in a.datas
    if 'googleapiclient\\discovery_cache\\documents' not in item[0].replace('/', '\\').lower()
]
a.datas = compact_assets(a.datas, Path(workpath), share_node)
a.binaries = compact_assets(a.binaries, Path(workpath), share_node)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='nova_core',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='nova_core',
)
