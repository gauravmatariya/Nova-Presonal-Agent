"""Shared task result validation without loading the model or workflow runtime."""

from dataclasses import asdict, is_dataclass
import inspect
import os
import re
from typing import Any


_SECRET_PATTERNS = (
    (re.compile(r'(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+'), r'\1[REDACTED]'),
    (re.compile(r'(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}'), r'\1[REDACTED]'),
    (re.compile(r'(?i)\b(sk-[A-Za-z0-9_\-]{12,}|gsk_[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{16,}|nvapi-[A-Za-z0-9_\-]{12,})\b'), '[REDACTED_KEY]'),
    (re.compile(r'(?i)((?:api[_-]?key|token|secret|cookie|password)\s*[:=]\s*)[^\s,;]+'), r'\1[REDACTED]'),
)


def redact_diagnostics(value: Any) -> str:
    """Redact credentials, tokens, cookies and the local user profile folder in diagnostics."""
    text = str(value or "")
    if not text:
        return ""
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    home = os.path.expanduser("~")
    if home and len(home) > 3:
        text = text.replace(home, "~").replace(home.replace("\\", "/"), "~")
    text = re.sub(r'([A-Za-z]:[\\/]+Users[\\/]+)([^\\/\s]+)', r'\1<user>', text, flags=re.IGNORECASE)
    return text


def build_handoff_metadata(
    task_id: str,
    *,
    original_request: str = "",
    parent_step: str = "",
    session_id: str = "",
    project_id: str = "",
    browser_handle: Any = None,
    dependencies: list | tuple | None = None,
    attempt: int = 1,
    output: Any = None,
) -> dict:
    """Build a sanitized handoff envelope carried across planner/specialist boundaries."""
    return {
        "task_id": str(task_id or ""),
        "original_request": redact_diagnostics(str(original_request or ""))[:240],
        "parent_step": str(parent_step or ""),
        "session_id": str(session_id or ""),
        "project_id": str(project_id or ""),
        "browser_handle": browser_handle,
        "dependencies": list(dependencies or []),
        "attempt": max(1, int(attempt or 1)),
        "verified_output": output,
    }


def failure(
    task_id,
    status,
    error,
    *,
    retryable: bool = False,
    evidence: list | None = None,
    actions_taken: list | None = None,
    handoff: dict | None = None,
    **extra,
):
    payload = {
        "success": False,
        "task_id": task_id,
        "status": str(status or "FAILED"),
        "error": redact_diagnostics(error),
        "retryable": bool(retryable),
        "actions_taken": list(actions_taken or []),
        "evidence": [redact_diagnostics(e) if isinstance(e, str) else e for e in (evidence or [])],
    }
    if handoff is not None:
        payload["handoff"] = handoff
    if extra:
        payload.update(extra)
    return payload


def _typed_object_to_dict(raw: Any) -> Any:
    if isinstance(raw, dict):
        return raw
    if is_dataclass(raw) and not isinstance(raw, type):
        try:
            return asdict(raw)
        except Exception:
            pass
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(raw, attr, None)
        if callable(fn):
            try:
                converted = fn()
                if isinstance(converted, dict):
                    return converted
            except Exception:
                pass
    if hasattr(raw, "__dict__") and not isinstance(raw, type):
        try:
            data = {k: v for k, v in vars(raw).items() if not k.startswith("_")}
            if data:
                return data
        except Exception:
            pass
    return raw


def _consume_event_stream(stream: Any) -> Any:
    last_dict = None
    last_error = None
    steps = 0
    try:
        for item in stream:
            steps += 1
            if isinstance(item, BaseException):
                last_error = f"{type(item).__name__}: {item}"
                break
            item_dict = _typed_object_to_dict(item)
            if isinstance(item_dict, dict):
                last_dict = item_dict
                ev_type = str(item_dict.get("type") or "").lower()
                if ev_type == "error":
                    last_error = item_dict.get("error") or item_dict.get("message") or "Stream error"
                    break
                if ev_type in ("done", "complete", "final", "result") and isinstance(item_dict.get("success"), bool):
                    return item_dict
            if steps >= 256:
                break
    except BaseException as exc:
        last_error = f"{type(exc).__name__}: {exc}"
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    if last_error is not None:
        return {"success": False, "status": "FAILED", "error": str(last_error)}
    if isinstance(last_dict, dict):
        return last_dict
    return None


def normalize_specialist_result(
    task_id: str,
    raw: Any,
    *,
    agent_id: str = "",
    source: str = "",
    attempt: int = 1,
    handoff: dict | None = None,
) -> dict:
    """Normalize exceptions, None, coroutines, streams and typed objects without fabricating success."""
    label = agent_id or source or "specialist"
    if isinstance(raw, BaseException):
        retryable = isinstance(raw, (TimeoutError, ConnectionError, OSError))
        return failure(
            task_id,
            "FAILED",
            f"{label} raised {type(raw).__name__}: {raw}",
            retryable=retryable,
            handoff=handoff,
            attempt=attempt,
        )
    if inspect.iscoroutine(raw) or inspect.isawaitable(raw):
        close = getattr(raw, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
        return failure(
            task_id,
            "FAILED",
            f"{label} returned an unawaited coroutine",
            retryable=False,
            handoff=handoff,
            attempt=attempt,
        )
    if inspect.isgenerator(raw) or (
        hasattr(raw, "__iter__")
        and not isinstance(raw, (dict, list, tuple, set, str, bytes, bytearray))
    ):
        raw = _consume_event_stream(raw)
        if raw is None:
            return failure(
                task_id,
                "FAILED",
                f"{label} returned an empty event stream without a terminal result",
                retryable=False,
                handoff=handoff,
                attempt=attempt,
            )

    if raw is None:
        return failure(
            task_id,
            "FAILED",
            f"{label} returned None (no explicit result)",
            retryable=False,
            handoff=handoff,
            attempt=attempt,
        )

    converted = _typed_object_to_dict(raw)
    if not isinstance(converted, dict):
        return failure(
            task_id,
            "FAILED",
            f"{label} returned unsupported {type(raw).__name__} result",
            retryable=False,
            handoff=handoff,
            attempt=attempt,
        )

    if not isinstance(converted.get("success"), bool):
        source_err = converted.get("error") or converted.get("message") or converted.get("reason")
        status = str(converted.get("status") or "FAILED").upper()
        if status in ("COMPLETED", "SUCCESS", ""):
            status = "FAILED"
        msg = (
            f"{label}: {source_err}"
            if source_err
            else f"{label} returned result without boolean success"
        )
        return failure(
            task_id,
            status,
            msg,
            retryable=bool(converted.get("retryable", False)),
            evidence=converted.get("evidence"),
            actions_taken=converted.get("actions_taken"),
            handoff=handoff,
            attempt=attempt,
        )

    enriched = {
        "retryable": not converted.get("success", False),
        "actions_taken": [],
        "evidence": [],
        "attempt": attempt,
        **converted,
    }
    if handoff is not None and "handoff" not in enriched:
        enriched["handoff"] = handoff
    return checked_result(task_id, enriched)


def checked_result(task_id, result):
    if not isinstance(result, dict) or not isinstance(result.get("success"), bool):
        return failure(task_id, "FAILED", "Specialist returned no explicit result")
    if result.get("task_id", task_id) != task_id:
        return failure(task_id, "FAILED", "Specialist returned another task's result")
    status = result.get("status", "")
    verification = result.get("verification")
    rejected = isinstance(verification, dict) and (
        verification.get("passed") is False or verification.get("verified") is False
        or str(verification.get("status")).upper() in {"FAILED", "VERIFIED_FAILURE", "FAIL"})
    rejected = rejected or str(result.get("verification_status", "")).upper() in {
        "VERIFIED_FAILURE", "FAILED", "FAIL", "PARTIALLY_VERIFIED"}
    if result["success"] and (rejected or str(getattr(status, "value", status)).upper() in {
            "FAILED", "VERIFIED_FAILURE", "CANCELLED", "PAUSED", "BLOCKED", "BLOCKED_BY_SECURITY",
            "BLOCKED_BY_CAPABILITY", "PARTIALLY_COMPLETED", "PARTIAL_SUCCESS", "INCOMPLETE",
            "QUEUED", "PENDING", "RUNNING", "IN_PROGRESS", "TIMED_OUT", "WAITING_AUTHORIZATION",
            "NEEDS_USER", "NEEDS_CLARIFICATION", "AUTHORIZATION_REQUIRED", "REJECTED"}):
        return {**result, "success": False, "error": result.get("error") or
                ("Verification failed" if rejected else status)}
    return result
