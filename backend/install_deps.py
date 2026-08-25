# -*- coding: utf-8 -*-
"""
Nova Dependency Bootstrapper
=============================
Downloads and installs elevenlabs, pycryptodome, websockets
using requests (already installed) as a fallback when pip hangs.

Run with:
    .\venv\Scripts\python.exe install_deps.py
"""

import os
import sys
import subprocess
import urllib.request
import tempfile
from pathlib import Path

PIP = Path(sys.executable).parent / "pip.exe"

# Wheel URLs — pinned exact versions for Python 3.13 / Windows AMD64
WHEELS = [
    {
        "name": "elevenlabs",
        "url": "https://files.pythonhosted.org/packages/py3/e/elevenlabs/elevenlabs-2.64.0-py3-none-any.whl",
        "filename": "elevenlabs-2.64.0-py3-none-any.whl",
    },
    {
        "name": "pycryptodome",
        "url": "https://files.pythonhosted.org/packages/cp37/p/pycryptodome/pycryptodome-3.23.0-cp37-abi3-win_amd64.whl",
        "filename": "pycryptodome-3.23.0-cp37-abi3-win_amd64.whl",
    },
    {
        "name": "websockets",
        "url": "https://files.pythonhosted.org/packages/cp313/w/websockets/websockets-17.0.1-cp313-cp313-win_amd64.whl",
        "filename": "websockets-17.0.1-cp313-cp313-win_amd64.whl",
    },
    {
        "name": "pyee",
        "url": "https://files.pythonhosted.org/packages/py3/p/pyee/pyee-13.0.1-py3-none-any.whl",
        "filename": "pyee-13.0.1-py3-none-any.whl",
    },
]


def check_installed(pkg_name: str) -> bool:
    try:
        __import__(pkg_name.replace("-", "_").split("==")[0])
        return True
    except ImportError:
        return False


def download_wheel(url: str, dest: Path) -> bool:
    """Download with progress using urllib (avoids pip timeout issues)."""
    print(f"  Downloading {dest.name}...", end="", flush=True)
    try:
        # Use requests if available (faster, better timeouts)
        import requests
        r = requests.get(url, stream=True, timeout=120)
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        downloaded = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        pct = downloaded / total * 100
                        print(f"\r  Downloading {dest.name}... {pct:.0f}%", end="", flush=True)
        print(f"\r  Downloaded  {dest.name} ({downloaded:,} bytes)  ")
        return True
    except Exception as e:
        print(f"\n  [requests failed] {e}, trying urllib...")
        try:
            urllib.request.urlretrieve(url, str(dest))
            size = dest.stat().st_size
            print(f"  Downloaded  {dest.name} ({size:,} bytes)  ")
            return True
        except Exception as e2:
            print(f"\n  [FAILED] {e2}")
            return False


def install_wheel(wheel_path: Path) -> bool:
    """Install a local .whl file with pip."""
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", str(wheel_path), "--no-deps", "-q"],
        capture_output=True, text=True
    )
    if result.returncode == 0:
        return True
    # Try with deps
    result2 = subprocess.run(
        [sys.executable, "-m", "pip", "install", str(wheel_path), "-q"],
        capture_output=True, text=True
    )
    return result2.returncode == 0


def main():
    print("\n" + "=" * 56)
    print("  Nova Dependency Bootstrapper")
    print("=" * 56)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        for pkg in WHEELS:
            name = pkg["name"]
            import_name = name.replace("-", "_")

            # Skip if already installed
            try:
                mod = __import__(import_name)
                ver = getattr(mod, "__version__", "?")
                print(f"  [SKIP] {name} already installed ({ver})")
                continue
            except ImportError:
                pass

            print(f"\n  Installing {name}...")
            wheel_path = tmp_path / pkg["filename"]

            if download_wheel(pkg["url"], wheel_path):
                if install_wheel(wheel_path):
                    print(f"  [OK]   {name} installed!")
                else:
                    print(f"  [WARN] {name} wheel install failed — trying pip direct...")
                    subprocess.run(
                        [sys.executable, "-m", "pip", "install", name, "-q"],
                        timeout=60
                    )
            else:
                print(f"  [WARN] Could not download {name}")

    # Final verification
    print("\n" + "=" * 56)
    print("  Verification:")
    checks = [
        ("elevenlabs", "elevenlabs"),
        ("pycryptodome", "Crypto"),
        ("websockets", "websockets"),
    ]
    all_ok = True
    for display, import_name in checks:
        try:
            mod = __import__(import_name)
            ver = getattr(mod, "__version__", "installed")
            print(f"  [OK] {display} {ver}")
        except ImportError:
            print(f"  [MISSING] {display} - install manually")
            all_ok = False

    if all_ok:
        print("\n  All dependencies ready!")
        print("  Run: .\\venv\\Scripts\\python.exe test_voice.py")
    else:
        print("\n  Some packages missing. Check your internet connection.")
    print("=" * 56 + "\n")


if __name__ == "__main__":
    main()
