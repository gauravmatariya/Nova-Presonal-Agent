"""
NOVA Proactive System Monitor -- Sub-Agent 9 (Step 6)
Monitors battery (<20%) and CPU (>90% sustained 2min).
On alert: broadcasts NOVA_ALERT via existing WebSocket so App.jsx
can call speak() through ElevenLabs -- zero user input needed.
"""

import time
import logging
import threading

logger = logging.getLogger("nova.proactive_monitor")

POLL_INTERVAL_SEC   = 60
BATTERY_WARN_PCT    = 20
CPU_WARN_PCT        = 90
CPU_SUSTAINED_POLLS = 2
COOLDOWN_SEC        = 600

_last_alert: dict = {}
_cpu_high_count: int = 0
_monitor_thread = None
_running: bool = False


def _seconds_since(alert_type: str) -> float:
    ts = _last_alert.get(alert_type)
    return float("inf") if ts is None else time.time() - ts


def _can_alert(alert_type: str) -> bool:
    return _seconds_since(alert_type) >= COOLDOWN_SEC


def _mark_alerted(alert_type: str):
    _last_alert[alert_type] = time.time()


def _broadcast(speak_text: str, alert_type: str, value: float, severity: str = "warning"):
    try:
        from modules.realtime_sync import nova_broadcast
        nova_broadcast("NOVA_ALERT", {
            "speak_text": speak_text,
            "alert_type": alert_type,
            "value":      round(value, 1),
            "severity":   severity,
            "message":    speak_text,
        })
        logger.info(f"[MONITOR] NOVA_ALERT: type={alert_type} val={value:.1f}")
    except Exception as e:
        logger.warning(f"[MONITOR] Broadcast failed: {e}")


def _check_battery(psutil) -> None:
    global _last_alert
    try:
        bat = psutil.sensors_battery()
        if bat is None:
            return
        pct      = bat.percent
        charging = bat.power_plugged
        if charging:
            if "battery" in _last_alert and pct > BATTERY_WARN_PCT + 5:
                _last_alert.pop("battery", None)
            return
        if pct < BATTERY_WARN_PCT and _can_alert("battery"):
            severity  = "critical" if pct < 10 else "warning"
            if pct < 10:
                speak_txt = (
                    f"Boss, laptop ki battery sirf {int(pct)} percent reh gayi hai. "
                    f"Please charger connect kar lijiye!"
                )
            else:
                speak_txt = (
                    f"Boss, battery {int(pct)} percent se kam ho gayi hai. "
                    f"Charger lagana padega, warna kaam ruk jayega!"
                )
            _broadcast(speak_txt, "battery", pct, severity)
            _mark_alerted("battery")
            logger.warning(f"[MONITOR] Battery alert fired: {pct:.1f}%")
    except Exception as e:
        logger.debug(f"[MONITOR] Battery check error: {e}")


def _check_cpu(psutil) -> None:
    global _cpu_high_count
    try:
        cpu_pct = psutil.cpu_percent(interval=1)
        if cpu_pct > CPU_WARN_PCT:
            _cpu_high_count += 1
        else:
            _cpu_high_count = 0
        if _cpu_high_count >= CPU_SUSTAINED_POLLS and _can_alert("cpu"):
            severity  = "critical" if cpu_pct > 95 else "warning"
            speak_txt = (
                f"Boss, CPU par bahut zyada load hai -- {int(cpu_pct)} percent! "
                f"Koi bhari process chal rahi hai. System slow ho sakta hai."
            )
            _broadcast(speak_txt, "cpu", cpu_pct, severity)
            _mark_alerted("cpu")
            _cpu_high_count = 0
            logger.warning(f"[MONITOR] CPU alert fired: {cpu_pct:.1f}%")
    except Exception as e:
        logger.debug(f"[MONITOR] CPU check error: {e}")


def _monitor_loop() -> None:
    global _running
    logger.info("[MONITOR] Proactive System Monitor started (SA-9)")
    try:
        import psutil as _psutil
    except ImportError:
        logger.error("[MONITOR] psutil not available -- monitor disabled")
        _running = False
        return

    time.sleep(15)  # Wait for server to fully initialize

    while _running:
        try:
            _check_battery(_psutil)
            _check_cpu(_psutil)
        except Exception as e:
            logger.error(f"[MONITOR] Unexpected error: {e}", exc_info=True)
        # Sleep in 1s increments so stop signal is responsive
        slept = 0
        while _running and slept < POLL_INTERVAL_SEC:
            time.sleep(1)
            slept += 1

    logger.info("[MONITOR] Proactive System Monitor stopped")


def start_proactive_monitor() -> bool:
    global _monitor_thread, _running
    if _monitor_thread is not None and _monitor_thread.is_alive():
        logger.debug("[MONITOR] Already running -- skip")
        return True
    try:
        _running = True
        _monitor_thread = threading.Thread(
            target=_monitor_loop,
            name="nova-proactive-monitor",
            daemon=True,
        )
        _monitor_thread.start()
        logger.info("[MONITOR] SA-9 daemon thread launched (battery + CPU)")
        return True
    except Exception as e:
        logger.error(f"[MONITOR] Failed to start: {e}")
        _running = False
        return False


def stop_proactive_monitor() -> None:
    global _running
    _running = False


def get_monitor_status() -> dict:
    return {
        "running":           _monitor_thread is not None and _monitor_thread.is_alive(),
        "poll_interval_sec": POLL_INTERVAL_SEC,
        "battery_threshold": BATTERY_WARN_PCT,
        "cpu_threshold":     CPU_WARN_PCT,
        "cpu_high_count":    _cpu_high_count,
        "last_alerts": {k: round(time.time() - v) for k, v in _last_alert.items()},
    }


def trigger_test_alert(alert_type: str = "battery") -> dict:
    """Bypass cooldown -- used by /api/proactive/test-alert."""
    if alert_type == "battery":
        speak_txt = "Boss, yeh ek test alert hai. Battery 15 percent pe hai. Charger laga lo!"
        _broadcast(speak_txt, "battery_test", 15.0, "warning")
    elif alert_type == "cpu":
        speak_txt = "Boss, yeh ek test alert hai. CPU usage 92 percent pe hai. System slow ho raha hai!"
        _broadcast(speak_txt, "cpu_test", 92.0, "warning")
    else:
        speak_txt = f"Boss, {alert_type} test alert. Nova is watching!"
        _broadcast(speak_txt, alert_type, 0.0, "warning")
    return {"fired": True, "type": alert_type, "speak_text": speak_txt}
