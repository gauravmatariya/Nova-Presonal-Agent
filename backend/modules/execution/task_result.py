"""Shared task result validation without loading the model or workflow runtime."""


def failure(task_id, status, error):
    return {"success": False, "task_id": task_id, "status": status,
            "error": error, "actions_taken": [], "evidence": []}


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
