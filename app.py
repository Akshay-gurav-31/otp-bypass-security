"""
app.py

OTP Security Testing Dashboard - Flask application entry point.

Runs a single Flask process that serves:
  * The dashboard UI
  * A bundled local mock OTP verification endpoint (the only authorized
    test target for this tool)
  * A JSON API used by the dashboard to configure, start, pause, resume,
    stop and monitor test sessions, and to export results.

Security boundary
------------------
Automated OTP test sessions started from this dashboard are only ever
permitted to target http://127.0.0.1 or http://localhost. Any other host
is rejected both client-side and server-side. This tool is a local,
educational/defensive OTP-security simulator - it does not perform
brute-force automation against third-party or live systems.
"""

import os
from urllib.parse import urlparse

from flask import Flask, Response, jsonify, render_template, request

from engine import TestEngine
from mock_verifier import MockOTPVerifier

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

mock_verifier = MockOTPVerifier()
engine = TestEngine(mock_verifier)

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


def is_allowed_target(url: str) -> bool:
    """Only loopback HTTP(S) targets are permitted test endpoints."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return parsed.hostname in ALLOWED_HOSTS


# ----------------------------------------------------------------------
# UI
# ----------------------------------------------------------------------
@app.route("/")
def index():
    default_target = request.host_url.rstrip("/") + "/mock/verify"
    return render_template("index.html", default_target=default_target)


# ----------------------------------------------------------------------
# Bundled local mock OTP verification endpoint (the authorized target)
# ----------------------------------------------------------------------
@app.route("/mock/verify", methods=["POST"])
def mock_verify():
    data = request.get_json(silent=True) or {}
    otp = str(data.get("otp", "")).strip()
    if not otp.isdigit() or len(otp) != mock_verifier.otp_length:
        return jsonify({"status": "error", "message": "Malformed OTP payload."}), 400
    result = mock_verifier.verify(otp)
    return jsonify(result), 200


@app.route("/api/mock/reset", methods=["POST"])
def mock_reset():
    mock_verifier.reset(regenerate_secret=True)
    return jsonify({"ok": True, "message": "Mock verifier reset; new OTP generated."})


@app.route("/api/mock/snapshot")
def mock_snapshot():
    return jsonify(mock_verifier.snapshot())


# ----------------------------------------------------------------------
# Target validation
# ----------------------------------------------------------------------
@app.route("/api/target/validate", methods=["POST"])
def validate_target():
    data = request.get_json(silent=True) or {}
    url = data.get("target_url", "")
    if is_allowed_target(url):
        return jsonify({"ok": True})
    return (
        jsonify(
            {
                "ok": False,
                "message": "Only the bundled local mock endpoint (127.0.0.1 / "
                "localhost) is permitted as a test target.",
            }
        ),
        400,
    )


# ----------------------------------------------------------------------
# Test session control
# ----------------------------------------------------------------------
@app.route("/api/test/start", methods=["POST"])
def start_test():
    if engine.is_running():
        return jsonify({"ok": False, "message": "A test session is already running."}), 409

    data = request.get_json(silent=True) or {}
    target_url = data.get("target_url", "")
    if not is_allowed_target(target_url):
        return (
            jsonify(
                {"ok": False, "message": "Target must be the local mock verification endpoint."}
            ),
            400,
        )

    try:
        concurrency = int(data.get("concurrency", 1))
        delay_ms = float(data.get("delay_ms", 0))
        max_cases = max(1, min(int(data.get("max_cases", 10000)), 10000))
        max_attempts = int(data.get("max_attempts", mock_verifier.max_attempts))
        lockout_seconds = float(data.get("lockout_seconds", mock_verifier.lockout_seconds))
        rate_limit_count = int(data.get("rate_limit_count", mock_verifier.rate_limit_count))
        rate_limit_window = float(data.get("rate_limit_window", mock_verifier.rate_limit_window))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Invalid numeric configuration."}), 400

    if concurrency < 1 or concurrency > 25:
        return jsonify({"ok": False, "message": "Concurrency must be between 1 and 25."}), 400
    if delay_ms < 0:
        return jsonify({"ok": False, "message": "Delay cannot be negative."}), 400

    mock_verifier.configure(
        max_attempts=max_attempts,
        lockout_seconds=lockout_seconds,
        rate_limit_count=rate_limit_count,
        rate_limit_window=rate_limit_window,
        lockout_enabled=bool(data.get("lockout_enabled", True)),
        rate_limit_enabled=bool(data.get("rate_limit_enabled", True)),
    )
    if bool(data.get("reset_secret", True)):
        mock_verifier.reset(regenerate_secret=True)

    config = {
        "target_url": target_url,
        "concurrency": concurrency,
        "delay_ms": delay_ms,
        "max_cases": max_cases,
        "shuffle": bool(data.get("shuffle", False)),
        "stop_on_success": bool(data.get("stop_on_success", True)),
    }

    try:
        engine.start(config)
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 409

    return jsonify({"ok": True})


@app.route("/api/test/pause", methods=["POST"])
def pause_test():
    engine.pause()
    return jsonify({"ok": True})


@app.route("/api/test/resume", methods=["POST"])
def resume_test():
    engine.resume()
    return jsonify({"ok": True})


@app.route("/api/test/stop", methods=["POST"])
def stop_test():
    engine.stop()
    return jsonify({"ok": True})


@app.route("/api/test/status")
def test_status():
    status = engine.get_status()
    status["mock_snapshot"] = mock_verifier.snapshot()
    return jsonify(status)


@app.route("/api/test/logs")
def test_logs():
    since = request.args.get("since", default=0, type=int)
    logs = engine.get_logs(since)
    return jsonify({"logs": logs, "next_since": since + len(logs)})


# ----------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------
@app.route("/api/export/json")
def export_json():
    payload = engine.export_json()
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=otp_test_results.json"},
    )


@app.route("/api/export/csv")
def export_csv():
    payload = engine.export_csv()
    return Response(
        payload,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=otp_test_results.csv"},
    )


@app.errorhandler(404)
def not_found(_exc):
    return jsonify({"ok": False, "message": "Not found."}), 404


@app.errorhandler(500)
def server_error(_exc):
    return jsonify({"ok": False, "message": "Internal server error."}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
