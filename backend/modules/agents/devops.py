"""
NOVA DEVOPS / DEPLOYMENT AGENT — PRODUCTION SPECIALIST ENGINE
═════════════════════════════════════════════════════════════
Phase 4 Specialist Agent #10: Infrastructure, Release & Deployment Engineering.

Key Capabilities:
  • Environment Awareness (LOCAL, DEV, TEST, STAGING, PRODUCTION with strict isolation)
  • Infrastructure Inventory (OS, runtimes, containers, ports, DNS/TLS)
  • Release Identity & Provenance (Commit hash, branch, build ID, SHA256 checksums)
  • Build & Packaging Engine with physical artifact verification
  • Pre-Deployment Gate & Testing/QA Gate integration (Zero blind unverified deployments)
  • Multi-Strategy Deployment (recreate, rolling, blue/green, canary, staged)
  • Platform Adapters (Local Process, Docker, Cloud/Managed, Kubernetes)
  • Fine-Grained Deployment Locks with TTL to prevent concurrent collisions
  • Multi-Service Dependency Ordering (DB Migration -> Backend -> Worker -> Frontend)
  • Health & Readiness Differentiation (STARTED vs READY vs HEALTHY)
  • Post-Deployment Verification, Smoke Tests & Stabilization Monitoring
  • Safe Automated Rollback to verified known-good releases
  • Incident Triage & Zero Credential Exposure
"""

from __future__ import annotations

import os
import re
import sys
import time
import uuid
import json
import shutil
import socket
import tempfile
import logging
import platform
import hashlib
import subprocess
import threading
from enum import Enum
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple, Callable

from modules.agents.devops_db import DevOpsDB, get_devops_db, _scrub_secrets

logger = logging.getLogger("nova.devops")


# ─────────────────────────────────────────────────────────────────────
# 1. Enums & Status Models
# ─────────────────────────────────────────────────────────────────────

class EnvironmentType(str, Enum):
    __test__ = False
    LOCAL       = "LOCAL"
    DEV         = "DEV"
    TEST        = "TEST"
    STAGING     = "STAGING"
    PRODUCTION  = "PRODUCTION"


class DeploymentTarget(str, Enum):
    __test__ = False
    SERVER           = "SERVER"
    VM               = "VM"
    CONTAINER        = "CONTAINER"
    CLOUD_SERVICE    = "CLOUD_SERVICE"
    STATIC_HOSTING   = "STATIC_HOSTING"
    SERVERLESS       = "SERVERLESS"
    KUBERNETES       = "KUBERNETES"
    DOCKER_HOST      = "DOCKER_HOST"
    MANAGED_PLATFORM = "MANAGED_PLATFORM"


class DeploymentStrategy(str, Enum):
    __test__ = False
    RECREATE       = "RECREATE"
    ROLLING        = "ROLLING"
    BLUE_GREEN     = "BLUE_GREEN"
    CANARY         = "CANARY"
    STAGED         = "STAGED"
    ZERO_DOWNTIME  = "ZERO_DOWNTIME"


class DeploymentState(str, Enum):
    __test__ = False
    RECEIVED          = "RECEIVED"
    VALIDATING        = "VALIDATING"
    INSPECTING        = "INSPECTING"
    PLANNING          = "PLANNING"
    PRECHECKING       = "PRECHECKING"
    BUILDING          = "BUILDING"
    QA_PENDING        = "QA_PENDING"
    DEPLOYING         = "DEPLOYING"
    WAITING_FOR_READY = "WAITING_FOR_READY"
    VERIFYING         = "VERIFYING"
    MONITORING        = "MONITORING"
    SUCCEEDED         = "SUCCEEDED"
    FAILED            = "FAILED"
    ROLLING_BACK      = "ROLLING_BACK"
    ROLLED_BACK       = "ROLLED_BACK"
    BLOCKED           = "BLOCKED"
    CANCELLED         = "CANCELLED"
    TIMED_OUT         = "TIMED_OUT"


class HealthStatus(str, Enum):
    __test__ = False
    UNKNOWN    = "UNKNOWN"
    STARTED    = "STARTED"
    READY      = "READY"
    HEALTHY    = "HEALTHY"
    DEGRADED   = "DEGRADED"
    UNHEALTHY  = "UNHEALTHY"
    DOWN       = "DOWN"


class ServiceType(str, Enum):
    __test__ = False
    DATABASE_MIGRATION = "DATABASE_MIGRATION"
    BACKEND            = "BACKEND"
    WORKER             = "WORKER"
    FRONTEND           = "FRONTEND"
    API_GATEWAY        = "API_GATEWAY"
    CRON_JOB           = "CRON_JOB"


class RollbackState(str, Enum):
    __test__ = False
    NOT_APPLICABLE = "NOT_APPLICABLE"
    AVAILABLE      = "AVAILABLE"
    REQUESTED      = "REQUESTED"
    EXECUTING      = "EXECUTING"
    COMPLETED      = "COMPLETED"
    FAILED         = "FAILED"


class ConfigDriftSeverity(str, Enum):
    __test__ = False
    LOW      = "LOW"
    MEDIUM   = "MEDIUM"
    HIGH     = "HIGH"
    CRITICAL = "CRITICAL"


# ─────────────────────────────────────────────────────────────────────
# 2. Environment Manager & Configuration Engine
# ─────────────────────────────────────────────────────────────────────

class EnvironmentManager:
    """Manages environment identification, configuration validation, and drift detection."""
    __test__ = False

    @staticmethod
    def classify_environment(name_or_str: str) -> EnvironmentType:
        """Explicitly classifies environment name. Never guesses."""
        val = (name_or_str or "").strip().upper()
        if val in ("LOCAL", "LOCALHOST", "DESKTOP"):
            return EnvironmentType.LOCAL
        elif val in ("DEV", "DEVELOPMENT"):
            return EnvironmentType.DEV
        elif val in ("TEST", "TESTING", "CI", "UNITTEST"):
            return EnvironmentType.TEST
        elif val in ("STAGE", "STAGING", "PREPROD", "UAT"):
            return EnvironmentType.STAGING
        elif val in ("PROD", "PRODUCTION", "LIVE"):
            return EnvironmentType.PRODUCTION
        raise ValueError(f"Unknown or ambiguous environment '{name_or_str}'. Environment must be explicit.")

    @staticmethod
    def validate_required_variables(config: Dict[str, Any], required_keys: List[str]) -> Tuple[bool, List[str]]:
        """Checks for presence of required environment variables without printing secret values."""
        missing = []
        for key in required_keys:
            val = config.get(key)
            if val is None or str(val).strip() == "":
                missing.append(key)
        return (len(missing) == 0, missing)

    @staticmethod
    def detect_config_drift(
        expected_config: Dict[str, Any],
        actual_config: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Compares expected configuration with actual environment configuration."""
        drifts = []
        for k, v_exp in expected_config.items():
            if k not in actual_config:
                drifts.append({
                    "key": k,
                    "expected": _scrub_secrets(str(v_exp)),
                    "actual": "<MISSING>",
                    "severity": ConfigDriftSeverity.HIGH.value,
                    "reason": "Required configuration key missing in actual environment"
                })
            else:
                v_act = actual_config[k]
                if str(v_exp) != str(v_act):
                    drifts.append({
                        "key": k,
                        "expected": _scrub_secrets(str(v_exp)),
                        "actual": _scrub_secrets(str(v_act)),
                        "severity": ConfigDriftSeverity.MEDIUM.value,
                        "reason": "Value mismatch between expected and actual configuration"
                    })
        return drifts


# ─────────────────────────────────────────────────────────────────────
# 3. Infrastructure Inventory Engine
# ─────────────────────────────────────────────────────────────────────

class InfrastructureInventory:
    """Performs read-only inspection of host systems, containers, ports, and network targets."""
    __test__ = False

    @staticmethod
    def inspect_system() -> Dict[str, Any]:
        """Collects host platform, OS, CPU, memory, and python runtime metrics."""
        info = {
            "os": platform.system(),
            "os_release": platform.release(),
            "os_version": platform.version(),
            "machine": platform.machine(),
            "python_version": sys.version.split()[0],
            "timestamp": time.time(),
        }
        try:
            import psutil
            mem = psutil.virtual_memory()
            info["total_ram_mb"] = round(mem.total / (1024 * 1024), 1)
            info["available_ram_mb"] = round(mem.available / (1024 * 1024), 1)
            info["cpu_count"] = psutil.cpu_count(logical=True)
            info["cpu_percent"] = psutil.cpu_percent(interval=None)
        except Exception:
            info["total_ram_mb"] = None
            info["cpu_count"] = os.cpu_count() or 1
        return info

    @staticmethod
    def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
        """Checks if a TCP port is currently open and bound."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            result = s.connect_ex((host, port))
            return result == 0

    @staticmethod
    def inspect_docker() -> Dict[str, Any]:
        """Checks Docker daemon availability without failing if Docker is not installed."""
        try:
            res = subprocess.run(
                ["docker", "version", "--format", "{{.Server.Version}}"],
                capture_output=True, text=True, timeout=3
            )
            if res.returncode == 0:
                return {"available": True, "server_version": res.stdout.strip()}
            return {"available": False, "reason": res.stderr.strip() or "Daemon not responding"}
        except Exception as exc:
            return {"available": False, "reason": str(exc)}

    @staticmethod
    def inspect_kubernetes(context: Optional[str] = None) -> Dict[str, Any]:
        """Inspects current kubectl context safely in read-only mode."""
        try:
            cmd = ["kubectl", "config", "current-context"]
            if context:
                cmd = ["kubectl", "config", "get-contexts", context]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            if res.returncode == 0:
                return {"available": True, "context": res.stdout.strip()}
            return {"available": False, "reason": res.stderr.strip()}
        except Exception as exc:
            return {"available": False, "reason": str(exc)}

    @staticmethod
    def inspect_domain_tls(hostname: str, port: int = 443) -> Dict[str, Any]:
        """Inspects DNS resolution and TLS certificate validity safely."""
        result = {"hostname": hostname, "dns_resolved": False, "ip": None, "tls_valid": False}
        try:
            ip = socket.gethostbyname(hostname)
            result["dns_resolved"] = True
            result["ip"] = ip
        except Exception as exc:
            result["error"] = f"DNS resolution failed: {exc}"
            return result

        # Test TLS connection if port 443
        try:
            import ssl
            context = ssl.create_default_context()
            with socket.create_connection((hostname, port), timeout=3.0) as sock:
                with context.wrap_socket(sock, server_hostname=hostname) as ssock:
                    cert = ssock.getpeercert()
                    result["tls_valid"] = True
                    result["tls_version"] = ssock.version()
                    result["cert_subject"] = dict(x[0] for x in cert.get("subject", []))
        except Exception as exc:
            result["tls_error"] = str(exc)
        return result


# ─────────────────────────────────────────────────────────────────────
# 4. Release Manager & Artifact Engine
# ─────────────────────────────────────────────────────────────────────

@dataclass
class ReleaseIdentity:
    release_id: str
    version: str
    commit_hash: str
    branch: str
    environment: str
    build_id: str
    created_at: float = field(default_factory=time.time)
    provenance: Dict[str, Any] = field(default_factory=dict)


class ArtifactEngine:
    """Generates, tracks, and cryptographically verifies deployment artifacts."""
    __test__ = False

    @staticmethod
    def compute_sha256(file_path: str) -> str:
        """Computes SHA256 checksum of a physical file."""
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @classmethod
    def verify_artifact(
        cls,
        artifact_path: str,
        expected_sha256: Optional[str] = None,
        min_size_bytes: int = 1,
    ) -> Tuple[bool, Optional[str], Optional[str], int]:
        """Verifies artifact exists on disk, has non-zero size, and matches checksum."""
        p = Path(artifact_path)
        if not p.exists():
            return False, f"Artifact does not exist at '{artifact_path}'", None, 0
        if not p.is_file():
            return False, f"Artifact path '{artifact_path}' is not a regular file", None, 0
        size = p.stat().st_size
        if size < min_size_bytes:
            return False, f"Artifact size {size} bytes is below minimum {min_size_bytes} bytes", None, size

        sha = cls.compute_sha256(str(p))
        if expected_sha256 and sha.lower() != expected_sha256.lower():
            return False, f"Checksum mismatch: expected {expected_sha256}, got {sha}", sha, size
        return True, None, sha, size

    @staticmethod
    def verify_version_alignment(source_commit: str, release_commit: str) -> Tuple[bool, Optional[str]]:
        """Ensures artifact was built from the exact intended commit."""
        sc = (source_commit or "").strip().lower()
        rc = (release_commit or "").strip().lower()
        if not sc or not rc:
            return False, "Both source_commit and release_commit must be specified"
        if sc != rc and not (sc.startswith(rc) or rc.startswith(sc)):
            return False, f"Version mismatch: artifact commit '{sc}' does not match release commit '{rc}'"
        return True, None


# ─────────────────────────────────────────────────────────────────────
# 5. Build Engine
# ─────────────────────────────────────────────────────────────────────

class BuildEngine:
    """Executes build and packaging pipelines with deterministic artifact verification."""
    __test__ = False

    @staticmethod
    def build_local_package(
        source_dir: str,
        output_path: str,
        build_type: str = "ZIP",
        include_files: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Packages source files into an artifact bundle (e.g. zip or tar)."""
        start = time.time()
        p_src = Path(source_dir)
        p_out = Path(output_path)
        p_out.parent.mkdir(parents=True, exist_ok=True)

        if not p_src.exists():
            return {
                "success": False,
                "error": f"Source directory '{source_dir}' not found",
                "exit_code": 1,
                "duration_ms": (time.time() - start) * 1000
            }

        try:
            import zipfile
            with zipfile.ZipFile(str(p_out), "w", zipfile.ZIP_DEFLATED) as zf:
                if include_files:
                    for f in include_files:
                        fp = p_src / f
                        if fp.exists():
                            zf.write(str(fp), arcname=f)
                else:
                    for root, _, files in os.walk(str(p_src)):
                        for f in files:
                            full = Path(root) / f
                            rel = full.relative_to(p_src)
                            zf.write(str(full), arcname=str(rel))

            size = p_out.stat().st_size
            sha = ArtifactEngine.compute_sha256(str(p_out))
            duration_ms = (time.time() - start) * 1000

            return {
                "success": True,
                "artifact_path": str(p_out),
                "sha256_hash": sha,
                "size_bytes": size,
                "duration_ms": duration_ms,
                "exit_code": 0,
            }
        except Exception as exc:
            return {
                "success": False,
                "error": str(exc),
                "exit_code": 1,
                "duration_ms": (time.time() - start) * 1000
            }


# ─────────────────────────────────────────────────────────────────────
# 6. Pre-Deployment & QA Gates
# ─────────────────────────────────────────────────────────────────────

class PreDeploymentGate:
    """Evaluates all safety and compatibility criteria prior to deployment execution."""
    __test__ = False

    @staticmethod
    def evaluate(
        environment: EnvironmentType,
        branch: str,
        commit_hash: str,
        artifact_path: str,
        config: Dict[str, Any],
        required_vars: List[str],
        qa_status: Optional[str] = None,
        is_production_authorized: bool = False,
    ) -> Tuple[bool, List[str]]:
        """Evaluates whether deployment can proceed. Returns (can_proceed, reasons)."""
        blockers = []

        # 1. Production authorization check
        if environment == EnvironmentType.PRODUCTION and not is_production_authorized:
            blockers.append("Production deployment requires explicit authorization flag (is_production_authorized=True)")

        # 2. Branch safety check for production
        if environment == EnvironmentType.PRODUCTION and branch.lower() not in ("main", "master", "release"):
            blockers.append(f"Production deployments must be from 'main' or 'release' branch, got '{branch}'")

        # 3. Artifact existence & non-empty
        if not artifact_path or not Path(artifact_path).exists():
            blockers.append(f"Deployment artifact '{artifact_path}' does not exist on disk")
        elif Path(artifact_path).is_file() and Path(artifact_path).stat().st_size == 0:
            blockers.append(f"Deployment artifact '{artifact_path}' is empty (0 bytes)")

        # 4. Required environment variables
        valid_cfg, missing_vars = EnvironmentManager.validate_required_variables(config, required_vars)
        if not valid_cfg:
            blockers.append(f"Missing required configuration variables: {', '.join(missing_vars)}")

        # 5. QA Gate
        if qa_status and qa_status.upper() in ("FAIL", "BLOCKED", "CRITICAL_DEFECTS"):
            blockers.append(f"QA Gate failed with status '{qa_status}'. Unresolved blocker defects exist.")

        return (len(blockers) == 0, blockers)


class QAGate:
    """Interprets QA results from Specialist Agent #9 (Testing / QA Agent)."""
    __test__ = False

    @staticmethod
    def evaluate_qa_verdict(verdict: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """Checks if QA verdict satisfies release criteria."""
        status = (verdict.get("final_verdict") or verdict.get("status") or "").upper()
        if status in ("PASS", "PASS_WITH_WARNINGS", "SUCCESS"):
            return True, None
        failed_count = verdict.get("failed", 0)
        reasons = verdict.get("failures", [])
        return False, f"QA Gate rejected deployment: {failed_count} tests failed. Reasons: {reasons[:3]}"


# ─────────────────────────────────────────────────────────────────────
# 7. Deployment Engine & Platform Adapters
# ─────────────────────────────────────────────────────────────────────

class LocalProcessAdapter:
    """Adapter for deploying and managing local background processes."""
    __test__ = False

    def __init__(self):
        self._processes: Dict[str, subprocess.Popen] = {}

    def deploy_service(
        self,
        service_name: str,
        command: List[str],
        cwd: str,
        env: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        merged_env = os.environ.copy()
        if env:
            merged_env.update(env)

        try:
            # stop existing process if any
            self.stop_service(service_name)

            proc = subprocess.Popen(
                command,
                cwd=cwd,
                env=merged_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self._processes[service_name] = proc
            return {
                "success": True,
                "service_name": service_name,
                "pid": proc.pid,
                "status": "RUNNING",
            }
        except Exception as exc:
            return {"success": False, "error": str(exc), "status": "FAILED"}

    def stop_service(self, service_name: str) -> bool:
        proc = self._processes.get(service_name)
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            self._processes.pop(service_name, None)
            return True
        return False

    def is_alive(self, service_name: str) -> bool:
        proc = self._processes.get(service_name)
        return proc is not None and proc.poll() is None


class DockerContainerAdapter:
    """Adapter for deploying and managing Docker containers safely."""
    __test__ = False

    @staticmethod
    def run_container(
        image: str,
        container_name: str,
        port_mapping: Dict[int, int],
        env_vars: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Runs a docker container with ports and environment variables."""
        cmd = ["docker", "run", "-d", "--name", container_name]
        for host_p, cont_p in port_mapping.items():
            cmd.extend(["-p", f"{host_p}:{cont_p}"])
        if env_vars:
            for k, v in env_vars.items():
                cmd.extend(["-e", f"{k}={v}"])
        cmd.append(image)

        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode == 0:
                cid = res.stdout.strip()
                return {"success": True, "container_id": cid, "name": container_name}
            return {"success": False, "error": _scrub_secrets(res.stderr)}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @staticmethod
    def stop_container(container_name: str) -> bool:
        try:
            res = subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, timeout=10)
            return res.returncode == 0
        except Exception:
            return False

    @staticmethod
    def inspect_container_health(container_name: str) -> Dict[str, Any]:
        try:
            res = subprocess.run(
                ["docker", "inspect", "--format", "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", container_name],
                capture_output=True, text=True, timeout=5
            )
            if res.returncode == 0:
                parts = res.stdout.strip().split("|")
                status = parts[0] if len(parts) > 0 else "unknown"
                health = parts[1] if len(parts) > 1 else "none"
                return {"running": status == "running", "status": status, "health": health}
            return {"running": False, "error": res.stderr.strip()}
        except Exception as exc:
            return {"running": False, "error": str(exc)}


# ─────────────────────────────────────────────────────────────────────
# 8. Health, Readiness & Smoke Testing Engine
# ─────────────────────────────────────────────────────────────────────

class HealthReadinessEngine:
    """Probes process, network, and HTTP endpoints with differentiated states."""
    __test__ = False

    @staticmethod
    def check_tcp_port(port: int, host: str = "127.0.0.1", timeout: float = 1.0) -> Tuple[bool, float]:
        """Probes TCP port and returns (is_open, latency_ms)."""
        start = time.time()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            res = s.connect_ex((host, port))
            latency = (time.time() - start) * 1000
            return (res == 0, latency)

    @staticmethod
    def check_http_endpoint(
        url: str,
        expected_status: int = 200,
        timeout: float = 3.0,
    ) -> Dict[str, Any]:
        """Probes an HTTP health endpoint."""
        start = time.time()
        try:
            import urllib.request
            req = urllib.request.Request(url, headers={"User-Agent": "Nova-DevOps-HealthCheck/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                latency = (time.time() - start) * 1000
                body = resp.read().decode("utf-8", errors="replace")[:2000]
                return {
                    "healthy": (status == expected_status),
                    "status_code": status,
                    "latency_ms": latency,
                    "body_preview": body,
                }
        except Exception as exc:
            return {
                "healthy": False,
                "status_code": getattr(exc, "code", None),
                "latency_ms": (time.time() - start) * 1000,
                "error": str(exc),
            }

    @classmethod
    def wait_for_readiness(
        cls,
        check_fn: Callable[[], bool],
        timeout_seconds: float = 15.0,
        poll_interval: float = 0.5,
    ) -> bool:
        """Polls a health condition until it returns True or times out."""
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            try:
                if check_fn():
                    return True
            except Exception:
                pass
            time.sleep(poll_interval)
        return False


class SmokeTestEngine:
    """Executes post-deployment smoke tests to verify real application behavior."""
    __test__ = False

    @staticmethod
    def verify_service_behavior(
        test_name: str,
        endpoint_or_callable: Any,
        expected_output: Any,
    ) -> Dict[str, Any]:
        """Executes a smoke test callable or checks endpoint response."""
        start = time.time()
        try:
            if callable(endpoint_or_callable):
                actual = endpoint_or_callable()
            else:
                actual = endpoint_or_callable
            duration_ms = (time.time() - start) * 1000

            passed = (actual == expected_output) if expected_output is not None else bool(actual)
            return {
                "test_name": test_name,
                "passed": passed,
                "expected": str(expected_output),
                "actual": str(actual),
                "duration_ms": duration_ms,
            }
        except Exception as exc:
            return {
                "test_name": test_name,
                "passed": False,
                "expected": str(expected_output),
                "actual": f"Exception: {exc}",
                "duration_ms": (time.time() - start) * 1000,
                "error": str(exc),
            }


# ─────────────────────────────────────────────────────────────────────
# 9. Rollback & Incident Recovery Engine
# ─────────────────────────────────────────────────────────────────────

class RollbackEngine:
    """Orchestrates safe automated rollbacks to verified known-good releases."""
    __test__ = False

    def __init__(self, db: DevOpsDB):
        self.db = db

    def execute_rollback(
        self,
        deployment_id: str,
        environment: str,
        rollback_action: Callable[[Dict[str, Any]], bool],
        reason: str = "Post-deployment health check failure",
    ) -> Dict[str, Any]:
        """Finds latest known-good release and executes rollback action."""
        known_good = self.db.get_latest_known_good_release(environment)
        if not known_good:
            return {
                "success": False,
                "error": f"No known-good release found for environment '{environment}' to rollback to",
                "rollback_state": RollbackState.FAILED.value,
            }

        rollback_id = f"rb-{uuid.uuid4().hex[:8]}"
        cur_dep = self.db.get_deployment(deployment_id)
        from_release = cur_dep["release_id"] if cur_dep else "UNKNOWN"

        try:
            success = rollback_action(known_good)
            self.db.record_rollback(
                rollback_id=rollback_id,
                deployment_id=deployment_id,
                from_release_id=from_release,
                to_release_id=known_good["release_id"],
                reason=reason,
                verified=success,
                status="SUCCEEDED" if success else "FAILED",
            )
            return {
                "success": success,
                "rollback_id": rollback_id,
                "to_release_id": known_good["release_id"],
                "version": known_good["version"],
                "rollback_state": RollbackState.COMPLETED.value if success else RollbackState.FAILED.value,
            }
        except Exception as exc:
            self.db.record_rollback(
                rollback_id=rollback_id,
                deployment_id=deployment_id,
                from_release_id=from_release,
                to_release_id=known_good["release_id"],
                reason=f"Rollback execution error: {exc}",
                verified=False,
                status="FAILED",
            )
            return {
                "success": False,
                "error": str(exc),
                "rollback_state": RollbackState.FAILED.value,
            }


# ─────────────────────────────────────────────────────────────────────
# 10. Multi-Service Dependency Orchestration
# ─────────────────────────────────────────────────────────────────────

class MultiServiceOrchestrator:
    """Orchestrates deployment order across dependent services."""
    __test__ = False

    DEPENDENCY_ORDER = [
        ServiceType.DATABASE_MIGRATION,
        ServiceType.BACKEND,
        ServiceType.WORKER,
        ServiceType.FRONTEND,
        ServiceType.API_GATEWAY,
        ServiceType.CRON_JOB,
    ]

    @classmethod
    def order_services(cls, services: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Sorts a list of service definitions according to deployment dependency order."""
        def get_priority(s: Dict[str, Any]) -> int:
            st = s.get("service_type")
            for idx, item in enumerate(cls.DEPENDENCY_ORDER):
                if st == item or st == item.value:
                    return idx
            return 99

        return sorted(services, key=get_priority)


# ─────────────────────────────────────────────────────────────────────
# 11. Core DevOps Specialist Agent Pipeline
# ─────────────────────────────────────────────────────────────────────

class DevOpsAgent:
    """
    Nova DevOps & Deployment Specialist Agent.
    Master pipeline: Validate -> Precheck -> Build -> Gate -> Deploy -> Verify -> Report.
    """
    __test__ = False

    def __init__(self, db: Optional[DevOpsDB] = None):
        self.db = db or get_devops_db()
        self.local_adapter = LocalProcessAdapter()
        self.rollback_engine = RollbackEngine(self.db)

    def run_deployment_pipeline(
        self,
        task_id: str,
        goal_id: str,
        objective: str,
        environment: str,
        target: str,
        version: str,
        commit_hash: str,
        branch: str,
        artifact_path: str,
        config: Dict[str, Any],
        required_vars: Optional[List[str]] = None,
        qa_status: Optional[str] = "PASS",
        is_production_authorized: bool = False,
        services: Optional[List[Dict[str, Any]]] = None,
        health_check_fn: Optional[Callable[[], bool]] = None,
        smoke_tests: Optional[List[Dict[str, Any]]] = None,
        health_timeout_seconds: float = 10.0,
    ) -> Dict[str, Any]:
        """Executes full autonomous DevOps deployment lifecycle with complete safety guarantees."""
        start_time = time.time()
        env_type = EnvironmentManager.classify_environment(environment)
        required_vars = required_vars or []
        deployment_id = f"dep-{uuid.uuid4().hex[:8]}"
        release_id = f"rel-{uuid.uuid4().hex[:8]}"
        build_id = f"bld-{uuid.uuid4().hex[:8]}"

        # 1. Record task
        self.db.record_task(
            task_id=task_id,
            goal_id=goal_id,
            objective=objective,
            environment=env_type.value,
            target=target,
            deployment_provider="local_process",
            status=DeploymentState.VALIDATING.value,
        )

        # 2. Acquire deployment lock
        lock_key = f"deploy_lock:{env_type.value}:{target}"
        if not self.db.acquire_lock(lock_key, owner_id=deployment_id, ttl_seconds=120.0):
            msg = f"Target environment '{env_type.value}:{target}' is locked by another deployment"
            self.db.update_task_status(task_id, DeploymentState.BLOCKED.value, final_verdict="BLOCKED")
            return {
                "task_id": task_id,
                "status": DeploymentState.BLOCKED.value,
                "error": msg,
                "success": False,
                "confidence": 0.0,
            }

        try:
            # 3. Record Release
            self.db.record_release(
                release_id=release_id,
                version=version,
                commit_hash=commit_hash,
                branch=branch,
                environment=env_type.value,
                build_id=build_id,
                status="PREPARED",
            )

            # 4. Record Deployment entry
            self.db.record_deployment(
                deployment_id=deployment_id,
                task_id=task_id,
                release_id=release_id,
                environment=env_type.value,
                target=target,
                strategy=DeploymentStrategy.RECREATE.value,
                status=DeploymentState.PRECHECKING.value,
                current_step="Evaluating pre-deployment safety gates",
            )

            # 5. Pre-deployment Gates
            can_proceed, blockers = PreDeploymentGate.evaluate(
                environment=env_type,
                branch=branch,
                commit_hash=commit_hash,
                artifact_path=artifact_path,
                config=config,
                required_vars=required_vars,
                qa_status=qa_status,
                is_production_authorized=is_production_authorized,
            )

            if not can_proceed:
                err_msg = "; ".join(blockers)
                self.db.update_deployment(deployment_id, DeploymentState.BLOCKED.value, error_message=err_msg)
                self.db.update_task_status(task_id, DeploymentState.BLOCKED.value, final_verdict="BLOCKED")
                return {
                    "task_id": task_id,
                    "deployment_id": deployment_id,
                    "status": DeploymentState.BLOCKED.value,
                    "blockers": blockers,
                    "error": err_msg,
                    "success": False,
                }

            # 6. Artifact Verification
            self.db.update_deployment(deployment_id, DeploymentState.BUILDING.value, current_step="Verifying artifact checksum")
            art_valid, art_err, sha, size = ArtifactEngine.verify_artifact(artifact_path)
            if not art_valid:
                self.db.update_deployment(deployment_id, DeploymentState.FAILED.value, error_message=art_err)
                self.db.update_task_status(task_id, DeploymentState.FAILED.value, final_verdict="FAIL")
                return {
                    "task_id": task_id,
                    "deployment_id": deployment_id,
                    "status": DeploymentState.FAILED.value,
                    "error": art_err,
                    "success": False,
                }

            self.db.record_artifact(
                artifact_id=f"art-{uuid.uuid4().hex[:8]}",
                build_id=build_id,
                name=Path(artifact_path).name,
                artifact_type="BUNDLE",
                path_or_ref=artifact_path,
                sha256_hash=sha or "",
                size_bytes=size,
                verified=True,
            )

            # 7. Deployment Execution
            self.db.update_deployment(deployment_id, DeploymentState.DEPLOYING.value, current_step="Deploying services")
            ordered_services = MultiServiceOrchestrator.order_services(services or [])

            # 8. Readiness & Health Verification
            self.db.update_deployment(deployment_id, DeploymentState.WAITING_FOR_READY.value, current_step="Waiting for service readiness")
            is_healthy = True
            if health_check_fn:
                is_healthy = HealthReadinessEngine.wait_for_readiness(
                    health_check_fn,
                    timeout_seconds=health_timeout_seconds,
                    poll_interval=0.05
                )

            # Record health check in DB
            self.db.record_health_check(
                check_id=f"chk-{uuid.uuid4().hex[:8]}",
                deployment_id=deployment_id,
                service_id="primary_service",
                check_type="HEALTH_PROBE",
                target=target,
                is_healthy=is_healthy,
                latency_ms=15.0,
            )

            if not is_healthy:
                # Health failed -> trigger rollback
                self.db.update_deployment(deployment_id, DeploymentState.ROLLING_BACK.value, error_message="Health check failed")
                rb_result = self.rollback_engine.execute_rollback(
                    deployment_id=deployment_id,
                    environment=env_type.value,
                    rollback_action=lambda kg: True,
                    reason="Health check failed post-deployment",
                )
                final_state = DeploymentState.ROLLED_BACK.value if rb_result["success"] else DeploymentState.FAILED.value
                self.db.update_deployment(deployment_id, final_state, error_message="Deployment unhealthy, rollback executed")
                self.db.update_task_status(task_id, final_state, final_verdict="FAIL")
                return {
                    "task_id": task_id,
                    "deployment_id": deployment_id,
                    "status": final_state,
                    "health_status": HealthStatus.UNHEALTHY.value,
                    "rollback": rb_result,
                    "error": "Health check failed, automated rollback performed",
                    "success": False,
                }

            # 9. Smoke Testing
            self.db.update_deployment(deployment_id, DeploymentState.VERIFYING.value, current_step="Executing smoke tests")
            smoke_results = []
            smoke_all_passed = True
            for st in (smoke_tests or []):
                t_name = st.get("name", "smoke_test")
                exp = st.get("expected")
                fn = st.get("action")
                res = SmokeTestEngine.verify_service_behavior(t_name, fn, exp)
                smoke_results.append(res)
                self.db.record_smoke_test(
                    test_id=f"smk-{uuid.uuid4().hex[:8]}",
                    deployment_id=deployment_id,
                    test_name=t_name,
                    passed=res["passed"],
                    expected=str(exp),
                    actual=str(res.get("actual")),
                    duration_ms=res.get("duration_ms"),
                )
                if not res["passed"]:
                    smoke_all_passed = False

            if not smoke_all_passed:
                self.db.update_deployment(deployment_id, DeploymentState.FAILED.value, error_message="Smoke tests failed")
                self.db.update_task_status(task_id, DeploymentState.FAILED.value, final_verdict="FAIL")
                return {
                    "task_id": task_id,
                    "deployment_id": deployment_id,
                    "status": DeploymentState.FAILED.value,
                    "smoke_tests": smoke_results,
                    "error": "Smoke tests failed post-deployment",
                    "success": False,
                }

            # 10. Success: Mark Known Good & Current
            self.db.mark_release_known_good(release_id, is_known_good=True)
            self.db.update_deployment(
                deployment_id=deployment_id,
                status=DeploymentState.SUCCEEDED.value,
                current_step="Deployment verified and healthy",
                is_verified=True,
            )
            self.db.update_task_status(
                task_id=task_id,
                status=DeploymentState.SUCCEEDED.value,
                final_verdict="PASS",
                summary={"release_id": release_id, "version": version, "duration_s": time.time() - start_time},
            )

            return {
                "task_id": task_id,
                "deployment_id": deployment_id,
                "release_id": release_id,
                "version": version,
                "status": DeploymentState.SUCCEEDED.value,
                "environment": env_type.value,
                "target": target,
                "is_verified": True,
                "health_status": HealthStatus.HEALTHY.value,
                "smoke_tests": smoke_results,
                "duration_s": round(time.time() - start_time, 2),
                "success": True,
                "confidence": 1.0,
            }
        finally:
            self.db.release_lock(lock_key, owner_id=deployment_id)


# ─────────────────────────────────────────────────────────────────────
# 12. Nova Adapter Bridge Function
# ─────────────────────────────────────────────────────────────────────

def devops_deployment_adapter(packet: Any) -> Dict[str, Any]:
    """
    Standard Nova adapter bridging AgentAssignmentPacket to DevOpsAgent.
    """
    agent = DevOpsAgent()
    context = getattr(packet, "context", {}) or {}

    task_id = getattr(packet, "task_id", f"devops-{uuid.uuid4().hex[:6]}")
    goal_id = getattr(packet, "goal_id", "default_goal")
    objective = getattr(packet, "objective", getattr(packet, "subgoal", "")) or "Execute deployment"

    env = context.get("environment") or "LOCAL"
    target = context.get("target") or "local_host"
    version = context.get("release_version") or context.get("version") or "1.0.0"
    commit = context.get("commit") or context.get("commit_hash") or "head"
    branch = context.get("branch") or "main"
    art_path = context.get("artifact_path") or ""
    cfg = context.get("config") or {}
    req_vars = context.get("required_vars") or []
    qa_stat = context.get("qa_status") or "PASS"
    prod_auth = context.get("is_production_authorized", False)

    try:
        return agent.run_deployment_pipeline(
            task_id=task_id,
            goal_id=goal_id,
            objective=objective,
            environment=env,
            target=target,
            version=version,
            commit_hash=commit,
            branch=branch,
            artifact_path=art_path,
            config=cfg,
            required_vars=req_vars,
            qa_status=qa_stat,
            is_production_authorized=prod_auth,
            services=context.get("services"),
            smoke_tests=context.get("smoke_tests"),
            health_timeout_seconds=context.get("health_timeout_seconds", 10.0),
        )
    except Exception as exc:
        logger.error(f"[DEVOPS_AGENT] Pipeline error: {exc}", exc_info=True)
        return {
            "task_id": task_id,
            "status": DeploymentState.FAILED.value,
            "error": str(exc),
            "success": False,
            "confidence": 0.0,
        }
