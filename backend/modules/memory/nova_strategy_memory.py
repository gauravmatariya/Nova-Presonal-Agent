"""
NOVA Strategy & Procedural Memory Layer — Cognitive OS 5.0
════════════════════════════════════════════════════════════════
Implements:
  1. Strategy Memory (Spec Sections 11 & 38):
     Remembers successful execution strategies per tool, target, and environment.
     E.g.:
       - YouTube search: DOM method vs Accessibility vs Web URL
       - Instagram: AppX launch vs Protocol URI vs Browser
       - VS Code: existing workspace path preference
  2. Procedural Memory (Spec Section 49):
     Stores multi-step operational runbooks/procedures.
     E.g.:
       - "start_project": [open_vscode, open_terminal, run_command("npm run dev")]
  3. Correction Memory & User Feedback Learning (Spec Sections 46, 47, 50):
     Records corrections ("Galat app khola", "Calculator banao vs kholo") and
     adapts resolution probabilities with confidence weighting.
"""

import os
import json
import time
import logging
import threading
from typing import Optional, Dict, List, Any, Tuple
from pathlib import Path
from dataclasses import dataclass, field, asdict

logger = logging.getLogger("nova.strategy_memory")

_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
_STRATEGY_FILE = _BACKEND_DIR / "strategy_memory.json"
_PROCEDURE_FILE = _BACKEND_DIR / "procedural_memory.json"
_CORRECTIONS_FILE = _BACKEND_DIR / "correction_memory.json"


@dataclass
class ExecutionStrategy:
    """Represents a learned tool execution strategy."""
    strategy_id: str
    intent: str
    target_type: str
    tool: str
    method: str
    environment: str = "windows_11"
    success_count: int = 0
    failure_count: int = 0
    confidence: float = 0.5
    last_verified: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class OperationalProcedure:
    """Represents a reusable multi-step runbook (Procedural Memory)."""
    procedure_name: str
    description: str
    trigger_phrases: List[str] = field(default_factory=list)
    steps: List[Dict[str, Any]] = field(default_factory=list)
    preconditions: List[str] = field(default_factory=list)
    verification_step: Optional[Dict[str, Any]] = None
    created_at: float = field(default_factory=time.time)
    usage_count: int = 0
    confidence: float = 0.8

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CorrectionRecord:
    """Represents a user correction for learning."""
    correction_id: str
    user_input: str
    mistaken_interpretation: Dict[str, Any]
    corrected_interpretation: Dict[str, Any]
    context_tags: List[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class StrategyMemory:
    """
    Learns and recalls high-confidence execution strategies across environments.
    """

    def __init__(self, storage_file: Optional[Path] = None):
        self._file = storage_file or _STRATEGY_FILE
        self._strategies: Dict[str, ExecutionStrategy] = {}
        self._lock = threading.RLock()
        self._load()

        # Seed standard known-good default strategies if empty
        if not self._strategies:
            self._seed_defaults()

    def _seed_defaults(self):
        """Seed baseline strategies for canonical targets."""
        defaults = [
            ExecutionStrategy(
                strategy_id="yt_search_dom",
                intent="search",
                target_type="youtube",
                tool="browser_control",
                method="dom_search_input",
                environment="windows_11",
                success_count=5,
                confidence=0.95,
                metadata={"selector": "input#search", "fallback": "accessibility"},
            ),
            ExecutionStrategy(
                strategy_id="instagram_appx",
                intent="open_app",
                target_type="instagram",
                tool="os_launch",
                method="appx_package",
                environment="windows_11",
                success_count=4,
                confidence=0.92,
                metadata={"package": "Facebook.Instagram", "protocol": "instagram://"},
            ),
            ExecutionStrategy(
                strategy_id="vscode_workspace",
                intent="open_project",
                target_type="vscode",
                tool="developer_agent",
                method="workspace_path_cli",
                environment="windows_11",
                success_count=8,
                confidence=0.98,
                metadata={"cmd": "code <workspace_path>"},
            ),
            ExecutionStrategy(
                strategy_id="notepad_direct",
                intent="open_app",
                target_type="notepad",
                tool="os_agent",
                method="win32_shell_exec",
                environment="windows_11",
                success_count=10,
                confidence=0.99,
                metadata={"app": "notepad.exe"},
            ),
        ]
        for s in defaults:
            # A suggested method is not evidence that it worked on this machine.
            s.success_count = 0
            s.confidence = 0.5
            s.last_verified = 0.0
            s.metadata["verified"] = False
            self._strategies[s.strategy_id] = s
        self._save()

    def _load(self):
        if self._file.exists():
            try:
                with open(self._file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for k, v in data.items():
                        self._strategies[k] = ExecutionStrategy(**v)
                logger.info(f"[STRATEGY] Loaded {len(self._strategies)} strategies")
            except Exception as e:
                logger.warning(f"[STRATEGY] Could not load strategies: {e}")

    def _save(self):
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, open(self._file.with_suffix('.tmp'), "w", encoding="utf-8") as f:
                data = {k: v.to_dict() for k, v in self._strategies.items()}
                json.dump(data, f, indent=2)
            self._file.with_suffix('.tmp').replace(self._file)
        except Exception as e:
            logger.warning(f"[STRATEGY] Could not save strategies: {e}")

    def get_best_strategy(
        self,
        intent: str,
        target_type: str,
        environment: str = "windows_11",
        min_confidence: float = 0.5,
    ) -> Optional[ExecutionStrategy]:
        """
        Retrieves the highest-confidence known strategy for the requested intent and target.
        """
        candidates = []
        for s in self._strategies.values():
            if not s.metadata.get("verified") or not s.metadata.get("evidence"):
                continue
            if s.intent.lower() == intent.lower() and s.target_type.lower() == target_type.lower():
                if s.environment.lower() == environment.lower():
                    if s.confidence >= min_confidence:
                        candidates.append(s)

        if candidates:
            candidates.sort(key=lambda x: (x.confidence, x.success_count), reverse=True)
            return candidates[0]
        return None

    def record_outcome(
        self,
        strategy_id: str,
        success: bool,
        intent: str = "general",
        target_type: str = "general",
        tool: str = "unknown",
        method: str = "default",
        environment: str = "windows_11",
        metadata: Optional[Dict[str, Any]] = None,
        verification: Optional[Dict[str, Any]] = None,
    ) -> ExecutionStrategy:
        """
        Records the verified outcome of an execution and dynamically updates confidence.
        """
        if strategy_id not in self._strategies:
            self._strategies[strategy_id] = ExecutionStrategy(
                strategy_id=strategy_id,
                intent=intent,
                target_type=target_type,
                tool=tool,
                method=method,
                environment=environment,
                metadata=metadata or {},
            )

        strat = self._strategies[strategy_id]
        evidence = (verification or {}).get("evidence")
        verified = (verification or {}).get("passed") is True and bool(evidence)
        if success and not verified:
            logger.info("[STRATEGY] Ignoring unverified success for %s", strategy_id)
            return strat
        if success:
            strat.success_count += 1
        else:
            strat.failure_count += 1

        total = strat.success_count + strat.failure_count
        # Bayesian smoothed confidence
        strat.confidence = round((strat.success_count + 1) / (total + 2), 2)
        if verified:
            strat.last_verified = time.time()
        if metadata:
            strat.metadata.update(metadata)
        if verified:
            strat.metadata.update({"verified": True, "evidence": evidence})

        self._save()
        logger.info(f"[STRATEGY] Updated {strategy_id}: success={strat.success_count}, fail={strat.failure_count}, conf={strat.confidence}")
        return strat


class ProceduralMemory:
    """
    Stores and retrieves multi-step procedural runbooks (Spec Section 49).
    """

    def __init__(self, storage_file: Optional[Path] = None):
        self._file = storage_file or _PROCEDURE_FILE
        self._procedures: Dict[str, OperationalProcedure] = {}
        self._load()

        if not self._procedures:
            self._seed_default_procedures()

    def _seed_default_procedures(self):
        """Seed default operational procedures."""
        proc = OperationalProcedure(
            procedure_name="start_dev_project",
            description="Start development server in VS Code",
            trigger_phrases=["project start karo", "start dev server", "npm run dev", "run project"],
            steps=[
                {"step": 1, "action": "open_vscode", "tool": "developer_agent", "params": {"path": "{project_path}"}},
                {"step": 2, "action": "focus_terminal", "tool": "developer_agent", "params": {}},
                {"step": 3, "action": "run_command", "tool": "developer_agent", "params": {"cmd": "npm run dev"}},
            ],
            preconditions=["project_folder_exists"],
            verification_step={"action": "check_port", "params": {"port": 3000, "url": "http://localhost:3000"}},
            confidence=0.95,
        )
        self._procedures[proc.procedure_name] = proc
        self._save()

    def _load(self):
        if self._file.exists():
            try:
                with open(self._file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for k, v in data.items():
                        self._procedures[k] = OperationalProcedure(**v)
            except Exception as e:
                logger.warning(f"[PROCEDURAL] Could not load procedures: {e}")

    def _save(self):
        try:
            with open(self._file, "w", encoding="utf-8") as f:
                data = {k: v.to_dict() for k, v in self._procedures.items()}
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.warning(f"[PROCEDURAL] Could not save procedures: {e}")

    def find_procedure(self, trigger_phrase: str) -> Optional[OperationalProcedure]:
        """Matches a user phrase against stored procedures."""
        phrase = trigger_phrase.lower().strip()
        for proc in self._procedures.values():
            if any(tp in phrase for tp in proc.trigger_phrases):
                proc.usage_count += 1
                self._save()
                return proc
        return None

    def register_procedure(self, procedure: OperationalProcedure) -> None:
        self._procedures[procedure.procedure_name] = procedure
        self._save()


class CorrectionMemory:
    """
    Remembers explicit user feedback and corrections (Spec Sections 46 & 47).
    """

    def __init__(self, storage_file: Optional[Path] = None):
        self._file = storage_file or _CORRECTIONS_FILE
        self._corrections: List[CorrectionRecord] = []
        self._load()

    def _load(self):
        if self._file.exists():
            try:
                with open(self._file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._corrections = [CorrectionRecord(**r) for r in data]
            except Exception as e:
                logger.warning(f"[CORRECTION] Could not load corrections: {e}")

    def _save(self):
        try:
            with open(self._file, "w", encoding="utf-8") as f:
                json.dump([r.to_dict() for r in self._corrections], f, indent=2)
        except Exception as e:
            logger.warning(f"[CORRECTION] Could not save corrections: {e}")

    def record_user_correction(
        self,
        user_input: str,
        mistaken_interpretation: Dict[str, Any],
        corrected_interpretation: Dict[str, Any],
        context_tags: Optional[List[str]] = None,
    ) -> CorrectionRecord:
        """
        Stores an explicit correction (e.g. 'Galat app khola', 'Instagram app kholo website nahi').
        """
        cid = f"corr_{int(time.time() * 1000)}"
        record = CorrectionRecord(
            correction_id=cid,
            user_input=user_input,
            mistaken_interpretation=mistaken_interpretation,
            corrected_interpretation=corrected_interpretation,
            context_tags=context_tags or [],
        )
        self._corrections.append(record)
        self._save()
        logger.info(f"[CORRECTION] Recorded user correction: {user_input[:80]}")
        return record

    def get_recent_corrections(self, limit: int = 10) -> List[CorrectionRecord]:
        return self._corrections[-limit:]


# Global singleton instances
_strategy_memory = StrategyMemory()
_procedural_memory = ProceduralMemory()
_correction_memory = CorrectionMemory()

def get_strategy_memory() -> StrategyMemory:
    return _strategy_memory

def get_procedural_memory() -> ProceduralMemory:
    return _procedural_memory

def get_correction_memory() -> CorrectionMemory:
    return _correction_memory
