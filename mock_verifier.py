"""
mock_verifier.py

A fully local, in-memory OTP verification service.

This module simulates a realistic OTP (One-Time Password) login endpoint,
including common defensive controls found in production systems:

  * Attempt-based account lockout
  * Sliding-window rate limiting

It performs NO network calls, stores NO data outside this process, and is
never exposed to the public internet by this application. It exists solely
so the dashboard has a safe, authorized target to exercise automated test
simulations against.
"""

import random
import threading
import time


class MockOTPVerifier:
    """Thread-safe, in-memory mock OTP verification backend."""

    def __init__(
        self,
        otp_length: int = 4,
        max_attempts: int = 500,
        lockout_seconds: float = 1.0,
        rate_limit_count: int = 200,
        rate_limit_window: float = 1.0,
    ):
        self._lock = threading.Lock()
        self.otp_length = otp_length
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self.rate_limit_count = rate_limit_count
        self.rate_limit_window = rate_limit_window
        self.lockout_enabled = True
        self.rate_limit_enabled = True

        self.secret_code = ""
        self.failed_attempts = 0
        self.locked_until = 0.0
        self.lockout_events = 0
        self._request_log = []

        self.reset(regenerate_secret=True)

    # ------------------------------------------------------------------
    # State management
    # ------------------------------------------------------------------
    def reset(self, regenerate_secret: bool = True) -> None:
        with self._lock:
            if regenerate_secret:
                self.secret_code = "".join(
                    random.choices("0123456789", k=self.otp_length)
                )
            self.failed_attempts = 0
            self.locked_until = 0.0
            self.lockout_events = 0
            self._request_log = []

    def configure(
        self,
        max_attempts=None,
        lockout_seconds=None,
        rate_limit_count=None,
        rate_limit_window=None,
        lockout_enabled=None,
        rate_limit_enabled=None,
    ) -> None:
        with self._lock:
            if max_attempts is not None:
                self.max_attempts = max(1, int(max_attempts))
            if lockout_seconds is not None:
                self.lockout_seconds = max(0.0, float(lockout_seconds))
            if rate_limit_count is not None:
                self.rate_limit_count = max(1, int(rate_limit_count))
            if rate_limit_window is not None:
                self.rate_limit_window = max(0.05, float(rate_limit_window))
            if lockout_enabled is not None:
                self.lockout_enabled = bool(lockout_enabled)
            if rate_limit_enabled is not None:
                self.rate_limit_enabled = bool(rate_limit_enabled)

    # ------------------------------------------------------------------
    # Core verification logic
    # ------------------------------------------------------------------
    def verify(self, otp: str) -> dict:
        now = time.time()
        with self._lock:
            if self.lockout_enabled and now < self.locked_until:
                return {
                    "status": "locked",
                    "message": "Account temporarily locked after repeated failures.",
                    "retry_after": round(self.locked_until - now, 2),
                }

            if self.rate_limit_enabled:
                window_start = now - self.rate_limit_window
                self._request_log = [t for t in self._request_log if t >= window_start]
                if len(self._request_log) >= self.rate_limit_count:
                    return {
                        "status": "rate_limited",
                        "message": "Request rate exceeds configured limit.",
                        "retry_after": round(self.rate_limit_window, 2),
                    }
                self._request_log.append(now)

            if otp == self.secret_code:
                self.failed_attempts = 0
                return {"status": "success", "message": "OTP verified successfully."}

            self.failed_attempts += 1
            if self.lockout_enabled and self.failed_attempts >= self.max_attempts:
                self.locked_until = now + self.lockout_seconds
                self.failed_attempts = 0
                self.lockout_events += 1
                return {
                    "status": "blocked",
                    "message": "Maximum failed attempts exceeded. Lockout triggered.",
                    "retry_after": self.lockout_seconds,
                }

            return {"status": "fail", "message": "Invalid OTP."}

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "otp_length": self.otp_length,
                "max_attempts": self.max_attempts,
                "lockout_seconds": self.lockout_seconds,
                "rate_limit_count": self.rate_limit_count,
                "rate_limit_window": self.rate_limit_window,
                "lockout_enabled": self.lockout_enabled,
                "rate_limit_enabled": self.rate_limit_enabled,
                "lockout_events": self.lockout_events,
                "currently_locked": time.time() < self.locked_until,
            }
