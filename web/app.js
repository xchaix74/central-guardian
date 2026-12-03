async function j(u, o) { const r = await fetch(u, o); const t = await r.text(); try { return JSON.parse(t); } catch (e) { return { error: t.slice(0, 200), status: r.status }; } }
function fmtGB(b) { return (b / (1024 ** 3)).toFixed(3) + " GB"; }
function esc(s) { return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
function getToken() {
  const el = document.getElementById("tokenInput");
  let v = el ? el.value.trim() : "";
  if (v) { try { localStorage.setItem("cg_token", v); } catch (e) {} return v; }
  try { return localStorage.getItem("cg_token") || ""; } catch (e) { return ""; }
}
function tokenHeaders(extra) {
  const h = Object.assign({}, extra || {});
  const tk = getToken();
  if (tk) h["X-CG-Token"] = tk;
  return h;
}
function pill(status) {
  const s = String(status || "").toUpperCase();
  const cls = (s === "READY" || s === "OK") ? "ok" : (s === "FAILED" || s === "FAIL") ? "bad" : (s === "WARN" || s === "QUEUED") ? "warn" : "info";
  return `<span class="pill ${cls}">${esc(s)}</span>`;
}
function showTab(name, btn) {
  document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
  document.querySelectorAll(".tabs button").forEach(b => b.classList.remove("active"));
  document.getElementById("tab-" + name).classList.add("active");
  if (btn) btn.classList.add("active");
  if (name === "queue") loadQueue();
  if (name === "errors") loadErrors();
  if (name === "health") { loadHealth(); loadBackups(); }
  if (name === "janitor") loadJanitor();
  if (name === "balloon") loadBalloon();
  if (name === "fairshare") loadFairshare();
  if (name === "charts") loadMetrics();
}
function updateGauge(total, cap, pct) {
  const arc = document.getElementById("gaugeArc");
  const pctEl = document.getElementById("gaugePct");
  const txt = document.getElementById("gaugeText");
  const lbl = document.getElementById("gaugeLabel");
  if (!arc) return;
  const circ = 502.6;
  const off = circ * (1 - Math.min(100, pct) / 100);
  arc.style.strokeDashoffset = String(off);
  const col = pct >= 90 ? "#e74c3c" : pct >= 70 ? "#f1c40f" : "#2ecc71";
  arc.setAttribute("stroke", col);
  if (pctEl) pctEl.textContent = pct.toFixed(1) + "%";
  if (txt) txt.textContent = total + " / " + cap + " GB";
  if (lbl) lbl.textContent = pct >= 90 ? "CRITICAL - over 90% of cap" : pct >= 70 ? "WARNING - over 70% of cap" : "OK - under 70% of cap";
}

async function loadAuthStatus() {
  try {
    const a = await j("./api/auth-status");
    const el = document.getElementById("badgeAuth");
    if (el) el.textContent = a.auth_enabled ? "ON - token needed" : "OFF - LAN open";
  } catch (e) {}
}
async function loadBalloon() {
  const out = document.getElementById("balloonOut");
  const badge = document.getElementById("badgeBalloon");
  try {
    const b = await j("./api/balloon");
    if (badge) badge.textContent = (b.current ?? "--") + " / " + (b.total_max ?? "--") + " workers";
    if (out) out.innerHTML = `<div class="card"><b>Workers now: ${b.current} / ${b.total_max}</b><p>Normal: ${b.normal_workers} + Newcomer reserved: ${b.newcomer_reserved ? "yes" : "no"}</p><p>Grow when queue over ${b.grow_queue} for ${b.grow_seconds}s - Shrink after queue empty ${b.shrink_seconds}s</p><p class="muted">Grow 1 by 1, shrink 1 by 1. Never burst, never drop.</p></div>`;
  } catch (e) { if (out) out.innerHTML = "<p class='muted'>Balloon endpoint not available.</p>"; }
}
async function loadFairshare() {
  const out = document.getElementById("fairshareOut");
  const badge = document.getElementById("badgeFair");
  try {
    const f = await j("./api/fairshare");
    if (badge) badge.textContent = (f.active_clients ?? "--") + " clients, limit " + (f.fair_limit_per_client ?? "--") + " each";
    if (out) out.innerHTML = `<div class="card"><b>Active clients: ${f.active_clients} - Fair limit per client: ${f.fair_limit_per_client} / ${f.total_workers} workers</b><p>Waiting small (1-2 specs): ${f.waiting_small} - Waiting big: ${f.waiting_big} - Seen clients: ${f.seen_clients}</p><p>Newcomer reserved: ${f.newcomer_reserved ? "yes" : "no"}</p><p class="muted">Running per client: ${esc(JSON.stringify(f.running || {}))}</p></div>`;
  } catch (e) { if (out) out.innerHTML = "<p class='muted'>Fair share endpoint not available.</p>"; }
}
async function loadMetrics() {
  const out = document.getElementById("metricsOut");
  const badge = document.getElementById("badgeP");
  try {
    const m = await j("./api/metrics");
    if (badge) badge.textContent = (m.p50_ms ?? "--") + " / " + (m.p90_ms ?? "--") + " / " + (m.p99_ms ?? "--") + " ms";
    if (!out) return;
    if (!m.samples) { out.innerHTML = "<p class='muted'>No samples yet. Load the page a few times, then Refresh charts.</p>"; return; }
    const maxV = Math.max(m.p99_ms || 1, m.avg_ms || 1, 1);
    const bar = (label, val, cls) => `<div class="chart-row"><div class="chart-label"><span><b>${label}</b></span><span>${val} ms</span></div><div class="chart-track"><div class="chart-fill ${cls}" style="width:${Math.max(2, (val / maxV) * 100).toFixed(1)}%"></div></div></div>`;
    const p90Cls = m.p90_ms > 5000 ? "bad" : m.p90_ms > 1000 ? "warn" : "";
    const p99Cls = m.p99_ms > 10000 ? "bad" : m.p99_ms > 2000 ? "warn" : "";
    let html = `<div class="card"><b>Samples: ${m.samples} - Avg: ${m.avg_ms} ms - Min: ${m.min_ms} ms - Max: ${m.max_ms} ms</b><p class="muted">Uptime: ${m.uptime_sec} s - Last 1000 requests only.</p></div>`;
    html += bar("P50 median", m.p50_ms, "");
    html += bar("P90", m.p90_ms, p90Cls);
    html += bar("P99", m.p99_ms, p99Cls);
    html += bar("Average (for comparison only)", m.avg_ms, "");
    const eps = Object.entries(m.by_endpoint || {}).sort((a, b) => b[1].samples - a[1].samples).slice(0, 10);
    if (eps.length) html += "<h3>By endpoint</h3><table><tr><th>Endpoint</th><th>Samples</th><th>P50</th><th>P90</th><th>P99</th></tr>" + eps.map(([ep, v]) => `<tr><td><code>${esc(ep)}</code></td><td>${v.samples}</td><td>${v.p50_ms} ms</td><td>${v.p90_ms} ms</td><td>${v.p99_ms} ms</td></tr>`).join("") + "</table>";
    out.innerHTML = html;
  } catch (e) { if (out) out.innerHTML = "<p class='muted'>Metrics endpoint not available.</p>"; }
}
async function load() {

  try {
    const h = await j("./api/health");
    const s = await j("./api/stats").catch(() => null);
    const tkEl = document.getElementById("tokenInput");
    if (tkEl && !tkEl.value) { try { tkEl.value = localStorage.getItem("cg_token") || ""; } catch (e) {} }
    loadAuthStatus(); loadBalloon(); loadFairshare(); loadMetrics();
    document.getElementById("conn").textContent = "● Connected — DB " + (h.db && h.db.files || 0) + " files";
    const total = h.total_gb || 0, cap = h.cap_gb || 200;
    const pct = h.cap_pct || 0;
    updateGauge(total, cap, pct);
    const box = document.getElementById("statusBox");
    const folders = s && s.folders ? s.folders : [];
    const folderFiles = folders.reduce((a, f) => a + (f[1] || 0), 0);
    const dbFiles = h.db ? h.db.files : 0;
    const diff = dbFiles - folderFiles;
    const dbFilesEl = document.getElementById("dbFiles");
    const folderFilesEl = document.getElementById("folderFiles");
    const dbDiffEl = document.getElementById("dbDiff");
    const dbVsEl = document.getElementById("dbVsPill");
    if (dbFilesEl) dbFilesEl.textContent = dbFiles.toLocaleString();
    if (folderFilesEl) folderFilesEl.textContent = folderFiles.toLocaleString();
    if (dbDiffEl) dbDiffEl.textContent = (diff >= 0 ? "+" : "") + diff.toLocaleString();
    if (dbVsEl) dbVsEl.innerHTML = diff === 0 ? '<span class="pill ok">MATCH</span>' : '<span class="pill bad">MISMATCH ' + esc(String(diff)) + '</span>';
    const corrupt = folders.reduce((a, f) => a + (f[3] || 0), 0);
    if (corrupt > 0 || h.blocked) {
      box.className = "status bad";
      box.innerHTML = `<h2>Action needed — ${corrupt} corrupt files</h2><p>${total} / ${cap} GB (${pct}%). System is running, but some files need repair.</p><p>Press <b>Repair</b> below, or check the folder list.</p>`;
    } else if (diff !== 0) {
      box.className = "status warn";
      box.innerHTML = `<h2>DB vs Folders MISMATCH — ${diff} diff</h2><p>DB ${dbFiles.toLocaleString()} files, folders ${folderFiles.toLocaleString()} files. Press <b>Repair</b> to re-scan and clean stale rows.</p>`;
    } else {
      box.className = "status";
      box.innerHTML = `<h2>System OK — No action needed</h2><p><b>${dbFiles.toLocaleString()} files</b> • ${total} / ${cap} GB (${pct}%) • All files OK.</p><p>Central Guardian stores wheels / models / caches for STD-01 to STD-21, so builds can run offline.</p>`;
    }
    const f = document.getElementById("folders");
    const desc = { wheels: "Python wheels for STD builds", "wheels-cache": "Python wheels for STD builds", "pip-cache": "pip cache", "hf-cache": "HuggingFace models — largest", "models-cache": "Shared models", "datasets-cache": "Datasets", "apt-cache": "apt cache", "git-cache": "git cache", models: "Shared models", datasets: "Datasets" };
    if (folders.length) {
      f.innerHTML = folders.map(r => {
        const name = r[0], cnt = r[1], bytes = r[2], bad = r[3] || 0;
        return `<div class="card"><b>${esc(name)}</b><p>${esc(desc[name] || "")}</p><p>${cnt.toLocaleString()} files • ${fmtGB(bytes)}</p><p class="${bad > 0 ? "bad" : "ok"}">${bad > 0 ? "Corrupt: " + bad + " files — press Repair" : "OK"}</p></div>`;
      }).join("");
      const maxGB = Math.max(...folders.map(r => (r[2] || 0) / (1024 ** 3)), 0.001);
      const barsEl = document.getElementById("folderBars");
      if (barsEl) {
        barsEl.innerHTML = folders.slice().sort((a, b) => (b[2] || 0) - (a[2] || 0)).map(r => {
          const gb = (r[2] || 0) / (1024 ** 3);
          const w = Math.max(2, (gb / maxGB) * 100);
          const cls = gb / maxGB >= 0.8 ? "bar-fill bad" : gb / maxGB >= 0.5 ? "bar-fill warn" : "bar-fill";
          return `<div class="bar-row"><div class="bar-label"><span><b>${esc(r[0])}</b></span><span>${r[1].toLocaleString()} files • ${gb.toFixed(3)} GB</span></div><div class="bar-track"><div class="${cls}" style="width:${w.toFixed(1)}%"></div></div></div>`;
        }).join("");
      }
    } else { f.innerHTML = "<p class='muted'>No folder data — press Rescan.</p>"; }
    const last = s && s.last_scan && s.last_scan[0] ? new Date(s.last_scan[0][1] * 1000).toLocaleString("en-GB") : "-";
    document.getElementById("footer").textContent = `Last scan: ${last} • API on port 8440 • Paths are relative to ROOT, no absolute mounts in code.`;
  } catch (e) { const b = document.getElementById("statusBox"); if (b) b.innerHTML = "<h2>Cannot connect</h2><p>Web API did not respond. Check that api.py is running on port 8440.</p>"; }
}
async function loadQueue() {
  const out = document.getElementById("queueOut");
  out.innerHTML = "Loading…";
  try {
    const rows = await j("./api/queue");
    if (!rows.length) { out.innerHTML = "<p class='muted'>No queue jobs yet.</p>"; return; }
    out.innerHTML = "<table><tr><th>Job</th><th>Status</th><th>Specs</th><th>Owner</th><th>Waiters</th><th>Created</th></tr>" + rows.map(r => {
      const created = r.created_at ? new Date(r.created_at * 1000).toLocaleString("en-GB") : "-";
      return `<tr><td><code>${esc(r.job_id)}</code></td><td>${pill(r.status)}</td><td>${esc((r.specs || []).join(", "))}</td><td>${esc(r.owner || "")}</td><td>${r.waiters ?? 0}</td><td>${created}</td></tr>`;
    }).join("") + "</table>";
  } catch (e) { out.innerHTML = "<p class='muted'>Queue endpoint not available.</p>"; }
}
async function loadErrors() {
  const el = document.getElementById("errors");
  el.innerHTML = "Loading…";
  try {
    const e = await j("./api/errors?status=OPEN&limit=50").catch(() => null);
    if (e && e.length) {
      el.innerHTML = e.map(x => `<div class="err"><b>${esc(x.tool || "")} ${x.std ? "— " + esc(x.std) : ""}</b> ${pill(x.level)}<p>${esc(x.message || "")}</p><p class="muted">${x.time ? new Date(x.time * 1000).toLocaleString("en-GB") : ""} • Status: ${esc(x.status || "OPEN")}</p></div>`).join("");
    } else { el.innerHTML = "<p class='muted'>No recent errors.</p>"; }
  } catch (_) { el.innerHTML = "<p class='muted'>Errors endpoint not available.</p>"; }
}
async function loadBackups() {
  const out = document.getElementById("backupOut");
  out.innerHTML = "Loading…";
  try {
    const rows = await j("./api/backups");
    if (!rows.length) { out.innerHTML = "<p class='muted'>No backups yet.</p>"; return; }
    out.innerHTML = "<table><tr><th>File</th><th>Size</th><th>Created</th></tr>" + rows.map(r => `<tr><td><code>${esc(r.name)}</code></td><td>${r.size_mb} MB</td><td>${new Date(r.mtime * 1000).toLocaleString("en-GB")}</td></tr>`).join("") + "</table>";
  } catch (e) { out.innerHTML = "<p class='muted'>Backups endpoint not available.</p>"; }
}
async function loadHealth() {
  const out = document.getElementById("healthOut");
  out.innerHTML = "Loading…";
  try {
    const h = await j("./api/health");
    const capCls = h.cap_pct >= 90 ? "bad" : h.cap_pct >= 70 ? "warn" : "ok";
    out.innerHTML = `<div class="status ${h.blocked ? "bad" : ""}"><h2>Health: ${h.blocked ? "BLOCKED" : "OK"}</h2><p>DB files: <b>${h.db.files.toLocaleString()}</b> • Total: ${h.total_gb} / ${h.cap_gb} GB (<span class="${capCls}">${h.cap_pct}%</span>)</p><p>Cache writable: ${h.cache && h.cache.writable ? "yes" : "no"} • Data writable: ${h.data.writable ? "yes" : "no"} • Blocked: ${h.blocked ? "yes" : "no"}</p></div>`;
  } catch (e) { out.innerHTML = "<p class='muted'>Health endpoint not available.</p>"; }
}
async function loadJanitor() {
  const out = document.getElementById("janitorOut");
  try {
    const errs = await j("./api/errors");
    const jan = (errs || []).filter(x => (x.tool || "").includes("janitor"));
    if (!jan.length) { out.innerHTML = "No janitor entries in cg_errors yet. Janitor runs daily at 03:00 via orchestrator."; return; }
    const last = jan[0];
    out.innerHTML = `<p>Last janitor log: <b>${new Date(last.time * 1000).toLocaleString("en-GB")}</b></p><p>${esc(last.message || "")}</p><p class="muted">For full candidate list, run housekeeping / janitor dry-run on the host. This panel never triggers deletes.</p>`;
  } catch (e) { out.innerHTML = "Janitor status not available."; }
}
async function doSearch() {
  const q = document.getElementById("q").value.trim();
  if (!q) return;
  const out = document.getElementById("searchOut");
  out.textContent = "Searching…";
  const exact = document.getElementById("exactToggle").checked ? "true" : "false";
  if (exact === "false" && !getToken()) { out.innerHTML = '<span class="pill bad">TOKEN NEEDED</span> Exact OFF needs X-CG-Token. Paste token in the Token box above, then Search again.'; return; }
  const rows = await j("./api/search?q=" + encodeURIComponent(q) + "&exact=" + exact, { headers: tokenHeaders() });
  if (rows && rows.error) { out.innerHTML = `<span class="pill bad">${esc(rows.error_code || "ERROR")}</span> ${esc(rows.error)}`; return; }
  if (!rows || !rows.length) { out.textContent = `No file named "${q}" in Central Guardian. Try another name, e.g. torch, numpy.`; return; }
  out.innerHTML = `Found <b>${rows.length}</b> files for "${esc(q)}" (exact=${exact}):<br>` + rows.slice(0, 20).map(r => `• <b>${esc(String(r[0]).split("/").pop())}</b> — ${(r[2] / (1024 * 1024)).toFixed(1)} MB — ${esc(r[3] || "OK")}`).join("<br>");
}
async function doLookup() {
  const q = document.getElementById("q").value.trim();
  if (!q) return;
  const out = document.getElementById("searchOut");
  out.textContent = "Looking up…";
  const r = await j("./api/lookup?q=" + encodeURIComponent(q), { headers: tokenHeaders() });
  if (r && r.error) { out.innerHTML = `<span class="pill bad">${esc(r.error_code || "ERROR")}</span> ${esc(r.error)}`; return; }
  if (!r || !r.found) { out.textContent = `Lookup: "${q}" not found. ${r && r.note ? r.note : ""}`; return; }
  const files = r.files || [];
  out.innerHTML = `Lookup <b>${esc(r.import || q)}</b> → ${esc(r.distribution || "")} — found <b>${files.length}</b> file(s):<br>` + files.slice(0, 20).map(f => `• <b>${esc(f.path ? String(f.path).split("/").pop() : "")}</b> — ${esc(String(f.size_mb || ""))} MB — ${esc(f.status || "OK")}`).join("<br>");
}
async function doScan() { if (!confirm("Rescan? This takes a few minutes.")) return; if (!getToken()) { document.getElementById("statusBox").innerHTML = "<h2>Token needed</h2><p>Paste CG Token in the Token box, then Rescan again.</p>"; return; } document.getElementById("statusBox").innerHTML = "<h2>Scanning…</h2><p>See the terminal where api.py runs for progress and ETA.</p>"; await j("./api/scan", { method: "POST", headers: tokenHeaders() }); load(); }
async function doRepair() { if (!confirm("Run Repair? Corrupt files will move to quarantine.")) return; if (!getToken()) { document.getElementById("statusBox").innerHTML = "<h2>Token needed</h2><p>Paste CG Token in the Token box, then Repair again.</p>"; return; } await j("./api/repair", { method: "POST", headers: tokenHeaders() }); load(); }
async function doFetch() {
  const out = document.getElementById("fetchOut");
  const lines = document.getElementById("fetchSpecs").value.split("\n").map(s => s.trim()).filter(Boolean);
  if (!lines.length) { out.textContent = "Enter at least one spec, format NAME==VERSION."; return; }
  if (!getToken()) { out.innerHTML = '<span class="pill bad">TOKEN NEEDED</span> Paste CG Token in Overview, then Fetch again.'; return; }
  out.textContent = "Queueing…";
  const r = await j("./api/fetch", { method: "POST", headers: tokenHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(lines) });
  if (r.error) { out.innerHTML = `<span class="pill bad">${esc(r.error_code || "ERROR")}</span> ${esc(r.error)}`; return; }
  out.innerHTML = `Job <code>${esc(r.job_id)}</code> — status ${esc(r.status)} ${r.dedup ? "(dedup, existing job reused)" : ""}. Check the Queue tab for progress.`;
  loadQueue();
}
load();
