"""Build-only asset selection for Nova's Windows PyInstaller package."""
from __future__ import annotations

import mmap
from pathlib import Path
from zipfile import ZipFile, ZipInfo


VOICE_FILE = "models/kokoro/voices-v1.0.bin"
PLAYWRIGHT_NODE = "playwright/driver/node.exe"
DICTIONARIES = "espeakng_loader/espeak-ng-data/"


def can_share_node(executable: Path) -> bool:
    """The first v1 Electron fuse is RunAsNode. Fail closed on unknown formats."""
    if not executable.is_file() or not executable.stat().st_size:
        return False
    marker = b"dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX"
    with executable.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image:
        start = image.find(marker)
        fuse = start + len(marker)
        return start >= 0 and image[fuse:fuse+1] == b"\x01" and image[fuse+2:fuse+3] == b"1"


def select_voice(source: Path, output: Path):
    """Keep Nova's canonical style bit-for-bit identical in a deterministic NPZ."""
    if source.resolve() == output.resolve():
        raise ValueError("Never replace the original Kokoro voice bank")
    with ZipFile(source) as voices:
        style = voices.read("hf_alpha.npy")
    with ZipFile(output, "w") as reduced:
        reduced.writestr(ZipInfo("hf_alpha.npy"), style)


def omit(destination: str, share_node: bool) -> bool:
    key = destination.replace("\\", "/").lower()
    if key == PLAYWRIGHT_NODE:
        return share_node
    if key.startswith("playwright/driver/package/types/") and key.endswith(".d.ts"):
        return True  # Editor declarations, not the JavaScript driver.
    if key.startswith(DICTIONARIES) and key.endswith("_dict"):
        # speech_runs() emits only en-us and hi. Keep all common phoneme data,
        # language definitions and variants required by eSpeak's language API.
        return key.removeprefix(DICTIONARIES) not in {"en_dict", "hi_dict"}
    return False


def compact_assets(entries, workdir: Path, share_node: bool):
    result = []
    for destination, source, kind in entries:
        if omit(destination, share_node):
            continue
        if destination.replace("\\", "/").lower() == VOICE_FILE:
            reduced = workdir / "voices-v1.0.bin"
            select_voice(Path(source), reduced)
            source = str(reduced)
        result.append((destination, source, kind))
    return result
