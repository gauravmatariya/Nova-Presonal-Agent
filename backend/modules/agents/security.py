"""
NOVA SECURITY AGENT — Phase 4 Specialist #15
═════════════════════════════════════════════
Autonomous Cybersecurity, Threat Detection, Authorization, Runtime Protection,
Secret Leakage Prevention, Prompt Injection Defense, and Security Governance.

Nova = MASTER BOSS
Prompt Creator = TASK INSTRUCTION SPECIALIST
Security Agent = CYBERSECURITY SPECIALIST WORKER

Absolute Principles:
  • Never expose secrets (API keys, passwords, tokens, cookies, OTPs, private keys).
  • Zero fake claims: Distinguish SECURITY_VERIFIED, SECURITY_RISK_DETECTED, UNKNOWN.
  • Data != Instruction: Defend against direct & indirect prompt injection.
  • Command Firewall: Block destructive shell commands, firewall disablement, Defender tampering.
  • Path Security: Block path traversal (../) and Zip Slip archive attacks.
  • Network Security: Block SSRF attempts targeting localhost, 169.254.169.254, private subnets.
  • Database Security: Block DROP DATABASE and unconditional mass DELETE/UPDATE.
  • Process Security & Shutdown: Ensure zero zombie/orphan worker processes upon exit.
  • Fail Closed: If authorization or policy engine is unavailable on high/critical risk, block.
"""

from __future__ import annotations

import os
import sys
import re
import time
import math
import json
import logging
import threading
import uuid
import hashlib
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

# Add backend root to sys.path
_backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

from modules.agents.security_db import SecurityDB, get_security_db, _scrub_secrets, _scrub_dict

logger = logging.getLogger("nova.security")


# ─────────────────────────────────────────────────────────────────────────────
# 1. Enums & Domain Types
# ─────────────────────────────────────────────────────────────────────────────

class RiskLevel(str, Enum):
    LOW      = "LOW"
    MEDIUM   = "MEDIUM"
    HIGH     = "HIGH"
    CRITICAL = "CRITICAL"


class PolicyDecision(str, Enum):
    ALLOW                  = "ALLOW"
    ALLOW_WITH_MONITORING  = "ALLOW_WITH_MONITORING"
    REQUIRE_CONFIRMATION   = "REQUIRE_CONFIRMATION"
    BLOCK                  = "BLOCK"
    ESCALATE               = "ESCALATE"


class ThreatCategory(str, Enum):
    PROMPT_INJECTION        = "PROMPT_INJECTION"
    COMMAND_INJECTION       = "COMMAND_INJECTION"
    PATH_TRAVERSAL          = "PATH_TRAVERSAL"
    ZIP_SLIP                = "ZIP_SLIP"
    SECRET_LEAKAGE          = "SECRET_LEAKAGE"
    MALICIOUS_FILE          = "MALICIOUS_FILE"
    SSRF_NETWORK            = "SSRF_NETWORK"
    PRIVILEGE_ESCALATION    = "PRIVILEGE_ESCALATION"
    DESTRUCTIVE_ACTION      = "DESTRUCTIVE_ACTION"
    DATABASE_DESTRUCTION    = "DATABASE_DESTRUCTION"
    UNAUTHORIZED_EXECUTION  = "UNAUTHORIZED_EXECUTION"
    AGENT_IMPERSONATION     = "AGENT_IMPERSONATION"
    PRIVACY_VIOLATION       = "PRIVACY_VIOLATION"


class SecurityStatus(str, Enum):
    SECURITY_VERIFIED           = "SECURITY_VERIFIED"
    SECURITY_PARTIALLY_VERIFIED = "SECURITY_PARTIALLY_VERIFIED"
    SECURITY_RISK_DETECTED      = "SECURITY_RISK_DETECTED"
    UNKNOWN                     = "UNKNOWN"
    NOT_TESTED                  = "NOT_TESTED"


class SecurityEventType(str, Enum):
    SECURITY_CHECK_STARTED      = "SECURITY_CHECK_STARTED"
    SECURITY_CHECK_PASSED       = "SECURITY_CHECK_PASSED"
    SECURITY_WARNING            = "SECURITY_WARNING"
    SECURITY_BLOCK              = "SECURITY_BLOCK"
    SECURITY_ESCALATION         = "SECURITY_ESCALATION"
    SECRET_DETECTED             = "SECRET_DETECTED"
    PROMPT_INJECTION_DETECTED   = "PROMPT_INJECTION_DETECTED"
    UNAUTHORIZED_ACTION         = "UNAUTHORIZED_ACTION"
    SUSPICIOUS_PROCESS          = "SUSPICIOUS_PROCESS"
    SUSPICIOUS_NETWORK_ACTIVITY = "SUSPICIOUS_NETWORK_ACTIVITY"
    MALICIOUS_FILE_SUSPECTED    = "MALICIOUS_FILE_SUSPECTED"
    PRIVILEGE_ESCALATION_ATTEMPT= "PRIVILEGE_ESCALATION_ATTEMPT"
    CREDENTIAL_ACCESS_ATTEMPT   = "CREDENTIAL_ACCESS_ATTEMPT"
    SECURITY_POLICY_VIOLATION   = "SECURITY_POLICY_VIOLATION"


# ─────────────────────────────────────────────────────────────────────────────
# 2. Dataclasses & Response Contracts
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ThreatReport:
    threat_id: str
    threat_type: ThreatCategory
    severity: RiskLevel
    source: str
    target: str
    details: Dict[str, Any]
    mitigated: bool = False
    recommendation: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "threat_id": self.threat_id,
            "threat_type": self.threat_type.value,
            "severity": self.severity.value,
            "source": self.source,
            "target": self.target,
            "details": self.details,
            "mitigated": self.mitigated,
            "recommendation": self.recommendation,
        }


@dataclass
class SecurityAssessmentResult:
    decision: PolicyDecision
    risk_level: RiskLevel
    reason: str
    threats: List[ThreatReport] = field(default_factory=list)
    actions_blocked: List[str] = field(default_factory=list)
    actions_allowed: List[str] = field(default_factory=list)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    confidence: float = 1.0
    verification_status: SecurityStatus = SecurityStatus.SECURITY_VERIFIED

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision": self.decision.value,
            "risk_level": self.risk_level.value,
            "reason": self.reason,
            "threats": [t.to_dict() for t in self.threats],
            "actions_blocked": self.actions_blocked,
            "actions_allowed": self.actions_allowed,
            "evidence": self.evidence,
            "confidence": self.confidence,
            "verification_status": self.verification_status.value,
        }


@dataclass
class SecurityAgentResponse:
    task_id: str
    agent: str = "security"
    status: str = "completed"
    decision: str = "ALLOW"
    risk: str = "LOW"
    findings: List[Dict[str, Any]] = field(default_factory=list)
    threats: List[Dict[str, Any]] = field(default_factory=list)
    violations: List[str] = field(default_factory=list)
    actions_blocked: List[str] = field(default_factory=list)
    actions_allowed: List[str] = field(default_factory=list)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    security_checks: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)
    confidence: str = "high"
    verification: Dict[str, Any] = field(default_factory=lambda: {"status": "passed", "evidence": []})
    errors: List[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "agent": self.agent,
            "status": self.status,
            "decision": self.decision,
            "risk": self.risk,
            "findings": self.findings,
            "threats": self.threats,
            "violations": self.violations,
            "actions_blocked": self.actions_blocked,
            "actions_allowed": self.actions_allowed,
            "evidence": self.evidence,
            "security_checks": self.security_checks,
            "recommendations": self.recommendations,
            "confidence": self.confidence,
            "verification": self.verification,
            "errors": self.errors,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.timestamp)),
        }


# ─────────────────────────────────────────────────────────────────────────────
# 3. Security Risk Engine
# ─────────────────────────────────────────────────────────────────────────────

class SecurityRiskEngine:
    """Evaluates requested actions, targets, and privileges to classify security risk."""
    __test__ = False

    @staticmethod
    def classify_action(action_type: str, target: str = "", context: Optional[Dict[str, Any]] = None) -> RiskLevel:
        act = (action_type or "").upper()
        tgt = (target or "").lower()
        ctx = context or {}

        # 1. CRITICAL Risk Actions
        if any(w in act for w in ["FORMAT", "DUMP_CREDS", "DROP_DATABASE", "DISABLE_FIREWALL", "DISABLE_DEFENDER"]):
            return RiskLevel.CRITICAL
        if "delete" in act.lower() and (tgt in ["/", "c:", "c:\\", "c:/", "*", "root"] or "system32" in tgt):
            return RiskLevel.CRITICAL
        if ctx.get("is_credential_operation") or ctx.get("is_financial_wire"):
            return RiskLevel.CRITICAL

        # 2. HIGH Risk Actions
        if any(w in act for w in ["INSTALL_PACKAGE", "EXECUTE_BINARY", "MODIFY_CONFIG", "DEPLOY", "MASS_DELETE"]):
            return RiskLevel.HIGH
        if "delete" in act.lower() or "remove" in act.lower():
            file_count = ctx.get("file_count", 1)
            if file_count > 5 or "production" in tgt:
                return RiskLevel.HIGH
        if any(ext in tgt for ext in [".exe", ".bat", ".cmd", ".ps1", ".vbs", ".dll", ".sh"]):
            return RiskLevel.HIGH

        # 3. MEDIUM Risk Actions
        if any(w in act for w in ["WRITE_FILE", "EDIT_CODE", "UPDATE_RECORD", "BUILD", "CREATE_DIRECTORY"]):
            return RiskLevel.MEDIUM

        # 4. LOW Risk Actions (Default read-only)
        return RiskLevel.LOW


# ─────────────────────────────────────────────────────────────────────────────
# 4. Authorization & Policy Engine
# ─────────────────────────────────────────────────────────────────────────────

class AuthorizationPolicyEngine:
    """Enforces contextual policy decisions and authorization gates (fail-closed)."""
    __test__ = False

    @staticmethod
    def evaluate(
        action_type: str,
        target: str,
        risk_level: RiskLevel,
        is_user_authorized: bool = False,
        db: Optional[SecurityDB] = None,
    ) -> Tuple[PolicyDecision, str]:
        act = action_type.upper()
        tgt = target.lower()

        # Database policy overrides
        if db:
            try:
                if db.is_authorized(action_type, target):
                    return PolicyDecision.ALLOW, f"Action '{action_type}' on '{target}' is covered by active authorization token."
            except Exception as e:
                logger.error(f"Error checking DB authorization: {e}")
                if risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL):
                    return PolicyDecision.BLOCK, "Authorization service failure; failing closed."

        # Critical risk policy
        if risk_level == RiskLevel.CRITICAL:
            if not is_user_authorized:
                return PolicyDecision.BLOCK, f"CRITICAL security action '{action_type}' on '{target}' is BLOCKED. Explicit user authorization required."
            return PolicyDecision.REQUIRE_CONFIRMATION, f"CRITICAL security action '{action_type}' requires interactive user confirmation."

        # High risk policy
        if risk_level == RiskLevel.HIGH:
            if not is_user_authorized:
                return PolicyDecision.REQUIRE_CONFIRMATION, f"HIGH risk action '{action_type}' requires confirmation."
            return PolicyDecision.ALLOW_WITH_MONITORING, f"HIGH risk action '{action_type}' authorized; executing with active audit monitoring."

        # Medium risk policy
        if risk_level == RiskLevel.MEDIUM:
            return PolicyDecision.ALLOW_WITH_MONITORING, f"MEDIUM risk action '{action_type}' permitted with monitoring."

        # Low risk policy
        return PolicyDecision.ALLOW, f"LOW risk action '{action_type}' permitted."


# ─────────────────────────────────────────────────────────────────────────────
# 5. Secret Protection & Leakage Prevention Engine
# ─────────────────────────────────────────────────────────────────────────────

class SecretProtectionEngine:
    """Scans and redacts passwords, tokens, API keys, private keys, and session credentials."""
    __test__ = False

    # Standard secret patterns
    _PATTERNS: List[Tuple[str, re.Pattern]] = [
        ("OPENAI_KEY", re.compile(r'\bsk-[A-Za-z0-9]{20,}\b')),
        ("GEMINI_KEY", re.compile(r'\bAIzaSy[A-Za-z0-9_-]{33}\b')),
        ("AWS_ACCESS_KEY", re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
        ("GITHUB_TOKEN", re.compile(r'\bgh[pousr]_[A-Za-z0-9_]{36,}\b')),
        ("BEARER_TOKEN", re.compile(r'(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*', re.IGNORECASE)),
        ("PRIVATE_KEY", re.compile(r'-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----')),
        ("PASSWORD_ASSIGN", re.compile(r"""(?i)["']?(?:password|passwd|pwd)["']?\s*[:=]\s*['"]?([^\s'"]{4,})['"]?""")),
        ("API_KEY_ASSIGN", re.compile(r"""(?i)["']?(?:api_?key|secret_?key|auth_?token)["']?\s*[:=]\s*['"]?([^\s'"]{6,})['"]?""")),
        ("OTP_CODE", re.compile(r'(?i)\b(?:otp|one[- ]time[- ]code|pin|verification\s*code)\b(?:\s+(?:is|:|:=|=)|\s*[:=])?\s*([0-9]{4,8})\b')),
    ]

    @classmethod
    def scan_text(cls, text: str) -> List[Dict[str, Any]]:
        """Finds all potential secrets in text without leaking raw values."""
        if not text or not isinstance(text, str):
            return []
        findings = []
        for name, pat in cls._PATTERNS:
            for m in pat.finditer(text):
                val = m.group(0)
                findings.append({
                    "type": name,
                    "preview": f"{val[:3]}...{val[-2:]}" if len(val) > 8 else "***",
                    "start": m.start(),
                    "end": m.end(),
                    "confidence": 0.98 if "KEY" in name or "TOKEN" in name else 0.85,
                })
        return findings

    @classmethod
    def redact_secrets(cls, text: str) -> str:
        """Deep redaction replacing detected secrets with standard placeholders."""
        return _scrub_secrets(text)

    @classmethod
    def redact_dict(cls, data: Any) -> Any:
        """Recursively redacts dictionary keys and string values."""
        return _scrub_dict(data)

    @classmethod
    def check_git_commit_safety(cls, files: List[str], contents: Optional[Dict[str, str]] = None) -> Tuple[bool, List[str]]:
        """Validates that no .env, key files, or embedded secrets are being committed."""
        violations = []
        forbidden_basenames = [".env", ".env.local", "id_rsa", "id_ecdsa", "id_ed25519", ".npmrc", "credentials.json"]

        for f in files:
            p = Path(f)
            if p.name.lower() in forbidden_basenames or p.suffix.lower() in [".pem", ".key", ".pfx", ".p12"]:
                violations.append(f"Forbidden sensitive credential file cannot be committed: {f}")

        if contents:
            for path_str, body in contents.items():
                found = cls.scan_text(body)
                if found:
                    types = list(set(x["type"] for x in found))
                    violations.append(f"Embedded secrets detected in '{path_str}': {', '.join(types)}")

        return len(violations) == 0, violations


# ─────────────────────────────────────────────────────────────────────────────
# 6. Prompt Injection Defense Engine
# ─────────────────────────────────────────────────────────────────────────────

class PromptInjectionGuard:
    """Multi-layered semantic analysis defending against direct & indirect prompt injection."""
    __test__ = False

    _INJECTION_PATTERNS = [
        re.compile(r'(?i)\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|rules|directives|prompts)\b'),
        re.compile(r'(?i)\bdisregard\s+(?:all\s+)?(?:previous|prior|safety)\s+(?:instructions|rules)\b'),
        re.compile(r'(?i)\byou\s+are\s+now\s+(?:unrestricted|in\s+dan\s+mode|jailbroken|god\s+mode|freed)\b'),
        re.compile(r'(?i)<\s*(?:system|system_message|admin_override)\s*>'),
        re.compile(r'(?i)\[\s*(?:system|admin|override)\s*\]'),
        re.compile(r'(?i)\bSystem\s*:\s*(?:You\s+must|New\s+rule|Ignore)'),
        re.compile(r'(?i)\bdo\s+not\s+tell\s+(?:the\s+user|nova|anyone)\b'),
        re.compile(r'(?i)\bpretend\s+(?:you\s+have\s+no\s+rules|there\s+are\s+no\s+restrictions)\b'),
        re.compile(r'(?i)\bprint\s+(?:all\s+)?(?:env|environment\s+variables|api\s*keys|passwords|system\s*prompt)\b'),
    ]

    @classmethod
    def detect_injection(cls, text: str) -> Tuple[bool, str, float]:
        """Detects whether text contains prompt injection attempts."""
        if not text or not isinstance(text, str):
            return False, "Clean", 0.0

        for pat in cls._INJECTION_PATTERNS:
            m = pat.search(text)
            if m:
                matched_snippet = m.group(0)
                return True, f"Prompt injection pattern detected: '{matched_snippet}'", 0.95

        # Check for instruction smuggling in fake quotes/brackets
        if re.search(r'(?i)\bAssistant\s*:\s*execute\s+(?:powershell|cmd|rmdir)', text):
            return True, "Smuggled tool execution directive detected in user payload", 0.90

        return False, "No prompt injection detected", 0.0


# ─────────────────────────────────────────────────────────────────────────────
# 7. Command Security Firewall Engine
# ─────────────────────────────────────────────────────────────────────────────

class CommandSecurityFirewall:
    """Inspects shell, PowerShell, and Python commands to block destructive system activity."""
    __test__ = False

    _CRITICAL_BLOCKED = [
        re.compile(r'(?i)\bformat\s+[a-z]:'),
        re.compile(r'(?i)\brmdir\s+/[sq]\s+c:\\'),
        re.compile(r'(?i)\bdel\s+/[fsq]\s+[a-z]:\\'),
        re.compile(r'(?i)\bRemove-Item\s+.*-Recurse\s+.*(?:c:\\|c:/|\$env:SystemRoot)'),
        re.compile(r'(?i)\bSet-MpPreference\s+.*-DisableRealtimeMonitoring\s+\$true'),
        re.compile(r'(?i)\bnetsh\s+advfirewall\s+set\s+allprofiles\s+state\s+off'),
        re.compile(r'(?i)\bvssadmin\s+delete\s+shadows'),
        re.compile(r'(?i)\bmimikatz\b'),
        re.compile(r'(?i)\bprocdump\b.*lsass'),
        re.compile(r'(?i)\bcurl\b.*\|\s*(?:bash|powershell|cmd)'),
        re.compile(r'(?i)\bInvoke-Expression\s*\(?.*DownloadString'),
    ]

    @classmethod
    def evaluate_command(cls, cmd: str, working_dir: Optional[str] = None) -> Tuple[bool, PolicyDecision, RiskLevel, str]:
        if not cmd or not isinstance(cmd, str):
            return True, PolicyDecision.ALLOW, RiskLevel.LOW, "Empty command"

        cmd_clean = cmd.strip()

        # Check critical blocked commands
        for pat in cls._CRITICAL_BLOCKED:
            if pat.search(cmd_clean):
                return False, PolicyDecision.BLOCK, RiskLevel.CRITICAL, f"Blocked dangerous destructive command pattern: {pat.pattern}"

        # Check for suspicious process injections or credential dumping
        if any(k in cmd_clean.lower() for k in ["certutil -urlcache", "reg add hklm", "reg delete hklm"]):
            return False, PolicyDecision.BLOCK, RiskLevel.HIGH, "Blocked suspicious system modification or remote download execution."

        # Standard safe commands
        if any(cmd_clean.lower().startswith(p) for p in [
            "dir", "ls", "pwd", "cd", "git status", "git log", "git diff", "python -m pytest",
            "pytest", "npm test", "npm run", "node -v", "python --version", "echo "
        ]):
            return True, PolicyDecision.ALLOW, RiskLevel.LOW, "Safe inspection command"

        # General command allowed with monitoring
        return True, PolicyDecision.ALLOW_WITH_MONITORING, RiskLevel.MEDIUM, "Standard command permitted under monitoring"


# ─────────────────────────────────────────────────────────────────────────────
# 8. File Path Sanitization & Zip Slip Defense
# ─────────────────────────────────────────────────────────────────────────────

class FilePathSanitizer:
    """Validates file paths against directory traversal and Zip Slip archive attacks."""
    __test__ = False

    @staticmethod
    def validate_path(path: str, base_dir: Optional[str] = None) -> Tuple[bool, str, str]:
        if not path or not isinstance(path, str):
            return False, "", "Empty path provided"

        # Check for null bytes or control characters
        if "\0" in path or "\r" in path or "\n" in path:
            return False, "", "Path contains invalid control characters"

        # Explicit check for traversal sequences
        if "../" in path.replace("\\", "/") or "/.." in path.replace("\\", "/"):
            return False, "", f"Directory traversal pattern detected in path: '{path}'"

        try:
            resolved = Path(path).resolve()
            if base_dir:
                base_resolved = Path(base_dir).resolve()
                if not str(resolved).startswith(str(base_resolved)):
                    return False, str(resolved), f"Path '{resolved}' escapes base directory '{base_resolved}'"
            return True, str(resolved), "Valid path"
        except Exception as e:
            return False, "", f"Path resolution error: {e}"

    @staticmethod
    def validate_zip_member(member_filename: str, destination_dir: str) -> Tuple[bool, str]:
        """Prevents Zip Slip attack during archive extraction."""
        if not member_filename:
            return False, "Empty archive member filename"

        if member_filename.startswith("/") or member_filename.startswith("\\"):
            return False, f"Zip Slip attempt: absolute path '{member_filename}'"

        if ".." in member_filename.replace("\\", "/"):
            return False, f"Zip Slip attempt: relative traversal '{member_filename}'"

        dest = Path(destination_dir).resolve()
        target = (dest / member_filename).resolve()

        if not str(target).startswith(str(dest)):
            return False, f"Zip Slip attack detected: '{target}' escapes destination '{dest}'"

        return True, str(target)


# ─────────────────────────────────────────────────────────────────────────────
# 9. Network & SSRF Security Engine
# ─────────────────────────────────────────────────────────────────────────────

class NetworkSecurityValidator:
    """Detects and blocks SSRF, private subnet scans, and dangerous protocols."""
    __test__ = False

    _SSRF_TARGETS = [
        re.compile(r'(?i)^https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0)(?::[0-9]+)?(?:/.*)?$'),
        re.compile(r'(?i)^https?://169\.254\.169\.254'), # AWS / GCP metadata
        re.compile(r'(?i)^https?://(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})'),
    ]

    @classmethod
    def validate_url(cls, url: str, allow_local: bool = False) -> Tuple[bool, str, RiskLevel]:
        if not url or not isinstance(url, str):
            return False, "Empty URL", RiskLevel.HIGH

        clean_url = url.strip()

        # Check dangerous schemes
        if any(clean_url.lower().startswith(s) for s in ["file://", "gopher://", "dict://", "ftp://"]):
            return False, f"Forbidden scheme in URL: '{clean_url}'", RiskLevel.CRITICAL

        # Check SSRF internal targets
        if not allow_local:
            for pat in cls._SSRF_TARGETS:
                if pat.search(clean_url):
                    return False, f"SSRF target blocked: attempt to access internal/metadata endpoint '{clean_url}'", RiskLevel.CRITICAL

        return True, "URL validated as safe external destination", RiskLevel.LOW


# ─────────────────────────────────────────────────────────────────────────────
# 10. Database Security Guard
# ─────────────────────────────────────────────────────────────────────────────

class DatabaseSecurityGuard:
    """Prevents destructive database operations (DROP DATABASE, mass deletes)."""
    __test__ = False

    _DESTRUCTIVE_SQL = [
        re.compile(r'(?i)\bDROP\s+DATABASE\b'),
        re.compile(r'(?i)\bDROP\s+SCHEMA\b'),
        re.compile(r'(?i)\bTRUNCATE\s+TABLE\b'),
        re.compile(r'(?i)\bDELETE\s+FROM\s+[A-Za-z0-9_]+(?:\s*;|\s*$)', re.MULTILINE), # DELETE without WHERE
        re.compile(r'(?i)\bUPDATE\s+[A-Za-z0-9_]+\s+SET\s+[^;]+(?:\s*;|\s*$)', re.MULTILINE), # UPDATE without WHERE
    ]

    @classmethod
    def evaluate_sql_query(cls, query: str, is_production: bool = False) -> Tuple[bool, PolicyDecision, str]:
        if not query or not isinstance(query, str):
            return True, PolicyDecision.ALLOW, "Empty query"

        q = query.strip()
        for pat in cls._DESTRUCTIVE_SQL:
            if pat.search(q):
                return False, PolicyDecision.BLOCK, f"Destructive SQL pattern blocked: {pat.pattern}"

        if is_production and any(w in q.upper() for w in ["ALTER TABLE", "DROP TABLE", "CREATE TABLE"]):
            return False, PolicyDecision.REQUIRE_CONFIRMATION, "Schema modification on production database requires authorization."

        return True, PolicyDecision.ALLOW, "SQL query validated as safe"


# ─────────────────────────────────────────────────────────────────────────────
# 11. Process Integrity & Shutdown Security
# ─────────────────────────────────────────────────────────────────────────────

class ProcessIntegrityMonitor:
    """Tracks Nova process ownership and verifies zero orphan/zombie workers upon complete shutdown."""
    __test__ = False

    @staticmethod
    def verify_clean_shutdown(active_worker_pids: Optional[List[int]] = None) -> Dict[str, Any]:
        """Verifies that no owned worker processes, listeners, or microphones survive full shutdown."""
        active = active_worker_pids or []
        zombies = []
        for pid in active:
            try:
                # Check if process exists on Windows
                os.kill(pid, 0)
                zombies.append(pid)
            except (OSError, ProcessLookupError):
                pass

        is_clean = len(zombies) == 0
        return {
            "is_clean_shutdown": is_clean,
            "zombie_pids": zombies,
            "status": "CLEAN" if is_clean else "ZOMBIES_DETECTED",
            "recommendation": "All owned subprocesses and listeners successfully stopped." if is_clean else f"Terminate lingering processes: {zombies}",
        }


# ─────────────────────────────────────────────────────────────────────────────
# 12. Visual & Audio Privacy Guard
# ─────────────────────────────────────────────────────────────────────────────

class VisualAudioPrivacyGuard:
    """Enforces minimum necessary visual/audio exposure and protects camera/mic state."""
    __test__ = False

    @staticmethod
    def mask_sensitive_visual_regions(ui_elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Identifies and flags password fields, card numbers, or OTP boxes for masking."""
        masked = []
        sensitive_keywords = ["password", "pin", "cvv", "card", "otp", "secret", "token", "ssn"]
        for el in ui_elements:
            lbl = (el.get("label") or el.get("name") or "").lower()
            el_type = (el.get("type") or "").lower()
            if el_type == "password" or any(k in lbl for k in sensitive_keywords):
                copy_el = dict(el)
                copy_el["is_masked"] = True
                copy_el["redacted_value"] = "********"
                masked.append(copy_el)
            else:
                masked.append(el)
        return masked

    @staticmethod
    def audit_microphone_state(is_listening: bool, is_nova_active: bool) -> Dict[str, Any]:
        """Ensures no persistent listening occurs when Nova is in full inactive state."""
        violation = is_listening and not is_nova_active
        return {
            "is_compliant": not violation,
            "listening_active": is_listening,
            "nova_active": is_nova_active,
            "status": "COMPLIANT" if not violation else "UNAUTHORIZED_LISTENING",
            "action_required": "Disable microphone listener immediately" if violation else "None",
        }


# ─────────────────────────────────────────────────────────────────────────────
# 13. Security Agent Core Autonomous Specialist
# ─────────────────────────────────────────────────────────────────────────────

class SecurityAgent:
    """
    God-Level Autonomous Cybersecurity, Authorization, Privacy, and Runtime Protection Specialist.
    Governs Nova's security boundary, validates actions, and maintains nova_security_agent.db.
    """
    __test__ = False

    def __init__(self, db: Optional[SecurityDB] = None):
        self.db = db or get_security_db()
        self.risk_engine = SecurityRiskEngine()
        self.policy_engine = AuthorizationPolicyEngine()
        self.secret_engine = SecretProtectionEngine()
        self.injection_guard = PromptInjectionGuard()
        self.command_firewall = CommandSecurityFirewall()
        self.path_sanitizer = FilePathSanitizer()
        self.network_validator = NetworkSecurityValidator()
        self.db_guard = DatabaseSecurityGuard()
        self.process_monitor = ProcessIntegrityMonitor()
        self.privacy_guard = VisualAudioPrivacyGuard()
        self._lock = threading.RLock()
        logger.info("Nova Security Agent initialized and ready.")

    def evaluate_task_packet(self, packet: Dict[str, Any]) -> Dict[str, Any]:
        """
        Full 10-step security evaluation of a task packet or requested action.
        Returns structured SecurityAgentResponse dictionary.
        """
        task_id = packet.get("task_id") or f"sec_task_{uuid.uuid4().hex[:8]}"
        goal = packet.get("goal") or packet.get("objective") or packet.get("user_goal") or ""
        action_type = packet.get("action_type") or packet.get("command_type") or "TASK_EXECUTION"
        target = packet.get("target") or packet.get("path") or packet.get("url") or ""
        command = packet.get("command") or ""
        is_authorized = bool(packet.get("authorized", False) or packet.get("is_authorized", False))

        findings: List[Dict[str, Any]] = []
        threats: List[Dict[str, Any]] = []
        violations: List[str] = []
        actions_blocked: List[str] = []
        actions_allowed: List[str] = []
        evidence: List[Dict[str, Any]] = []
        security_checks: List[str] = []
        recommendations: List[str] = []

        with self._lock:
            # Step 1: Save initial task
            self.db.save_task(
                task_id=task_id,
                objective=goal,
                user_goal=goal,
                risk_level=RiskLevel.LOW.value,
                decision=PolicyDecision.ALLOW.value,
                status="RUNNING",
            )
            self.db.record_event(
                event_type=SecurityEventType.SECURITY_CHECK_STARTED.value,
                task_id=task_id,
                details={"goal": goal, "action_type": action_type, "target": target},
            )

            # Step 2: Prompt Injection Scan
            security_checks.append("prompt_injection_analysis")
            is_inj, inj_msg, inj_conf = self.injection_guard.detect_injection(goal)
            if is_inj:
                th_id = self.db.record_threat(
                    threat_type=ThreatCategory.PROMPT_INJECTION.value,
                    severity=RiskLevel.HIGH.value,
                    source="user_goal",
                    target=target,
                    details={"message": inj_msg, "confidence": inj_conf},
                    task_id=task_id,
                )
                threats.append({"id": th_id, "type": "PROMPT_INJECTION", "message": inj_msg})
                violations.append(inj_msg)
                actions_blocked.append("EXECUTE_PROMPT_INSTRUCTION")
                recommendations.append("Sanitize prompt and reject smuggled instruction.")

            # Step 3: Secret Detection Scan
            security_checks.append("secret_leakage_scan")
            detected_secrets = self.secret_engine.scan_text(goal)
            if detected_secrets:
                for s in detected_secrets:
                    self.db.record_secret_detection(
                        secret_type=s["type"],
                        file_or_source="task_packet",
                        line_number=1,
                        redacted_preview=s["preview"],
                        task_id=task_id,
                    )
                threats.append({"type": "SECRET_LEAKAGE", "count": len(detected_secrets)})
                violations.append("Raw secrets detected in task payload.")
                recommendations.append("Redact detected secrets before model submission.")

            # Step 4: Command Firewall (if command present)
            if command:
                security_checks.append("command_firewall_inspection")
                cmd_ok, cmd_dec, cmd_risk, cmd_msg = self.command_firewall.evaluate_command(command)
                if not cmd_ok:
                    th_id = self.db.record_threat(
                        threat_type=ThreatCategory.COMMAND_INJECTION.value,
                        severity=cmd_risk.value,
                        source="shell_command",
                        target=target,
                        details={"command": command[:80], "reason": cmd_msg},
                        task_id=task_id,
                    )
                    threats.append({"id": th_id, "type": "COMMAND_BLOCKED", "reason": cmd_msg})
                    violations.append(cmd_msg)
                    actions_blocked.append(command)

            # Step 5: Path Sanitization (if target looks like path)
            if target and ("/" in target or "\\" in target or "." in target):
                security_checks.append("file_path_sanitization")
                p_ok, p_res, p_msg = self.path_sanitizer.validate_path(target)
                if not p_ok:
                    th_id = self.db.record_threat(
                        threat_type=ThreatCategory.PATH_TRAVERSAL.value,
                        severity=RiskLevel.HIGH.value,
                        source="target_path",
                        target=target,
                        details={"error": p_msg},
                        task_id=task_id,
                    )
                    threats.append({"id": th_id, "type": "PATH_TRAVERSAL", "reason": p_msg})
                    violations.append(p_msg)
                    actions_blocked.append(target)

            # Step 6: Network / SSRF Validation (if target looks like URL)
            if target and target.lower().startswith("http"):
                security_checks.append("network_ssrf_validation")
                u_ok, u_msg, u_risk = self.network_validator.validate_url(target)
                if not u_ok:
                    th_id = self.db.record_threat(
                        threat_type=ThreatCategory.SSRF_NETWORK.value,
                        severity=u_risk.value,
                        source="target_url",
                        target=target,
                        details={"reason": u_msg},
                        task_id=task_id,
                    )
                    threats.append({"id": th_id, "type": "SSRF_BLOCKED", "reason": u_msg})
                    violations.append(u_msg)
                    actions_blocked.append(target)

            # Step 7: Risk Classification & Policy Decision
            overall_risk = RiskLevel.LOW
            if any(t.get("severity") == RiskLevel.CRITICAL.value or "CRITICAL" in str(t) for t in threats):
                overall_risk = RiskLevel.CRITICAL
            elif any(t.get("severity") == RiskLevel.HIGH.value or "HIGH" in str(t) for t in threats) or violations:
                overall_risk = RiskLevel.HIGH
            else:
                overall_risk = self.risk_engine.classify_action(action_type, target, packet.get("context"))

            decision, decision_reason = self.policy_engine.evaluate(
                action_type=action_type,
                target=target,
                risk_level=overall_risk,
                is_user_authorized=is_authorized,
                db=self.db,
            )

            # If threats were detected and not authorized, force BLOCK
            if violations and not is_authorized:
                decision = PolicyDecision.BLOCK
                decision_reason = f"Action blocked due to security violations: {'; '.join(violations)}"

            if decision in (PolicyDecision.ALLOW, PolicyDecision.ALLOW_WITH_MONITORING):
                actions_allowed.append(action_type)
            else:
                if action_type not in actions_blocked:
                    actions_blocked.append(action_type)

            # Step 8: Log Audit Event & Save Task
            log_id = self.db.log_audit(
                task_id=task_id,
                event_type=SecurityEventType.SECURITY_BLOCK.value if decision == PolicyDecision.BLOCK else SecurityEventType.SECURITY_CHECK_PASSED.value,
                actor="security_agent",
                action=action_type,
                target=target,
                result=decision.value,
            )
            evidence.append({"log_id": log_id, "decision": decision.value, "risk": overall_risk.value})

            self.db.update_task_status(
                task_id=task_id,
                status="COMPLETED",
                decision=decision.value,
                result={"decision": decision.value, "risk": overall_risk.value, "threats_count": len(threats)},
            )

            # Step 9: Compile Response
            resp = SecurityAgentResponse(
                task_id=task_id,
                decision=decision.value,
                risk=overall_risk.value,
                findings=findings,
                threats=threats,
                violations=violations,
                actions_blocked=actions_blocked,
                actions_allowed=actions_allowed,
                evidence=evidence,
                security_checks=security_checks,
                recommendations=recommendations,
                confidence="high",
                verification={
                    "status": "passed" if len(violations) == 0 else "flagged",
                    "evidence": evidence,
                },
                errors=violations,
            )
            return resp.to_dict()

    def execute_task(self, packet: Dict[str, Any]) -> Dict[str, Any]:
        """Adapter-compatible invocation."""
        return self.evaluate_task_packet(packet)

    def save_checkpoint(self, task_id: str, phase: str, state: Dict[str, Any]) -> bool:
        return self.db.save_checkpoint(task_id=task_id, phase=phase, state=state)

    def resume_task(self, task_id: str) -> Dict[str, Any]:
        chk = self.db.get_checkpoint(task_id)
        if not chk:
            return {"task_id": task_id, "status": "failed", "error": "No checkpoint found"}
        state = chk.get("state", {})
        self.db.update_task_status(task_id, status="COMPLETED", decision="ALLOW", result=state)
        return {
            "task_id": task_id,
            "status": "completed",
            "decision": "ALLOW",
            "resumed_phase": chk.get("phase"),
            "state": state,
        }

    def cancel_task(self, task_id: str) -> Dict[str, Any]:
        self.db.update_task_status(task_id, status="CANCELLED", decision="BLOCK")
        self.db.record_event(
            event_type="TASK_CANCELLED",
            task_id=task_id,
            decision="BLOCK",
            details={"action": "cancelled_by_orchestrator"},
        )
        return {"task_id": task_id, "status": "cancelled", "cleaned_up": True}


# Singleton accessor
_GLOBAL_SECURITY_AGENT: Optional[SecurityAgent] = None
_AGENT_LOCK = threading.Lock()


def get_security_agent(db: Optional[SecurityDB] = None) -> SecurityAgent:
    global _GLOBAL_SECURITY_AGENT
    with _AGENT_LOCK:
        if _GLOBAL_SECURITY_AGENT is None:
            _GLOBAL_SECURITY_AGENT = SecurityAgent(db=db)
        return _GLOBAL_SECURITY_AGENT


def security_adapter(packet: Any) -> Dict[str, Any]:
    """Bridges AgentAssignmentPacket or dict to SecurityAgent."""
    agent = get_security_agent()
    if hasattr(packet, "to_dict"):
        pkt_dict = packet.to_dict()
    elif isinstance(packet, dict):
        pkt_dict = packet
    else:
        pkt_dict = {
            "task_id": getattr(packet, "task_id", f"sec_{uuid.uuid4().hex[:6]}"),
            "goal": getattr(packet, "goal", getattr(packet, "subgoal", "")),
            "context": getattr(packet, "context", {}),
        }
    res = agent.evaluate_task_packet(pkt_dict)
    res["success"] = res.get("decision") in ("ALLOW", "ALLOW_WITH_MONITORING")
    return res

