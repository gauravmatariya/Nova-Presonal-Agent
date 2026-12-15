"""Keep legacy and domain imports on one shared wake engine and WebSocket registry."""
import importlib
import sys

sys.modules[__name__] = importlib.import_module("modules.wake_engine")
