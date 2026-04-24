"""
JARVIS Coding Agent — Stub
══════════════════════════
Future: connects to a local or remote coding AI agent.

Planned capabilities:
  - Code generation from description
  - Bug fixing and explanation
  - Code review and refactoring
  - Running shell commands safely
  - Reading/writing project files

To activate: set "modules.coding_agent.enabled": true in jarvis.config.json
and install the required dependencies.
"""

import logging
logger = logging.getLogger("jarvis.agents.coding")


class CodingAgent:
    """Stub for the JARVIS coding agent."""

    def __init__(self, config: dict = None):
        self.config = config or {}
        self.enabled = self.config.get("enabled", False)
        logger.info("CodingAgent initialized (stub mode)")

    def is_enabled(self) -> bool:
        return self.enabled

    def handle(self, instruction: str, context: dict = None) -> dict:
        """
        Process a coding instruction.

        Args:
            instruction: What the user wants to do (e.g. "fix the bug in app.py")
            context: Optional dict with file paths, language, etc.

        Returns:
            { "success": bool, "result": str, "code": str|None }
        """
        if not self.enabled:
            return {
                "success": False,
                "result": "Coding agent is not yet enabled. Set modules.coding_agent.enabled=true in jarvis.config.json.",
                "code": None
            }

        # Future: implement with local Ollama coder model or OpenAI
        return {
            "success": False,
            "result": "Coding agent is under construction. Coming soon.",
            "code": None
        }

    def status(self) -> dict:
        return {
            "name": "Coding Agent",
            "enabled": self.enabled,
            "status": "stub" if not self.enabled else "active",
            "capabilities": ["code_generation", "bug_fixing", "code_review", "refactoring"]
        }
