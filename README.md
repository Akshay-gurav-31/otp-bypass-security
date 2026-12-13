# OTP Security Testing Dashboard

A local, self-contained Flask application for evaluating how an OTP
verification endpoint's defenses (account lockout, rate limiting) hold up
against automated guessing — run entirely against a **bundled mock OTP
server**, never against a live or third-party system.

![status](https://img.shields.io/badge/python-3.10%2B-blue) ![status](https://img.shields.io/badge/flask-3.x-black)

---

## 1. Security boundary (read this first)

This tool is intentionally restricted:

- Automated test sessions can **only** target `http://127.0.0.1` or
  `http://localhost`. The target URL is validated both in the browser and
  on the server before any test session starts.
- The "target" is a mock OTP verifier that runs **inside this same Flask
  process**, in memory. It is not a real authentication system and makes
  no external calls.
- There is no code path in this project that sends OTP-guessing traffic to
  any external host. It is a sandbox for understanding and tuning
  lockout/rate-limit defenses, suitable for teaching, demos, and
  pre-production defense tuning.

If you need to test a *real* system's OTP flow, do so only with written
authorization, through that system's own authorized security-testing
process — not with this tool.

---

## 2. What it does

- Generates the full space of 10,000 four-digit OTP codes (`0000`–`9999`).
- Runs them (or a subset) against the local mock verifier using a pool of
  background worker threads — the Flask server itself never blocks.
- The mock verifier enforces two configurable defenses:
  - **Lockout**: after *N* consecutive failed attempts, the verifier
    rejects all requests for a cooldown period.
  - **Rate limiting**: a sliding-window cap on requests per second.
- Tracks, in real time: completed / success / failed / blocked /
  rate-limited / error counts, response latency (min/avg/max), throughput,
  and elapsed time.
- Lets you **start, pause, resume, and stop** a session at any point.
- Streams a live, color-coded execution log.
- Produces an automatic plain-language **security assessment** of how
  effective the configured defenses were.
- Exports full results as **CSV** or **JSON**.

---

## 3. Project structure

```
otp-security-dashboard/
├── app.py                  # Flask app: routes, API, security-boundary checks
├── engine.py                # Background test engine (threaded, non-blocking)
├── mock_verifier.py          # In-memory mock OTP verifier (lockout + rate limit)
├── requirements.txt
├── example_config.json       # Example POST body for /api/test/start
├── README.md
├── templates/
│   └── index.html             # Dashboard markup (all 8 sections)
├── static/
│   ├── css/style.css          # Dark, minimal, developer-tool styling
│   └── js/dashboard.js        # UI logic, polling, charts, exports
└── sample_data/
    ├── sample_results.json    # A real captured 10,000-case run
    └── sample_results.csv
```

---

## 4. Requirements

- Python 3.10 or newer
- pip

Dependencies (see `requirements.txt`):

```
Flask==3.0.3
requests==2.32.3
```

---

## 5. Installation & running — Windows

1. **Install Python 3.10+** from [python.org](https://www.python.org/downloads/)
   if you don't already have it. During install, tick **"Add Python to PATH"**.

2. **Open PowerShell or Command Prompt** and navigate to the project folder:

   ```powershell
   cd path\to\otp-security-dashboard
   ```

3. **Create and activate a virtual environment** (recommended):

   ```powershell
   python -m venv venv
   venv\Scripts\activate
   ```

4. **Install dependencies:**

   ```powershell
   pip install -r requirements.txt
   ```

5. **Run the app (single command):**

   ```powershell
   python app.py
   ```

6. **Open your browser** to:

   ```
   http://127.0.0.1:5000
   ```

That's it — the dashboard, the API, and the mock OTP server all run from
this one process. To stop it, press `Ctrl+C` in the terminal.

> Windows note: the app binds to `127.0.0.1` (loopback) by default, so no
> firewall prompt should appear. If you see a Windows Defender Firewall
> prompt anyway, it's safe to allow access on **private networks**.

---

## 6. Installation & running — macOS / Linux

```bash
cd otp-security-dashboard
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

Then open `http://127.0.0.1:5000`.

---

## 7. Using the dashboard

1. **Overview** — summary metrics and a quick-start guide.
2. **Target Configuration** — the test target field is pre-filled with the
   bundled mock endpoint; "Validate Endpoint" confirms it's allowed, and
   "Reset Mock OTP" generates a fresh random secret code.
3. **Test Configuration** — set how many of the 10,000 cases to run,
   concurrency (parallel workers), delay between requests, order
   (sequential or randomized), and whether to stop automatically once the
   correct OTP is found. Below that, configure the mock verifier's own
   defenses: lockout threshold/duration and rate-limit threshold/window.
4. **Execution Progress** — Start / Pause / Resume / Stop controls, a live
   progress bar, throughput, and the discovered OTP (if found).
5. **Live Logs** — a real-time, color-coded log console.
6. **Test Statistics** — outcome distribution, latency stats, and a
   detailed counter table.
7. **Security Analysis** — an automatically generated plain-language
   verdict on how well the configured defenses performed, with
   recommendations.
8. **Export Results** — download the full result set as CSV or JSON, plus
   a quick on-screen preview of the most recent results.

### Typical first run

- Leave the target field as-is (it already points at the bundled mock
  server).
- Leave defaults in Test Configuration (10,000 cases, concurrency 10).
- Go to **Execution Progress** and click **Start**.
- Watch the progress bar, logs, and statistics update roughly twice a
  second. A full 10,000-case run with default settings typically finishes
  in well under a minute on a modern machine.

---

## 8. API reference (used internally by the UI; also usable directly)

| Method | Endpoint                 | Purpose                                      |
|--------|---------------------------|-----------------------------------------------|
| GET    | `/`                       | Dashboard UI                                  |
| POST   | `/mock/verify`            | The bundled mock OTP verification endpoint    |
| POST   | `/api/mock/reset`         | Regenerate the mock verifier's secret OTP     |
| GET    | `/api/mock/snapshot`      | Current mock verifier configuration/state     |
| POST   | `/api/target/validate`    | Validate a target URL (must be loopback)      |
| POST   | `/api/test/start`         | Start a test session (see `example_config.json`) |
| POST   | `/api/test/pause`         | Pause the running session                     |
| POST   | `/api/test/resume`        | Resume a paused session                       |
| POST   | `/api/test/stop`          | Stop the session                              |
| GET    | `/api/test/status`        | Current progress/statistics snapshot          |
| GET    | `/api/test/logs?since=N`  | Log entries since index `N`                   |
| GET    | `/api/export/json`        | Download full results as JSON                 |
| GET    | `/api/export/csv`         | Download full results as CSV                  |

Example (PowerShell, using `curl.exe`):

```powershell
curl.exe -X POST http://127.0.0.1:5000/api/test/start `
  -H "Content-Type: application/json" `
  -d '{\"target_url\":\"http://127.0.0.1:5000/mock/verify\",\"max_cases\":1000,\"concurrency\":5}'
```

---

## 9. Design notes

- **Non-blocking by design**: all test execution happens on background
  `threading.Thread` workers reading from a shared queue; Flask request
  handlers only ever read/write small, lock-protected state and return
  immediately. The dashboard polls `/api/test/status` and `/api/test/logs`
  roughly every 400ms while a session is active.
- **Thread safety**: the engine and mock verifier each guard their shared
  state with an `RLock`, since some internal calls (e.g. export building a
  summary) call back into other locked methods.
- **No hardcoded secrets**: the mock OTP is generated randomly at startup
  and on every "Reset Mock OTP" / session start (configurable), using
  Python's `random` module for test-data generation (not used for any
  cryptographic purpose).
- **Input validation**: all numeric configuration from the UI is parsed
  and range-checked server-side before a session starts; the target URL is
  validated against a loopback allow-list on every session start, not just
  on explicit "Validate" clicks.

---

## 10. Verified test run included

`sample_data/sample_results.json` and `sample_data/sample_results.csv`
contain the real output of a full 10,000-case run executed during
development (concurrency 10, lockout after 500 failed attempts with a 1s
cooldown, rate limit of 300 requests/second):

```
completed: 10000 / 10000
success:         1
failed:        2757
blocked:       3973   (lockout triggered 5 times)
rate limited:  3269
errors:           0
elapsed:      11.62s
avg latency:  11.59 ms
```

This demonstrates the defenses meaningfully slowing automated guessing
(roughly 72% of requests were blocked or rate-limited) while the dashboard
still correctly identified the true OTP (`2371`) among the full space.

---

## 11. Troubleshooting

- **"Address already in use"** — another process is already using port
  5000. Either stop it, or run with a different port:
  `PORT=5050 python app.py` (macOS/Linux) or
  `set PORT=5050 && python app.py` (Windows cmd).
- **"Only the bundled local mock endpoint... is permitted"** — you edited
  the Target URL to something other than `127.0.0.1`/`localhost`. This is
  enforced intentionally; point it back at the pre-filled mock endpoint.
- **Nothing happens when I click Start** — open your browser's developer
  console for errors, and confirm the Flask process is still running in
  your terminal.

---

## 12. License / intended use

Provided for educational and authorized security-testing purposes only.
You are responsible for ensuring any use of this tool complies with
applicable law and with the policies of any environment you run it in.
