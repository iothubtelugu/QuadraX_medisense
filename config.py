"""Configuration and local network helpers for MediSense AI 2.0."""

from __future__ import annotations

import os
import socket
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("MEDISENSE_DATA_DIR", str(BASE_DIR / "data")))
STATIC_DIR = BASE_DIR / "static"

SERVER_HOST = os.getenv("HOST", "0.0.0.0")
SERVER_PORT = int(os.getenv("PORT") or os.getenv("MEDISENSE_PORT") or "8000")

CAPACITY = 36

DEFAULT_SCHEDULES: List[Dict[str, Any]] = [
    {"slot": 1, "medicine": "Metformin", "time": "09:00", "enabled": True},
    {"slot": 2, "medicine": "Amlodipine", "time": "13:00", "enabled": True},
    {"slot": 3, "medicine": "Atorvastatin", "time": "18:00", "enabled": True},
    {"slot": 4, "medicine": "Aspirin", "time": "21:00", "enabled": True},
]

DEFAULT_SETTINGS: Dict[str, Any] = {
    "reminder_timeout_sec": 15,
    "dispensing_timeout_sec": 8,
    "buzzer_enabled": True,
    "led_enabled": True,
    "demo_mode": True,
    "operating_mode": "SIMULATION",  # Default software-only digital twin mode
    "esp32_base_url": "http://192.168.4.1",
    # MediSense AI 2.0 Accessibility & Personalization preferences
    "language": "en",  # "en" or "te"
    "large_font": False,
    "high_contrast": False,
    "audio_notifications": True,
    "visual_notifications": True,
}


def get_local_ip() -> str:
    """Detect the laptop's local LAN IPv4 address without requiring internet access."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.2)
        try:
            # UDP route selection only. No datagram is sent to the documentation address.
            sock.connect(("192.0.2.1", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        finally:
            sock.close()
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        ip = socket.gethostbyname(hostname)
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass

    return "127.0.0.1"
