"""
NOVA Network Agent -- Sub-Agent 11 (Step 7)
===============================================================
Gives Nova lightweight network analysis & security reconnaissance.

Core Tools:
  ping_host(target)    -- ICMP reachability + latency
  scan_open_ports(target, ports) -- TCP connect scan on common ports
  get_local_network_info() -- ARP table, local IP, gateway
  run_network_scan(target) -- orchestrates all checks, returns summary

Router Entry Point:
  handle(user_command) -- detects target, runs scan, speaks result

Design:
  Uses only stdlib: socket, subprocess, platform, ipaddress, struct
  No external tools required (nmap NOT needed).
  All output is sanitized -- never exposes raw command injection risk.
  Does NOT touch voice_engine, ElevenLabs, STT, or existing agents.
"""

import re
import os
import sys
import time
import socket
import logging
import platform
import subprocess
import ipaddress
from typing import Optional, List, Dict

logger = logging.getLogger("nova.network_agent")

# ── Config ──────────────────────────────────────────────────────────
PING_COUNT      = 4
PING_TIMEOUT_MS = 1000
PORT_TIMEOUT_S  = 0.8
# Common ports to scan
COMMON_PORTS = [21, 22, 23, 25, 53, 80, 110, 143, 443, 445, 3306, 3389, 5432, 8080, 8443]
MAX_SCAN_PORTS  = 20    # Cap for safety / speed

_instance = None

def get_network_agent():
    global _instance
    if _instance is None:
        _instance = NetworkAgent()
    return _instance


def _sanitize_ip(target: str) -> str:
    """Validate IP or hostname -- reject obviously dangerous inputs."""
    target = target.strip()
    # Allow: IPv4, IPv6, simple hostnames, localhost
    if re.match(r'^[a-zA-Z0-9.\-_:]+$', target):
        return target
    raise ValueError(f"Invalid target: {target!r}")


def ping_host(target: str, count: int = PING_COUNT) -> dict:
    """
    Ping a host using OS ping command.
    Returns: {reachable, latency_ms, packet_loss_pct, raw_output}
    """
    try:
        target = _sanitize_ip(target)
        is_win = platform.system() == "Windows"
        if is_win:
            cmd = ["ping", "-n", str(count), "-w", str(PING_TIMEOUT_MS), target]
        else:
            cmd = ["ping", "-c", str(count), "-W", "1", target]

        t0 = time.perf_counter()
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace"
        )
        elapsed = round((time.perf_counter() - t0) * 1000)
        out = result.stdout + result.stderr

        reachable = result.returncode == 0

        # Extract average latency
        latency = None
        if is_win:
            m = re.search(r"Average\s*=\s*(\d+)ms", out, re.IGNORECASE)
            if m:
                latency = int(m.group(1))
        else:
            m = re.search(r"min/avg/max.*?=\s*[\d.]+/([\d.]+)/", out)
            if m:
                latency = round(float(m.group(1)))

        # Packet loss
        loss_pct = None
        m = re.search(r"(\d+)%\s*(?:loss|packet loss|verloren)", out, re.IGNORECASE)
        if m:
            loss_pct = int(m.group(1))

        logger.info(f"[NET] ping {target}: reachable={reachable} latency={latency}ms loss={loss_pct}%")
        return {
            "success":    True,
            "reachable":  reachable,
            "latency_ms": latency,
            "loss_pct":   loss_pct,
            "raw":        out[:500],
        }

    except subprocess.TimeoutExpired:
        return {"success": False, "reachable": False, "latency_ms": None, "loss_pct": 100, "raw": "Ping timed out"}
    except Exception as e:
        logger.error(f"[NET] ping error: {e}")
        return {"success": False, "reachable": False, "latency_ms": None, "loss_pct": None, "raw": str(e)}


def scan_open_ports(target: str, ports: Optional[List[int]] = None) -> dict:
    """
    TCP connect scan on common ports.
    Returns: {open_ports, closed_ports, scan_time_ms}
    """
    try:
        target = _sanitize_ip(target)
        ports = ports or COMMON_PORTS[:MAX_SCAN_PORTS]
        open_ports = []
        closed_ports = []

        # Resolve hostname first
        try:
            ip = socket.gethostbyname(target)
        except socket.gaierror:
            return {"success": False, "error": f"Cannot resolve: {target}", "open_ports": []}

        t0 = time.perf_counter()
        for port in ports:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(PORT_TIMEOUT_S)
                    r = s.connect_ex((ip, port))
                    if r == 0:
                        open_ports.append(port)
                    else:
                        closed_ports.append(port)
            except Exception:
                closed_ports.append(port)

        scan_ms = round((time.perf_counter() - t0) * 1000)
        logger.info(f"[NET] port scan {target}({ip}): {len(open_ports)} open, {len(closed_ports)} closed in {scan_ms}ms")
        return {
            "success":      True,
            "target_ip":    ip,
            "open_ports":   open_ports,
            "closed_count": len(closed_ports),
            "scan_time_ms": scan_ms,
        }

    except Exception as e:
        logger.error(f"[NET] port scan error: {e}")
        return {"success": False, "error": str(e), "open_ports": []}


def get_local_network_info() -> dict:
    """
    Get local IP, hostname, and ARP table (active devices).
    Returns: {hostname, local_ip, arp_entries}
    """
    try:
        hostname = socket.gethostname()
        try:
            local_ip = socket.gethostbyname(hostname)
        except Exception:
            local_ip = "unknown"

        # ARP table
        arp_entries = []
        is_win = platform.system() == "Windows"
        try:
            cmd = ["arp", "-a"] if is_win else ["arp", "-n"]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=5, errors="replace")
            for line in result.stdout.splitlines():
                # Match IP addresses in the ARP output
                ips = re.findall(r'\b(?:\d{1,3}\.){3}\d{1,3}\b', line)
                macs = re.findall(r'(?:[0-9a-fA-F]{2}[:\-]){5}[0-9a-fA-F]{2}', line)
                if ips and macs:
                    arp_entries.append({"ip": ips[0], "mac": macs[0]})
        except Exception:
            pass

        logger.info(f"[NET] local info: {hostname}({local_ip}) {len(arp_entries)} ARP entries")
        return {
            "success":    True,
            "hostname":   hostname,
            "local_ip":   local_ip,
            "arp_entries": arp_entries[:20],    # Cap at 20
            "device_count": len(arp_entries),
        }

    except Exception as e:
        logger.error(f"[NET] local info error: {e}")
        return {"success": False, "error": str(e)}


def run_network_scan(target: str) -> dict:
    """Full scan: ping + port scan + network info."""
    results = {}
    try:
        target = _sanitize_ip(target)
        results["ping"]    = ping_host(target)
        results["ports"]   = scan_open_ports(target)
        results["local"]   = get_local_network_info()
        results["target"]  = target
        results["success"] = True
    except ValueError as e:
        results = {"success": False, "error": str(e)}
    return results


class NetworkAgent:
    """SA-11: Network analysis & lightweight security recon."""

    # IP / hostname extraction patterns
    _IP_PATTERN = re.compile(
        r'\b(?:(?:\d{1,3}\.){3}\d{1,3}'       # IPv4
        r'|localhost'                           # localhost
        r'|(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}' # hostname
        r')\b'
    )

    def extract_target(self, message: str) -> str:
        """Extract IP/hostname from user message."""
        m = self._IP_PATTERN.search(message)
        return m.group(0) if m else "127.0.0.1"   # Default: local

    def build_speak(self, result: dict) -> str:
        """Build ONE professional Hinglish TTS sentence from scan result."""
        target = result.get("target", "target")
        ping   = result.get("ping", {})
        ports  = result.get("ports", {})
        local  = result.get("local", {})

        if not result.get("success"):
            err = result.get("error", "unknown error")
            return f"Boss, network scan nahi ho paya: {err[:60]}"

        # Ping result
        if ping.get("reachable"):
            lat = ping.get("latency_ms")
            ping_line = f"{target} reachable hai" + (f", latency {lat}ms" if lat else "")
        else:
            ping_line = f"{target} respond nahi kar raha"

        # Open ports
        open_ports = ports.get("open_ports", [])
        if open_ports:
            port_str = ", ".join(str(p) for p in open_ports[:5])
            port_line = f"Open ports: {port_str}"
        else:
            port_line = "Koi open port nahi mila"

        # Devices
        dev_count = local.get("device_count", 0)
        dev_line  = f"{dev_count} devices network par hain" if dev_count else ""

        # Security assessment
        risky_ports = [p for p in open_ports if p in [23, 21, 3389, 445]]
        if risky_ports:
            security = f"Warning: risky ports khule hain ({', '.join(str(p) for p in risky_ports)})!"
        elif open_ports:
            security = "Network secure lag raha hai."
        else:
            security = "Connection secure hai."

        parts = [p for p in [ping_line, port_line, dev_line, security] if p]
        return f"Boss, network scan complete. {'. '.join(parts)}."

    def handle(self, message: str) -> dict:
        """Main entry point from router."""
        target = self.extract_target(message)
        logger.info(f"[NET] handle(): target={target}")

        # Check if it is a local scan or quick ping request
        msg_lower = message.lower()
        if any(k in msg_lower for k in ["arp", "local network", "devices", "local scan", "ghar ka network"]):
            # Local network only
            local = get_local_network_info()
            dev_count = local.get("device_count", 0)
            local_ip  = local.get("local_ip", "unknown")
            speak = (
                f"Boss, local network mein {dev_count} devices active hain. "
                f"Aapka IP address {local_ip} hai."
                if local.get("success") else
                "Boss, local network info nahi mili."
            )
            return {
                "success": local.get("success", False),
                "action":  "local_scan",
                "target":  local_ip,
                "local":   local,
                "speak":   speak,
            }

        result = run_network_scan(target)
        speak  = self.build_speak(result)

        return {
            "success": result.get("success", False),
            "action":  "network_scan",
            "target":  target,
            "result":  result,
            "speak":   speak,
        }
