(function () {
  "use strict";

  const SECTION_TITLES = {
    overview: ["Overview", "Local, authorized OTP defense-testing environment"],
    target: ["Target Configuration", "Configure and validate the authorized test endpoint"],
    testconfig: ["Test Configuration", "Simulation parameters and defensive controls"],
    progress: ["Execution Progress", "Start, pause, resume and stop test sessions"],
    logs: ["Live Logs", "Real-time execution log stream"],
    stats: ["Test Statistics", "Outcome distribution and latency measurements"],
    security: ["Security Analysis", "Automated assessment of observed defenses"],
    export: ["Export Results", "Download full test results"],
  };

  let logsSince = 0;
  let pollTimer = null;
  let isPolling = false;

  // ------------------------------------------------------------------
  // Navigation
  // ------------------------------------------------------------------
  function initNav() {
    const items = document.querySelectorAll(".nav-item");
    items.forEach((item) => {
      item.addEventListener("click", () => {
        items.forEach((i) => i.classList.remove("active"));
        item.classList.add("active");
        const section = item.dataset.section;
        document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
        document.getElementById("panel-" + section).classList.add("active");
        const [title, sub] = SECTION_TITLES[section];
        document.getElementById("section-title").textContent = title;
        document.getElementById("section-sub").textContent = sub;
      });
    });
  }

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------
  async function postJSON(url, body) {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try {
      data = await resp.json();
    } catch (e) {
      data = { ok: false, message: "Unexpected response from server." };
    }
    return { ok: resp.ok && data.ok !== false, status: resp.status, data };
  }

  async function getJSON(url) {
    const resp = await fetch(url);
    return resp.json();
  }

  function fmtTime(ts) {
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour12: false }) + "." + String(d.getMilliseconds()).padStart(3, "0");
  }

  function setInlineStatus(el, message, type) {
    el.textContent = message;
    el.classList.remove("ok", "error");
    if (type) el.classList.add(type);
  }

  // ------------------------------------------------------------------
  // Target configuration
  // ------------------------------------------------------------------
  function initTarget() {
    document.getElementById("btn-validate-target").addEventListener("click", async () => {
      const url = document.getElementById("target-url").value.trim();
      const result = document.getElementById("target-validate-result");
      const res = await postJSON("/api/target/validate", { target_url: url });
      if (res.ok) {
        setInlineStatus(result, "Endpoint is valid and authorized.", "ok");
      } else {
        setInlineStatus(result, res.data.message || "Endpoint rejected.", "error");
      }
    });

    document.getElementById("btn-reset-mock").addEventListener("click", async () => {
      await postJSON("/api/mock/reset", {});
      const result = document.getElementById("target-validate-result");
      setInlineStatus(result, "Mock OTP regenerated.", "ok");
      refreshMockSnapshot();
    });
  }

  async function refreshMockSnapshot() {
    try {
      const snap = await getJSON("/api/mock/snapshot");
      document.getElementById("mk-length").textContent = snap.otp_length;
      document.getElementById("mk-maxattempts").textContent = snap.max_attempts + " attempts";
      document.getElementById("mk-lockoutsec").textContent = snap.lockout_seconds + "s";
      document.getElementById("mk-ratelimit").textContent =
        snap.rate_limit_count + " / " + snap.rate_limit_window + "s";
      document.getElementById("mk-locked").textContent = snap.currently_locked ? "Yes" : "No";
      document.getElementById("mk-events").textContent = snap.lockout_events;
    } catch (e) {
      /* non-fatal */
    }
  }

  // ------------------------------------------------------------------
  // Test configuration gathering
  // ------------------------------------------------------------------
  function gatherConfig() {
    return {
      target_url: document.getElementById("target-url").value.trim(),
      max_cases: parseInt(document.getElementById("cfg-maxcases").value, 10) || 10000,
      concurrency: parseInt(document.getElementById("cfg-concurrency").value, 10) || 1,
      delay_ms: parseFloat(document.getElementById("cfg-delay").value) || 0,
      shuffle: document.getElementById("cfg-order").value === "shuffle",
      stop_on_success: document.getElementById("cfg-stoponsuccess").checked,
      reset_secret: document.getElementById("cfg-resetsecret").checked,
      lockout_enabled: document.getElementById("cfg-lockout-enabled").checked,
      max_attempts: parseInt(document.getElementById("cfg-maxattempts").value, 10) || 500,
      lockout_seconds: parseFloat(document.getElementById("cfg-lockoutsec").value) || 1,
      rate_limit_enabled: document.getElementById("cfg-ratelimit-enabled").checked,
      rate_limit_count: parseInt(document.getElementById("cfg-ratelimitcount").value, 10) || 200,
      rate_limit_window: parseFloat(document.getElementById("cfg-ratelimitwindow").value) || 1.0,
    };
  }

  // ------------------------------------------------------------------
  // Controls
  // ------------------------------------------------------------------
  function initControls() {
    document.getElementById("btn-start").addEventListener("click", async () => {
      const cfg = gatherConfig();
      const msg = document.getElementById("control-message");
      const res = await postJSON("/api/test/start", cfg);
      if (res.ok) {
        setInlineStatus(msg, "Session started.", "ok");
        logsSince = 0;
        document.getElementById("log-console").innerHTML = "";
        startPolling();
      } else {
        setInlineStatus(msg, res.data.message || "Failed to start session.", "error");
      }
    });

    document.getElementById("btn-pause").addEventListener("click", () => postJSON("/api/test/pause", {}));
    document.getElementById("btn-resume").addEventListener("click", () => postJSON("/api/test/resume", {}));
    document.getElementById("btn-stop").addEventListener("click", () => postJSON("/api/test/stop", {}));

    document.getElementById("btn-clear-logs").addEventListener("click", () => {
      document.getElementById("log-console").innerHTML = "";
    });
  }

  function updateControlButtons(status) {
    const btnStart = document.getElementById("btn-start");
    const btnPause = document.getElementById("btn-pause");
    const btnResume = document.getElementById("btn-resume");
    const btnStop = document.getElementById("btn-stop");

    btnStart.disabled = status === "running" || status === "paused";
    btnPause.disabled = status !== "running";
    btnResume.disabled = status !== "paused";
    btnStop.disabled = !(status === "running" || status === "paused");
  }

  // ------------------------------------------------------------------
  // Polling: status + logs
  // ------------------------------------------------------------------
  function startPolling() {
    if (isPolling) return;
    isPolling = true;
    poll();
  }

  async function poll() {
    try {
      const status = await getJSON("/api/test/status");
      renderStatus(status);
      const logResp = await getJSON("/api/test/logs?since=" + logsSince);
      renderLogs(logResp.logs);
      logsSince = logResp.next_since;

      if (status.status === "running" || status.status === "paused") {
        pollTimer = setTimeout(poll, 400);
      } else {
        isPolling = false;
        pollTimer = null;
      }
    } catch (e) {
      isPolling = false;
    }
  }

  function renderStatus(s) {
    updateControlButtons(s.status);

    // global status
    const dot = document.getElementById("global-status-dot");
    const text = document.getElementById("global-status-text");
    dot.className = "status-dot";
    if (s.status === "running") { dot.classList.add("running"); text.textContent = "Running"; }
    else if (s.status === "paused") { dot.classList.add("paused"); text.textContent = "Paused"; }
    else if (s.status === "completed") { dot.classList.add("success"); text.textContent = "Completed"; }
    else if (s.status === "stopped") { dot.classList.add("stopped"); text.textContent = "Stopped"; }
    else { text.textContent = "Idle"; }

    document.getElementById("run-status-badge").textContent =
      s.status.charAt(0).toUpperCase() + s.status.slice(1);

    // overview
    document.getElementById("m-total").textContent = s.total_cases.toLocaleString();
    document.getElementById("m-completed").textContent = s.completed.toLocaleString();
    document.getElementById("m-progress-pct").textContent = s.progress_pct + "% progress";
    document.getElementById("m-elapsed").textContent = s.elapsed_seconds + "s";
    document.getElementById("m-throughput").textContent = s.throughput_per_sec + " req/s";
    document.getElementById("m-latency").textContent = s.avg_latency_ms + " ms";
    document.getElementById("m-success").textContent = s.success_count.toLocaleString();
    document.getElementById("m-fail").textContent = s.fail_count.toLocaleString();
    document.getElementById("m-blocked").textContent = s.blocked_count.toLocaleString();
    document.getElementById("m-ratelimited").textContent = s.rate_limited_count.toLocaleString();

    // progress panel
    document.getElementById("progress-bar-inner").style.width = s.progress_pct + "%";
    document.getElementById("progress-text").textContent = s.completed.toLocaleString() + " / " + s.total_cases.toLocaleString() + " cases";
    document.getElementById("progress-pct-text").textContent = s.progress_pct + "%";
    document.getElementById("p-throughput").textContent = s.throughput_per_sec + " req/s";
    document.getElementById("p-elapsed").textContent = s.elapsed_seconds + "s";
    document.getElementById("p-found").textContent = s.found_otp || "—";

    // stats panel
    document.getElementById("s-minlat").textContent = s.min_latency_ms + " ms";
    document.getElementById("s-avglat").textContent = s.avg_latency_ms + " ms";
    document.getElementById("s-maxlat").textContent = s.max_latency_ms + " ms";
    renderBarChart(s);
    renderStatsTable(s);

    // security panel
    if (s.mock_snapshot) {
      document.getElementById("sec-lockouts").textContent = s.mock_snapshot.lockout_events;
    }
    document.getElementById("sec-ratelimited").textContent = s.rate_limited_count.toLocaleString();
    document.getElementById("sec-blocked").textContent = s.blocked_count.toLocaleString();
    document.getElementById("sec-allowed").textContent = (s.fail_count + s.success_count).toLocaleString();
    renderSecurityAssessment(s);

    // export panel
    document.getElementById("export-count").textContent = s.completed.toLocaleString();

    // target panel mock state
    if (s.mock_snapshot) {
      document.getElementById("mk-maxattempts").textContent = s.mock_snapshot.max_attempts + " attempts";
      document.getElementById("mk-lockoutsec").textContent = s.mock_snapshot.lockout_seconds + "s";
      document.getElementById("mk-ratelimit").textContent =
        s.mock_snapshot.rate_limit_count + " / " + s.mock_snapshot.rate_limit_window + "s";
      document.getElementById("mk-locked").textContent = s.mock_snapshot.currently_locked ? "Yes" : "No";
      document.getElementById("mk-events").textContent = s.mock_snapshot.lockout_events;
    }
  }

  function renderBarChart(s) {
    const rows = [
      ["Success", s.success_count, "fill-success"],
      ["Failed", s.fail_count, "fill-fail"],
      ["Blocked", s.blocked_count, "fill-blocked"],
      ["Rate Limited", s.rate_limited_count, "fill-ratelimited"],
      ["Error", s.error_count, "fill-error"],
    ];
    const max = Math.max(1, ...rows.map((r) => r[1]));
    const container = document.getElementById("bar-chart");
    container.innerHTML = "";
    rows.forEach(([label, count, cls]) => {
      const pct = (count / max) * 100;
      const row = document.createElement("div");
      row.className = "bar-row";
      row.innerHTML =
        '<span class="label">' + label + '</span>' +
        '<span class="bar-track"><span class="bar-fill ' + cls + '" style="width:' + pct + '%"></span></span>' +
        '<span class="count">' + count.toLocaleString() + '</span>';
      container.appendChild(row);
    });
  }

  function renderStatsTable(s) {
    const total = s.completed || 1;
    const rows = [
      ["Success", s.success_count],
      ["Failed", s.fail_count],
      ["Blocked", s.blocked_count],
      ["Rate Limited", s.rate_limited_count],
      ["Error", s.error_count],
    ];
    const body = document.getElementById("stats-table-body");
    body.innerHTML = "";
    rows.forEach(([label, count]) => {
      const pct = ((count / total) * 100).toFixed(1);
      const tr = document.createElement("tr");
      tr.innerHTML = "<td>" + label + "</td><td>" + count.toLocaleString() + "</td><td>" + pct + "%</td>";
      body.appendChild(tr);
    });
  }

  function renderSecurityAssessment(s) {
    const assessment = document.getElementById("security-assessment");
    const recs = document.getElementById("security-recommendations");
    recs.innerHTML = "";

    if (s.completed === 0) {
      assessment.textContent = "Run a test session to generate an assessment.";
      return;
    }

    const blockedRatio = (s.blocked_count + s.rate_limited_count) / s.completed;
    let verdict;
    if (blockedRatio > 0.3) {
      verdict = "Strong defensive posture observed: a significant proportion of automated attempts were blocked or rate-limited, substantially reducing effective brute-force throughput.";
    } else if (blockedRatio > 0.05) {
      verdict = "Moderate defensive posture observed: some attempts triggered lockout or rate-limiting, but a large share of requests were still processed.";
    } else {
      verdict = "Weak defensive posture observed: very few attempts were blocked or rate-limited, meaning an attacker could exhaust the OTP space with minimal resistance.";
    }
    assessment.textContent = verdict;

    const items = [];
    if (s.mock_snapshot && !s.mock_snapshot.lockout_enabled) {
      items.push("Lockout simulation was disabled for this run — enabling it is strongly recommended in production.");
    }
    if (s.mock_snapshot && !s.mock_snapshot.rate_limit_enabled) {
      items.push("Rate limiting was disabled for this run — enabling it would reduce automated guessing throughput.");
    }
    if (s.avg_latency_ms < 5 && blockedRatio < 0.05) {
      items.push("Average response latency is very low with minimal blocking, which favors high-speed automated guessing. Consider adding deliberate response delay.");
    }
    if (s.found_otp) {
      items.push("The correct OTP was identified during this session, confirming the full search space is reachable without additional controls such as short OTP validity windows.");
    }
    if (items.length === 0) {
      items.push("Defensive controls performed as configured. Consider testing with stricter thresholds to establish a safety margin.");
    }
    items.forEach((text) => {
      const li = document.createElement("li");
      li.textContent = text;
      recs.appendChild(li);
    });
  }

  function renderLogs(logs) {
    if (!logs || logs.length === 0) return;
    const console_ = document.getElementById("log-console");
    const autoscroll = document.getElementById("log-autoscroll").checked;
    logs.forEach((entry) => {
      const line = document.createElement("div");
      line.className = "log-line " + (entry.level || "info");
      line.innerHTML = '<span class="ts">' + fmtTime(entry.time) + "</span>" + escapeHtml(entry.message);
      console_.appendChild(line);
    });
    if (autoscroll) {
      console_.scrollTop = console_.scrollHeight;
    }
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  // ------------------------------------------------------------------
  // Export
  // ------------------------------------------------------------------
  function initExport() {
    document.getElementById("btn-export-csv").addEventListener("click", () => {
      window.location.href = "/api/export/csv";
    });
    document.getElementById("btn-export-json").addEventListener("click", () => {
      window.location.href = "/api/export/json";
    });
  }

  async function refreshPreview() {
    try {
      const data = await getJSON("/api/test/status");
      if (data.completed > 0) {
        const jsonResp = await fetch("/api/export/json");
        const payload = await jsonResp.json();
        const rows = payload.results.slice(-25).reverse();
        const body = document.getElementById("preview-table-body");
        body.innerHTML = "";
        rows.forEach((r) => {
          const tr = document.createElement("tr");
          tr.innerHTML =
            "<td>" + r.otp + "</td><td>" + r.status + "</td><td>" + r.latency_ms +
            "</td><td>" + escapeHtml(r.message || "") + "</td>";
          body.appendChild(tr);
        });
      }
    } catch (e) {
      /* non-fatal */
    }
  }

  // ------------------------------------------------------------------
  // Init
  // ------------------------------------------------------------------
  function init() {
    initNav();
    initTarget();
    initControls();
    initExport();
    refreshMockSnapshot();

    // Periodic light refresh even when idle, to keep snapshot/preview fresh
    setInterval(() => {
      refreshMockSnapshot();
      refreshPreview();
      if (!isPolling) {
        getJSON("/api/test/status").then(renderStatus).catch(() => {});
      }
    }, 2000);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
