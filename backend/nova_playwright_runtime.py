"""PyInstaller hook for the Windows bundle with the shared Node runtime.

Only the Playwright driver is launched as Node. Never put ELECTRON_RUN_AS_NODE
in the Python process environment, where it would affect desktop commands.
"""


def install_driver(host, cli):
    from playwright._impl import _driver

    get_env = _driver.get_driver_env

    def driver_env():
        env = get_env()
        env["ELECTRON_RUN_AS_NODE"] = "1"
        env.pop("NODE_OPTIONS", None)
        return env

    _driver.get_driver_env = driver_env
    _driver.compute_driver_executable = lambda: (str(host), str(cli))


def _configure():
    import sys
    from pathlib import Path

    if not getattr(sys, "frozen", False):
        return
    # Nova.exe -> resources/backend/nova_core.exe -> _internal/playwright
    resources = Path(sys.executable).resolve().parent.parent
    host = resources.parent / "Nova.exe"
    cli = Path(sys._MEIPASS) / "playwright" / "driver" / "package" / "cli.js"
    if resources.name.lower() == "resources" and host.is_file() and cli.is_file():
        install_driver(host, cli)


_configure()
