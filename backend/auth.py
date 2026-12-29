"""Local Caregiver Demo Access Control for MediSense AI 2.1.

IMPORTANT: Prototype demonstration access control only — NOT production healthcare authentication.
Credentials are kept strictly on the backend (never hardcoded into frontend JavaScript).
"""

from __future__ import annotations

import hmac
import os
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, Optional


class DemoAuthManager:
    """Manages local demo caregiver PIN sign-in, session lock, timeout, and logout."""

    def __init__(self, session_timeout_min: int = 30) -> None:
        self._demo_username: str = os.getenv("MEDISENSE_DEMO_USER", "caregiver").strip()
        self._demo_pin: str = os.getenv("MEDISENSE_DEMO_PIN", "2026").strip()
        self.session_timeout_min: int = max(1, session_timeout_min)

        # Default demo session starts unlocked so judges can immediately inspect /dashboard
        self._authenticated: bool = True
        self._locked: bool = False
        self._active_user: Optional[str] = self._demo_username
        self._token: Optional[str] = secrets.token_hex(16)
        self._expires_at: Optional[datetime] = datetime.now() + timedelta(minutes=self.session_timeout_min)
        self._last_login_at: Optional[str] = datetime.now().isoformat(timespec="seconds")

    def _check_expiry(self) -> None:
        if self._authenticated and self._expires_at and datetime.now() > self._expires_at:
            self._locked = True

    def login(self, username: str, pin: str) -> Dict[str, Any]:
        u = str(username or "").strip()
        p = str(pin or "").strip()
        if not u or not p:
            return {"ok": False, "error": "Username and 4-digit PIN are required."}
        if len(p) != 4 or not p.isdigit():
            return {"ok": False, "error": "PIN must be exactly 4 digits."}

        user_ok = hmac.compare_digest(u.lower().encode(), self._demo_username.lower().encode())
        pin_ok = hmac.compare_digest(p.encode(), self._demo_pin.encode())
        if not (user_ok and pin_ok):
            return {"ok": False, "error": "Invalid demo caregiver username or 4-digit PIN."}

        self._authenticated = True
        self._locked = False
        self._active_user = self._demo_username
        self._token = secrets.token_hex(16)
        self._expires_at = datetime.now() + timedelta(minutes=self.session_timeout_min)
        self._last_login_at = datetime.now().isoformat(timespec="seconds")
        return {"ok": True, "session": self.status()}

    def judge_quick_login(self) -> Dict[str, Any]:
        """Convenient one-click judge demo unlock using backend demo credentials."""
        return self.login(self._demo_username, self._demo_pin)

    def lock(self) -> Dict[str, Any]:
        self._locked = True
        return {"ok": True, "session": self.status()}

    def logout(self) -> Dict[str, Any]:
        self._authenticated = False
        self._locked = True
        self._active_user = None
        self._token = None
        self._expires_at = None
        return {"ok": True, "session": self.status()}

    def touch(self) -> None:
        if self._authenticated and not self._locked:
            self._expires_at = datetime.now() + timedelta(minutes=self.session_timeout_min)

    def status(self) -> Dict[str, Any]:
        self._check_expiry()
        return {
            "authenticated": self._authenticated and not self._locked,
            "locked": self._locked,
            "username": self._active_user or self._demo_username,
            "session_timeout_min": self.session_timeout_min,
            "expires_at": self._expires_at.isoformat(timespec="seconds") if self._expires_at else None,
            "last_login_at": self._last_login_at,
            "demo_access_notice": "Local prototype demo access only — not production healthcare authentication.",
        }
