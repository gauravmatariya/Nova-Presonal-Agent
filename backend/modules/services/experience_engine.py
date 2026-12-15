"""
NOVA Experience Engine & Reality Revalidation Layer — Phase 3
═══════════════════════════════════════════════════════════════════
Implements the experience/learning and memory revalidation layer:
  1. Experience Pattern Mining: Matches previous problem signatures with
     previously successful recovery strategies as candidate knowledge.
  2. Reality Revalidation: Memory is never blindly trusted. Physical disk paths,
     processes, and network sockets are verified before executing dependent actions.
  3. Bounded Persistence: Stores solution patterns in experience_patterns.json.
"""

import os
import json
import time
import logging
from typing import Optional, Dict, List, Any, Tuple
from pathlib import Path

logger = logging.getLogger("nova.experience_engine")

_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
_EXP_FILE = _BACKEND_DIR / "experience_patterns.json"


class ExperienceEngine:
    """
    Manages historical problem-solution mappings and reality revalidation.
    """

    def __init__(self, pattern_file: Optional[str] = None):
        self._pattern_file = Path(pattern_file) if pattern_file else _EXP_FILE
        self._patterns: Dict[str, Dict[str, Any]] = {}
        self._load_patterns()

    def _load_patterns(self):
        if self._pattern_file.exists():
            try:
                with open(self._pattern_file, "r", encoding="utf-8") as f:
                    self._patterns = json.load(f)
                logger.info(f"[EXPERIENCE] Loaded {len(self._patterns)} experience patterns")
            except Exception as e:
                logger.warning(f"[EXPERIENCE] Could not load patterns: {e}")
                self._patterns = {}
        else:
            self._patterns = {}

    def _save_patterns(self):
        try:
            with open(self._pattern_file, "w", encoding="utf-8") as f:
                json.dump(self._patterns, f, indent=2)
        except Exception as e:
            logger.warning(f"[EXPERIENCE] Could not persist patterns: {e}")

    def record_solution(self, problem_signature: str, strategy: str,
                        success: bool, context: Optional[Dict[str, Any]] = None):
        """
        Records the outcome of applying a solution strategy to a problem signature.
        """
        sig = problem_signature.strip()
        if not sig:
            return

        if sig not in self._patterns:
            self._patterns[sig] = {
                "problem_signature": sig,
                "strategy": strategy,
                "success_count": 0,
                "failure_count": 0,
                "confidence": 0.5,
                "last_used": time.time(),
                "context_hints": context or {},
            }

        pat = self._patterns[sig]
        if success:
            pat["success_count"] += 1
            pat["strategy"] = strategy
        else:
            pat["failure_count"] += 1

        total = pat["success_count"] + pat["failure_count"]
        pat["confidence"] = round(pat["success_count"] / max(1, total), 2)
        pat["last_used"] = time.time()
        self._save_patterns()

    def match_candidate_solution(self, problem_signature: str,
                                 min_confidence: float = 0.5) -> Optional[Dict[str, Any]]:
        """
        Looks up previous successful experience as candidate knowledge.
        Does NOT blindly execute: returns candidate solution strategy for validation.
        """
        sig = problem_signature.strip()
        if sig in self._patterns:
            pat = self._patterns[sig]
            if pat.get("confidence", 0.0) >= min_confidence and pat.get("success_count", 0) > 0:
                logger.info(f"[EXPERIENCE] Matched candidate solution '{pat['strategy']}' for '{sig}' (conf={pat['confidence']})")
                return pat

        # Substring fuzzy match
        sig_low = sig.lower()
        for k, pat in self._patterns.items():
            if k.lower() in sig_low or sig_low in k.lower():
                if pat.get("confidence", 0.0) >= min_confidence and pat.get("success_count", 0) > 0:
                    logger.info(f"[EXPERIENCE] Fuzzy matched candidate '{pat['strategy']}' for '{sig}'")
                    return pat

        # Token overlap / Jaccard similarity matching
        import re
        sig_tokens = set(re.findall(r'\w+', sig_low))
        best_score = 0.0
        best_pat = None
        for k, pat in self._patterns.items():
            k_tokens = set(re.findall(r'\w+', k.lower()))
            overlap = len(sig_tokens & k_tokens) / max(1, len(sig_tokens | k_tokens))
            if overlap > best_score:
                best_score = overlap
                best_pat = pat

        if best_pat and best_score >= 0.25 and best_pat.get("confidence", 0.0) >= min_confidence:
            logger.info(f"[EXPERIENCE] Token matched candidate '{best_pat['strategy']}' (score={best_score:.2f}) for '{sig}'")
            return best_pat

        return None

    # ── REALITY REVALIDATION HELPERS ─────────────────────────────────

    @staticmethod
    def revalidate_path(path_str: str) -> Tuple[bool, str]:
        """Verifies if a remembered file or directory actually exists on disk."""
        if not path_str:
            return False, "Path is empty"
        p = Path(path_str)
        if p.exists():
            return True, f"Path verified on disk ({'dir' if p.is_dir() else 'file'})"
        return False, f"Path '{path_str}' does not exist on disk"

    @staticmethod
    def revalidate_process(target_app_or_process: str) -> Tuple[bool, Dict[str, Any]]:
        """Verifies if a remembered application/process is currently running."""
        try:
            from modules.contracts import ProcessSnapshotCache
            procs = ProcessSnapshotCache.get_processes(target_app=target_app_or_process)
            if procs:
                first_pid = next(iter(procs))
                return True, {"running": True, "count": len(procs), "sample": procs[first_pid]}
            return False, {"running": False, "count": 0}
        except Exception as e:
            return False, {"running": False, "error": str(e)}

    @staticmethod
    def revalidate_memory_statement(statement_type: str, target: str) -> Tuple[bool, str]:
        """
        Universal memory truth check: verifies remembered statements against physical reality.
        Types: 'file', 'directory', 'app', 'port'
        """
        st_low = statement_type.lower()
        if st_low in ("file", "directory", "dir", "path", "project"):
            ok, msg = ExperienceEngine.revalidate_path(target)
            return ok, msg
        elif st_low in ("app", "process", "service"):
            ok, data = ExperienceEngine.revalidate_process(target)
            return ok, f"Process status: {data.get('count', 0)} instances"
        elif st_low in ("port", "socket"):
            try:
                import socket
                port_num = int(target)
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(0.5)
                res = sock.connect_ex(('127.0.0.1', port_num))
                sock.close()
                is_open = (res == 0)
                return is_open, f"Port {port_num} is {'listening' if is_open else 'closed'}"
            except Exception as e:
                return False, f"Port check error: {e}"

        return True, "Unverifiable memory type, treated as hint"


# Singleton
_experience_engine: Optional[ExperienceEngine] = None

def get_experience_engine() -> ExperienceEngine:
    global _experience_engine
    if _experience_engine is None:
        _experience_engine = ExperienceEngine()
    return _experience_engine
