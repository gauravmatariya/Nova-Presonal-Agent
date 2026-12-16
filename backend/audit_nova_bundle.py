"""Read-only estimate against win-unpacked. Never invoke PyInstaller or NSIS."""
import argparse
import json
import lzma
from pathlib import Path
from tempfile import TemporaryDirectory

from nova_bundle import VOICE_FILE, can_share_node, compact_assets


def _compressed_size(files):
    compressor = lzma.LZMACompressor(preset=6)
    size = 0
    for file in files:
        with file.open("rb") as source:
            while chunk := source.read(1024 * 1024):
                size += len(compressor.compress(chunk))
    return size + len(compressor.flush())


def audit(app, compress=False):
    backend = app / "resources" / "backend"
    internal = backend / "_internal"
    share_node = can_share_node(app / "Nova.exe")
    if not (internal / VOICE_FILE).is_file():
        raise FileNotFoundError(f"Expected packaged Kokoro bank in {internal}")
    sizes = {file: file.stat().st_size for file in app.rglob("*") if file.is_file()}
    files = {file.relative_to(internal).as_posix(): file for file in sorted(sizes)
             if file.is_relative_to(internal)}
    with TemporaryDirectory(prefix="nova-size-") as directory:
        toc = [(key, str(file), "DATA") for key, file in files.items()]
        selected = {key: Path(file) for key, file, _ in compact_assets(toc, Path(directory), share_node)}
        removed = [file for key, file in files.items() if key not in selected]
        original = [file for key, file in files.items() if selected.get(key) != file]
        changed = [file for key, file in selected.items() if files[key] != file]
        saved = sum(sizes[file] for file in original) - sum(file.stat().st_size for file in changed)
        result = {
            "share_electron_node": share_node,
            "removed_files": len(removed),
            "current_unpacked_bytes": sum(sizes.values()),
            "current_backend_bytes": sum(n for file, n in sizes.items() if file.is_relative_to(backend)),
            "saved_unpacked_bytes": saved,
            "projected_unpacked_bytes": sum(sizes.values()) - saved,
        }
        if compress:
            # The rest of the archive is held constant. NSIS uses a different
            # compressor, block layout and ordering; only a rebuild gives exact sizes.
            result["estimated_lzma_bytes_saved"] = _compressed_size(original) - _compressed_size(changed)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compress", action="store_true")
    parser.add_argument("app", nargs="?", type=Path,
                        default=Path(__file__).resolve().parents[1] / "frontend/dist_electron/win-unpacked")
    args = parser.parse_args()
    print(json.dumps(audit(args.app.resolve(), args.compress), indent=2))
