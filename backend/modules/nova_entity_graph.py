"""
Backwards-compatibility shim for modules.memory.nova_entity_graph.
Canonical location: backend/modules/memory/nova_entity_graph.py
"""
import sys
from modules.memory.nova_entity_graph import *  # noqa: F401, F403
import modules.memory.nova_entity_graph as _canonical
sys.modules[__name__] = _canonical
