# -*- coding: utf-8 -*-
"""
Nova Dependency Bootstrapper v2 — With retry & resume
Run: .\\venv\\Scripts\\python.exe install_deps.py
"""

import os
import sys
import subprocess
import time
from pathlib import Path

WHEELS = [
    {
        "name": "elevenlabs",
        "import": "elevenlabs",
        "url": "https://files.pythonhosted.org/packages/py3/e/elevenlabs/elevenlabs-2.64.0-py3-none-any.whl",
        "filename": "elevenlabs-2.64.0-py3-none-any.whl",
        "size": 2_185_000,
    },
    {
        "name": "pycryptodome",
        "import": "Crypto",
        "url": "https://files.pythonhosted.org/packages/cp37/p/pycryptodome/pycryptodome-3.23.0-cp37-abi3-win_amd64.whl",
        "filename": "pycryptodome-3.23.0-cp37-abi3-win_amd64.whl",
        "size": 1_700_000,
    },
    {
        "name": "websockets",
        "import": "websockets",
        "url": "https://files.pythonhosted.org/packages/cp313/w/websockets/websockets-17.0.1-cp313-cp313-win_amd64.whl",
        "filename": "websockets-17.0.1-cp313-cp313-win_amd64.whl",
        "size": 170_000,
    },
]

CACHE_DIR = Path(__file__).parent / ".dep_cache"
CACHE_DIR.mkdir(exist_ok=True)


def download_with_retry(url: str, dest: Path, total_size: int,
                         max_retries: int = 10) -> bool:
    """
    Download with resume support + unlimited retries.
    If download is interrupted, resumes from where it left off.
    """
    import requests

    for attempt in range(1, max_retries + 1):
        existing = dest.stat().st_size if dest.exists() else 0

        if existing >= total_size * 0.99:
            print(f"  Already downloaded ({existing:,} bytes)")
            return True

        headers = {}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"
            print(f"  Resuming from {existing:,} bytes (attempt {attempt})...")
        else:
            print(f"  Downloading... (attempt {attempt})")

        try:
            r = requests.get(url, headers=headers, stream=True, timeout=30)
            mode = "ab" if existing > 0 else "wb"
            downloaded = existing

            with open(dest, mode) as f:
                for chunk in r.iter_content(chunk_size=32768):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        pct = min(downloaded / total_size * 100, 100)
                        bar = "#" * int(pct / 5) + "-" * (20 - int(pct / 5))
                        print(
                            f"  [{bar}] {pct:5.1f}%  {downloaded:,}/{total_size:,} bytes",
                            end="\r", flush=True
                        )

            print()
            if dest.stat().st_size >= total_size * 0.99:
                return True

        except Exception as e:
            print(f"\n  Connection dropped: {e}. Retrying in 3s...")
            time.sleep(3)

    return False


def install_wheel(wheel_path: Path) -> bool:
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", str(wheel_path), "-q"],
        capture_output=True, text=True
    )
    return result.returncode == 0


def is_installed(import_name: str) -> bool:
    try:
        __import__(import_name)
        return True
    except ImportError:
        return False


def main():
    print("\n" + "=" * 56)
    print("  Nova Bootstrapper v2 — Auto-Retry + Resume")
    print("=" * 56)

    for pkg in WHEELS:
        if is_installed(pkg["import"]):
            mod = __import__(pkg["import"])
            ver = getattr(mod, "__version__", "installed")
            print(f"\n  [SKIP] {pkg['name']} already installed ({ver})")
            continue

        print(f"\n  >>> Installing {pkg['name']}")
        dest = CACHE_DIR / pkg["filename"]

        ok = download_with_retry(pkg["url"], dest, pkg["size"])
        if not ok:
            print(f"  [FAIL] Could not download {pkg['name']} after retries")
            continue

        print(f"  Installing from local wheel...")
        if install_wheel(dest):
            print(f"  [OK] {pkg['name']} installed!")
        else:
            print(f"  [FAIL] Could not install {pkg['name']}")

    print("\n" + "=" * 56)
    print("  Final Check:")
    all_ok = True
    for pkg in WHEELS:
        if is_installed(pkg["import"]):
            mod = __import__(pkg["import"])
            ver = getattr(mod, "__version__", "OK")
            print(f"  [OK]  {pkg['name']} {ver}")
        else:
            print(f"  [!!]  {pkg['name']} MISSING")
            all_ok = False

    if all_ok:
        print("\n  All packages ready!")
        print("  Run: .\\venv\\Scripts\\python.exe test_voice.py")
    print("=" * 56 + "\n")


if __name__ == "__main__":
    main()
