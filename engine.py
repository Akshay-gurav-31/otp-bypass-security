"""
engine.py

Background test execution engine. Runs OTP test cases against the
configured (locally-validated) target endpoint using a pool of worker
threads, without ever blocking a Flask request handler.

The engine exposes thread-safe methods for starting, pausing, resuming,
stopping, and polling the status of a test session, plus CSV/JSON export
of collected results.
"""

import csv
import io
import json
import queue
import random
import threading
import time

import requests

MAX_LOG_ENTRIES = 5000


class TestEngine:
    def __init__(self, mock_verifier):
        self.mock_verifier = mock_verifier
        self._lock = threading.RLock()
        self._reset_state()

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------
    def _reset_state(self):
        self.status = "idle"  # idle | running | paused | stopped | completed
        self.logs = []
        self.results = []
        self.total_cases = 0
        self.completed = 0
        self.success_count = 0
        self.fail_count = 0
        self.blocked_count = 0
        self.rate_limited_count = 0
        self.error_count = 0
        self.start_time = None
        self.end_time = None
        self.latencies = []
        self.found_otp = None
        self.config = {}

        self._pause_event = threading.Event()
        self._pause_event.set()
        self._stop_event = threading.Event()
        self._threads = []
        self._queue = None

    def _log(self, message, level="info"):
        entry = {"time": time.time(), "level": level, "message": message}
        with self._lock:
            self.logs.append(entry)
            if len(self.logs) > MAX_LOG_ENTRIES:
                self.logs = self.logs[-MAX_LOG_ENTRIES:]

    def is_running(self):
        return self.status in ("running", "paused")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self, config: dict):
        if self.is_running():
            raise RuntimeError("A test session is already running.")

        self._reset_state()
        self.config = dict(config)

        target_url = config["target_url"]
        max_cases = max(1, min(int(config.get("max_cases", 10000)), 10000))
        shuffle = bool(config.get("shuffle", False))
        concurrency = max(1, min(int(config.get("concurrency", 1)), 25))
        delay_ms = max(0.0, float(config.get("delay_ms", 0)))
        stop_on_success = bool(config.get("stop_on_success", True))

        otps = [f"{i:04d}" for i in range(10000)][:max_cases]
        if shuffle:
            random.shuffle(otps)

        self.total_cases = len(otps)
        self._queue = queue.Queue()
        for otp in otps:
            self._queue.put(otp)

        self.status = "running"
        self.start_time = time.time()
        self._log(
            f"Session started -> target={target_url} cases={self.total_cases} "
            f"concurrency={concurrency} delay={delay_ms}ms"
        )

        for _ in range(concurrency):
            t = threading.Thread(
                target=self._worker,
                args=(target_url, delay_ms, stop_on_success),
                daemon=True,
            )
            self._threads.append(t)
            t.start()

        threading.Thread(target=self._monitor, daemon=True).start()

    def _worker(self, target_url, delay_ms, stop_on_success):
        session = requests.Session()
        while True:
            if self._stop_event.is_set():
                return
            self._pause_event.wait()
            if self._stop_event.is_set():
                return

            try:
                otp = self._queue.get_nowait()
            except queue.Empty:
                return

            t0 = time.time()
            status = "error"
            message = ""
            try:
                resp = session.post(target_url, json={"otp": otp}, timeout=5)
                latency_ms = (time.time() - t0) * 1000
                data = resp.json()
                status = data.get("status", "error")
                message = data.get("message", "")
            except requests.RequestException as exc:
                latency_ms = (time.time() - t0) * 1000
                message = f"Request failed: {exc}"
            except ValueError:
                latency_ms = (time.time() - t0) * 1000
                message = "Malformed response from target."

            with self._lock:
                self.completed += 1
                self.latencies.append(latency_ms)
                if status == "success":
                    self.success_count += 1
                    self.found_otp = otp
                elif status == "fail":
                    self.fail_count += 1
                elif status in ("blocked", "locked"):
                    self.blocked_count += 1
                elif status == "rate_limited":
                    self.rate_limited_count += 1
                else:
                    self.error_count += 1

                self.results.append(
                    {
                        "otp": otp,
                        "status": status,
                        "message": message,
                        "latency_ms": round(latency_ms, 2),
                        "timestamp": time.time(),
                    }
                )

            if status == "success":
                self._log(f"OTP {otp} -> SUCCESS (correct code identified).", "success")
                if stop_on_success:
                    self._stop_event.set()
                    return
            elif status in ("blocked", "locked"):
                self._log(f"OTP {otp} -> BLOCKED ({message})", "warn")
            elif status == "rate_limited":
                self._log(f"OTP {otp} -> RATE LIMITED ({message})", "warn")
            elif status == "error":
                self._log(f"OTP {otp} -> ERROR ({message})", "error")

            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)

    def _monitor(self):
        for t in self._threads:
            t.join()
        with self._lock:
            if self.status != "stopped":
                self.status = "completed"
            self.end_time = self.end_time or time.time()
        if self.found_otp and self.config.get("stop_on_success", True):
            self._log("Session completed - target OTP identified, remaining cases skipped.")
        else:
            self._log("Session completed - all queued cases processed.")

    def pause(self):
        if self.status == "running":
            self._pause_event.clear()
            self.status = "paused"
            self._log("Session paused by operator.")

    def resume(self):
        if self.status == "paused":
            self._pause_event.set()
            self.status = "running"
            self._log("Session resumed by operator.")

    def stop(self):
        if self.is_running():
            self._stop_event.set()
            self._pause_event.set()
            self.status = "stopped"
            self.end_time = time.time()
            self._log("Session stopped by operator.")

    # ------------------------------------------------------------------
    # Reporting
    # ------------------------------------------------------------------
    def get_status(self):
        with self._lock:
            elapsed = 0.0
            if self.start_time:
                elapsed = (self.end_time or time.time()) - self.start_time
            avg_latency = sum(self.latencies) / len(self.latencies) if self.latencies else 0
            throughput = self.completed / elapsed if elapsed > 0 else 0
            return {
                "status": self.status,
                "total_cases": self.total_cases,
                "completed": self.completed,
                "success_count": self.success_count,
                "fail_count": self.fail_count,
                "blocked_count": self.blocked_count,
                "rate_limited_count": self.rate_limited_count,
                "error_count": self.error_count,
                "found_otp": self.found_otp,
                "elapsed_seconds": round(elapsed, 2),
                "avg_latency_ms": round(avg_latency, 2),
                "min_latency_ms": round(min(self.latencies), 2) if self.latencies else 0,
                "max_latency_ms": round(max(self.latencies), 2) if self.latencies else 0,
                "throughput_per_sec": round(throughput, 2),
                "progress_pct": round((self.completed / self.total_cases) * 100, 2)
                if self.total_cases
                else 0,
            }

    def get_logs(self, since: int = 0):
        with self._lock:
            return self.logs[since:]

    def export_json(self) -> str:
        with self._lock:
            payload = {"summary": self.get_status(), "results": list(self.results)}
        return json.dumps(payload, indent=2)

    def export_csv(self) -> str:
        with self._lock:
            results = list(self.results)
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf, fieldnames=["otp", "status", "message", "latency_ms", "timestamp"]
        )
        writer.writeheader()
        for row in results:
            writer.writerow(row)
        return buf.getvalue()
