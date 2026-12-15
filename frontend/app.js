const fallback = {
  incidents: [
    { id: "INC-042", title: "Notification API error storm", service: "notification-api", severity: "critical", status: "investigating", age: "18 min", meta: "5xx rate · 18%", progress: 72, stages: ["Alert normalized", "Signals correlated", "Hypothesis ready", "Action review"], timeline: [{ tone: "lime", title: "Deploy diff attached", detail: "notification-api · release 2026.11.07.3", time: "09:41" }, { tone: "blue", title: "Template dependency degraded", detail: "p95 · 2.4s", time: "09:38" }, { tone: "amber", title: "Error threshold crossed", detail: "http_5xx_rate > 15%", time: "09:24" }], hypothesis: "Dependency timeout after rollout", body: "Notification requests are waiting on template-renderer after the latest rollout. Error rate crossed the SLO while the primary process remains healthy." },
    { id: "INC-041", title: "Webhook delivery backlog", service: "events-worker", severity: "medium", status: "investigating", age: "42 min", meta: "queue depth · 3.1k", progress: 38, stages: ["Alert normalized", "Signals correlated", "Hypothesis ready", "Action review"], timeline: [{ tone: "amber", title: "Queue depth rising", detail: "events-worker · 3,104 pending", time: "09:18" }, { tone: "blue", title: "Consumer lag detected", detail: "p99 age · 12 min", time: "09:11" }], hypothesis: "Consumer retry storm in events-worker", body: "A partner returned intermittent 429s, causing exponential retries to accumulate behind a single worker partition." },
    { id: "INC-039", title: "Search index lag", service: "search-index", severity: "low", status: "monitoring", age: "2h", meta: "freshness · 17 min", progress: 100, stages: ["Alert normalized", "Signals correlated", "Hypothesis ready", "Resolved"], timeline: [{ tone: "lime", title: "Freshness recovered", detail: "index lag back under 5 min", time: "08:06" }, { tone: "blue", title: "Index worker restarted", detail: "search-index · worker 7b4", time: "07:51" }], hypothesis: "Transient index worker starvation", body: "The indexer missed two scheduled windows during a node pressure event. Freshness is back inside its SLO." }
  ]
};

const API_TOKEN_KEY = "signaldsk.apiToken";
// API keys are long-lived credentials. Keep the convenience of a refresh within this tab
// without persisting the secret across browser restarts or shared-machine sessions.
const tokenStore = (() => {
  try { return window.sessionStorage; }
  catch (_) { return { getItem: () => null, setItem: () => {}, removeItem: () => {} }; }
})();
let state = { incidents: [], selected: 0, memories: [], knowledge: [], specialist: null, memoryAssessment: null, evidenceReview: null, evidenceReviewLoading: false, evidenceReviewRequest: 0, memoryAssessmentRequest: 0, audit: null, api: true, authRequired: false, authError: false, apiToken: tokenStore.getItem(API_TOKEN_KEY) || "", actionLoading: false, specialistLoading: false, knowledgeLoading: false };
const $ = (selector) => document.querySelector(selector);

async function apiJson(url, options = {}) {
  const headers = { Accept: "application/json", ...(options.headers || {}) };
  if (state.apiToken) headers.Authorization = `Bearer ${state.apiToken}`;
  const response = await fetch(url, { ...options, headers });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json();
}

function authHeaders(extra = {}) {
  const headers = { ...extra };
  if (state.apiToken) headers.Authorization = `Bearer ${state.apiToken}`;
  return headers;
}

function timelineItemFromEvent(item) {
  return {
    tone: item.kind === "evidence" ? "blue" : item.kind === "diagnosis" ? "lime" : item.kind === "approval" ? "amber" : "blue",
    title: ({ step: "Investigation step", diagnosis: "Diagnosis", approval: "Action review", evidence: "Evidence attached" })[item.kind] || String(item.kind || "Event").replaceAll("_", " "),
    detail: item.message,
    time: item.created_at ? new Date(item.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC" : "",
    id: item.id,
    kind: item.kind,
  };
}

function appendTimelineEvent(incident, event) {
  if (!incident || !event) return;
  const next = timelineItemFromEvent(event);
  const existing = incident.timeline || [];
  if (next.id != null && existing.some((item) => item.id === next.id)) return;
  incident.timeline = [...existing, next];
  if (state.incidents[state.selected]?.id === incident.id) renderInvestigation(incident);
}

async function readSseFrames(response, onFrame) {
  if (!response.body || typeof response.body.getReader !== "function") {
    const text = await response.text();
    for (const block of text.split("\n\n")) {
      const frame = parseSseBlock(block);
      if (frame) onFrame(frame);
    }
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let splitAt;
    while ((splitAt = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, splitAt);
      buffer = buffer.slice(splitAt + 2);
      const frame = parseSseBlock(block);
      if (frame) onFrame(frame);
    }
  }
  if (buffer.trim()) {
    const frame = parseSseBlock(buffer);
    if (frame) onFrame(frame);
  }
}

function parseSseBlock(block) {
  const trimmed = String(block || "").trim();
  if (!trimmed) return null;
  let event = "message";
  const dataLines = [];
  for (const line of trimmed.split(/\r?\n/)) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).replace(/^\s/, ""));
  }
  if (!dataLines.length) return null;
  try {
    return { event, data: JSON.parse(dataLines.join("\n")) };
  } catch (_) {
    return { event, data: { raw: dataLines.join("\n") } };
  }
}

let runEventControllers = new Map();

async function followRunEvents(runId, incident) {
  if (!runId || !state.api) return false;
  const previous = runEventControllers.get(runId);
  if (previous) previous.abort();
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  if (controller) runEventControllers.set(runId, controller);
  let reachedTerminal = false;
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(runId)}/events`, {
      headers: authHeaders({ Accept: "text/event-stream" }),
      signal: controller?.signal,
    });
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
    await readSseFrames(response, (frame) => {
      if (frame.event === "timeline") appendTimelineEvent(incident, frame.data);
      if (frame.event === "done") {
        reachedTerminal = true;
        if (incident?.runs?.[0]?.id === runId) incident.runs[0].status = frame.data.status;
        if (state.incidents[state.selected]?.id === incident?.id) renderInvestigation(incident);
      }
    });
    return reachedTerminal;
  } catch (error) {
    if (error?.name === "AbortError") return reachedTerminal;
    return false;
  } finally {
    if (runEventControllers.get(runId) === controller) runEventControllers.delete(runId);
  }
}

async function followInvestigation(runId, incident) {
  const ok = await followRunEvents(runId, incident);
  // Dropped streams fall back to a full status pull so the board still converges.
  await loadData();
  return ok;
}

function timeAgo(iso) {
  if (!iso) return "now";
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds / 3600)}h`;
}

const investigationSteps = ["triage", "telemetry", "runbook", "synthesis", "policy_gate"];

function normalizeIncident(raw) {
  if (!raw.runs && raw.progress) return raw;
  const run = (raw.runs || [])[0];
  const severity = ({ SEV1: "critical", SEV2: "critical", SEV3: "medium", SEV4: "low" })[raw.severity] || raw.severity?.toLowerCase() || "medium";
  const status = ({ OPEN: "open", INVESTIGATING: "investigating", AWAITING_APPROVAL: "review", RESOLVED: "resolved" })[raw.status] || raw.status?.toLowerCase() || "open";
  const timeline = (raw.timeline || []).map((item) => timelineItemFromEvent(item));
  return { ...raw, severity, status, age: timeAgo(raw.created_at), meta: raw.summary, timeline, hypothesis: run?.diagnosis || "Awaiting corroborating signals", body: raw.summary, actions: raw.actions || [] };
}

let dataRequest = 0;
async function loadData() {
  const ticket = ++dataRequest;
  handoff.reset("Loading handoff...");
  const previousId = state.incidents[state.selected]?.id;
  try {
    const health = await apiJson("/api/health");
    if (ticket !== dataRequest) return;
    renderExecutionMode(health.action_execution);
    state.authRequired = Boolean(health.auth_required);
    if (state.authRequired && !state.apiToken) throw new Error("API token required");
    let incidents;
    if (state.authRequired) {
      const listed = await apiJson("/api/incidents");
      incidents = await Promise.all((listed || []).map((incident) => apiJson(`/api/incidents/${encodeURIComponent(incident.id)}`)));
    } else {
      const demo = await apiJson("/api/demo");
      incidents = demo.incidents || [];
    }
    const linked = handoff.locationIds().incident;
    if (linked && !incidents.some(item => item.id === linked)) {
      try {
        const detail = await apiJson("/api/incidents/" + encodeURIComponent(linked));
        if (detail.id === linked) incidents.push(detail);
      } catch (_) { /* The restricted list stays usable if the linked incident is unavailable. */ }
    }
    if (ticket !== dataRequest) return;
    state.incidents = incidents.map(normalizeIncident);
    state.authError = false;
    state.api = true;
    state.audit = null;
    await loadMemories();
  } catch (_) {
    if (ticket !== dataRequest) return;
    renderExecutionMode(null);
    state.api = false;
    state.authError = state.authRequired || Boolean(state.apiToken);
    state.incidents = state.authError ? [] : [...fallback.incidents];
    state.memories = [];
    state.audit = null;
  }
  if (ticket !== dataRequest) return;
  const linkedId = handoff.locationIds().incident;
  state.selected = linkedId ? state.incidents.findIndex(item => state.api && item.id === linkedId)
    : Math.max(0, state.incidents.findIndex(item => item.id === previousId));
  render();
  await loadEvidenceReview(state.incidents[state.selected]);
}

function renderExecutionMode(mode) {
  const badge = $("#executionMode");
  if (!badge) return;
  if (!mode) {
    badge.textContent = "Execution mode unavailable";
    return;
  }
  const normalized = String(mode).toLowerCase();
  if (normalized === "off") {
    badge.textContent = "record only · no execution";
    badge.className = "mode-note warn";
    return;
  }
  const label = normalized === "simulated" ? "simulate" : normalized;
  badge.textContent = `${label} · no production side effects`;
  badge.className = "mode-note";
}

async function loadEvidenceReview(incident) {
  const requestId = ++state.evidenceReviewRequest;
  state.evidenceReview = null;
  state.evidenceReviewLoading = Boolean(incident && state.api);
  renderEvidenceReview();
  if (!incident || !state.api) return;
  try {
    const result = await apiJson(`/api/incidents/${encodeURIComponent(incident.id)}/evidence/review`);
    if (requestId !== state.evidenceReviewRequest) return;
    state.evidenceReview = result;
  } catch (_) {
    if (requestId !== state.evidenceReviewRequest) return;
    state.evidenceReview = { error: "Evidence review is unavailable. Incident details are still available." };
  } finally {
    if (requestId !== state.evidenceReviewRequest) return;
    state.evidenceReviewLoading = false;
    renderEvidenceReview();
  }
}

async function loadMemories() {
  try { state.memories = await apiJson("/api/memories"); } catch (_) { state.memories = []; }
}

function render() {
  renderAuthStatus();
  renderIncidents();
  renderInvestigation(state.incidents[state.selected]);
  handoff.sync(state.incidents[state.selected]);
  const incidents = state.incidents;
  $("#incidentCount").textContent = state.authError ? "—" : incidents.length;
  $("#openCount").textContent = state.api ? incidents.filter(item => !["resolved", "closed"].includes(item.status)).length : "—";
  $("#runCount").textContent = state.api ? incidents.reduce((sum, item) => sum + (item.runs?.length || 0), 0) : "—";
  $("#evidenceCount").textContent = state.api ? incidents.reduce((sum, item) => sum + (item.evidence?.length || 0), 0) : "—";
  $("#pendingCount").textContent = state.api ? incidents.reduce((sum, item) => sum + item.actions.filter(action => action.status === "PENDING").length, 0) : "—";
  $("#createIncident").hidden = state.api || state.authError;
  renderMemories();
}

function renderAuthStatus() {
  const input = $("#apiToken");
  const status = $("#authStatus");
  if (input && document.activeElement !== input) input.value = state.apiToken;
  if (!status) return;
  status.textContent = state.authError ? "Authentication failed" : !state.api ? "Offline · sample incidents" : state.authRequired ? "Authenticated API" : "Local API";
  status.className = `auth-status ${state.authError ? "error" : state.authRequired ? "connected" : ""}`;
}

async function connectApi() {
  state.apiToken = $("#apiToken")?.value.trim() || "";
  if (state.apiToken) tokenStore.setItem(API_TOKEN_KEY, state.apiToken);
  else tokenStore.removeItem(API_TOKEN_KEY);
  await loadData();
  showToast(state.api ? "Connected to SignalDesk API" : "API authentication failed");
}

function renderIncidents() {
  $("#incidentList").innerHTML = state.incidents.map((incident, index) => `
    <article class="incident-row ${index === state.selected ? "selected" : ""}" data-index="${index}">
      <span class="severity-bar ${incident.severity === "medium" ? "medium" : incident.severity === "low" ? "low" : ""}"></span>
      <div><strong class="incident-title">${escapeHtml(incident.title)}</strong><span class="incident-id">${escapeHtml(incident.id)} · ${escapeHtml(incident.service)}</span></div>
      <div class="incident-right"><span class="incident-status ${escapeHtml(incident.status)}"><span>●</span>${escapeHtml(incident.status)}</span><span class="incident-time">${escapeHtml(incident.age)} ago</span></div>
    </article>`).join("");
  if (!state.incidents.length) {
    $("#incidentList").textContent = state.authError ? "Connect to view incidents." : "No incidents in this workspace.";
  }
  document.querySelectorAll(".incident-row").forEach((row) => row.addEventListener("click", () => {
    state.selected = Number(row.dataset.index);
    const incident = state.incidents[state.selected];
    handoff.select(incident.id);
    state.specialist = null;
    state.memoryAssessment = null;
    state.audit = null;
    state.memoryAssessmentRequest += 1;
    render();
    loadEvidenceReview(incident);
    const activeRun = (incident?.runs || []).find((run) => ["QUEUED", "RUNNING"].includes(run.status));
    if (activeRun?.id) followInvestigation(activeRun.id, incident);
  }));
}

function renderInvestigation(incident) {
  $("#evidence").classList.toggle("no-selected-incident", !incident);
  const run = incident?.runs?.[0];
  const book = run && incident.evidence?.find(item => item.run_id === run.id && item.source === "runbook");
  $("#runbookTitle").textContent = book?.detail || (incident ? "No runbook evidence recorded" : "Select an incident");
  $("#runbookSource").textContent = book ? `Run ${run.id}` : "";
  if (!incident) {
    $("#selectedTitle").textContent = "No incident selected";
    $("#selectedMeta").textContent = "";
    $("#timeline").replaceChildren();
    return;
  }
  $("#selectedTitle").textContent = incident.title;
  $("#selectedMeta").textContent = `${incident.id} · started ${incident.age} ago`;
  const stageIndex = investigationSteps.indexOf(run?.current_step);
  const finished = ["AWAITING_APPROVAL", "COMPLETED", "ABSTAINED"].includes(run?.status);
  $("#progressBar").style.width = `${finished ? 100 : Math.max(0, stageIndex) / investigationSteps.length * 100}%`;
  $("#progressText").textContent = run ? `Latest run · ${run.current_step || "stage unavailable"}` : state.api ? "No investigation run recorded" : "Sample incident";
  $("#progressTime").textContent = run?.status?.replaceAll("_", " ") || "";
  $("#stageList").innerHTML = (run ? investigationSteps : []).map((stage, index) => {
    const done = finished || index < stageIndex;
    const current = !done && index === stageIndex;
    return `<div class="stage ${done ? "done" : current ? "current" : ""}"><span class="stage-mark">${done ? "✓" : current ? "◌" : "·"}</span>${escapeHtml(stage)}</div>`;
  }).join("");
  $("#timeline").innerHTML = (incident.timeline || []).map((item) => `<div class="timeline-item"><span class="timeline-marker ${escapeHtml(item.tone || "")}"></span><span class="timeline-line"></span><div class="timeline-copy"><strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.detail)}</span></div><span class="timeline-time">${escapeHtml(item.time)}</span></div>`).join("");
  renderEvidenceReview();
  renderAudit();
  const pendingAction = incident.actions?.find((item) => item.status === "PENDING");
  $("#approveButton").innerHTML = state.actionLoading ? "Working…" : pendingAction ? "Approve next step <span>→</span>" : "Start investigation <span>→</span>";
  $("#approveButton").disabled = state.actionLoading;
  $("#specialistButton").textContent = state.specialistLoading ? "Running specialists…" : state.specialist ? "Specialists complete" : "Run specialists";
  $("#specialistButton").disabled = Boolean(state.specialist || state.specialistLoading);
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>\"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '\"': "&quot;", "'": "&#39;" })[character]);
}

function renderEvidenceReview() {
  const container = $("#evidenceReview");
  if (!container) return;
  if (state.evidenceReviewLoading) {
    container.innerHTML = `<div class="evidence-review-empty">Loading evidence review…</div>`;
    return;
  }
  const review = state.evidenceReview;
  if (!review) {
    container.innerHTML = `<div class="evidence-review-empty">Evidence review appears when the API is running.</div>`;
    return;
  }
  if (review.error) {
    container.innerHTML = `<div class="evidence-review-empty">${escapeHtml(review.error)}</div>`;
    return;
  }
  const status = String(review.status || "abstain").toLowerCase();
  const accepted = Array.isArray(review.accepted) ? review.accepted : [];
  const rejected = Array.isArray(review.rejected) ? review.rejected : [];
  const reasons = Array.isArray(review.reasons) ? review.reasons : [];
  const memory = review.memory_review || {};
  const citation = review.citation_gate || {};
  const citationAccepted = Array.isArray(citation.accepted) ? citation.accepted.length : accepted.length;
  const citationRejected = Array.isArray(citation.rejected) ? citation.rejected.length : rejected.length;
  const reasonText = reasons.length ? reasons.slice(0, 3).map(escapeHtml).join(" · ") : "No blocking reasons recorded";
  const memoryText = memory.decision ? `${memory.decision}${memory.reason ? ` · ${memory.reason}` : ""}` : "No memory review recorded";
  const provenance = Array.isArray(review.evidence_provenance) ? review.evidence_provenance : [];
  const provenanceHtml = provenance.length ? renderEvidenceProvenance(provenance) : "";
  container.innerHTML = `<div class="evidence-review-head"><strong>Evidence review</strong><span class="review-status ${escapeHtml(status)}">${escapeHtml(status)}</span></div><div class="evidence-review-stats"><span>accepted <b>${accepted.length}</b></span><span>rejected <b>${rejected.length}</b></span><span>abstain <b>${review.abstain ? "yes" : "no"}</b></span></div><div class="evidence-review-summary"><div><b>Reasons</b> <span>${reasonText}</span></div><div><b>Memory</b> <span>${escapeHtml(memoryText)}</span></div><div><b>Citations</b> <span>${citationAccepted} accepted · ${citationRejected} rejected</span></div></div>${provenanceHtml}`;
}

function renderAudit() {
  const status = $("#auditStatus");
  if (!status) return;
  const audit = state.audit;
  if (!audit) {
    status.textContent = state.api ? "Verify the evidence chain or generate a postmortem." : "Audit tools are available when the API is connected.";
    status.className = "audit-status";
    return;
  }
  if (audit.error) {
    status.textContent = audit.error;
    status.className = "audit-status error";
    return;
  }
  const parts = [];
  if (audit.chain) parts.push(`Hash chain ${audit.chain.valid ? "verified" : "invalid"} · ${Number(audit.chain.checked || 0)} records`);
  if (audit.postmortem) parts.push(`Postmortem verified · ${Number(audit.postmortem.stats?.evidence_rows || 0)} evidence rows · ${Number(audit.postmortem.stats?.unresolved || 0)} unresolved`);
  status.textContent = parts.join(" · ") || "Audit complete";
  status.className = `audit-status ${audit.chain && !audit.chain.valid ? "error" : "ok"}`;
}

async function verifySelectedEvidence() {
  const incident = state.incidents[state.selected];
  if (!incident || !state.api) {
    showToast("Connect the API to verify the evidence chain");
    return;
  }
  try {
    const chain = await apiJson(`/api/incidents/${encodeURIComponent(incident.id)}/evidence/verify`);
    if (state.incidents[state.selected]?.id !== incident.id) return;
    state.audit = { ...(state.audit || {}), chain };
    renderAudit();
    showToast(chain.valid ? "Evidence hash chain verified" : "Evidence chain verification failed");
  } catch (_) {
    if (state.incidents[state.selected]?.id !== incident.id) return;
    state.audit = { error: "Evidence verification is unavailable" };
    renderAudit();
  }
}

async function generateSelectedPostmortem() {
  const incident = state.incidents[state.selected];
  if (!incident || !state.api) {
    showToast("Connect the API to generate a postmortem");
    return;
  }
  try {
    const postmortem = await apiJson(`/api/incidents/${encodeURIComponent(incident.id)}/postmortem`);
    if (state.incidents[state.selected]?.id !== incident.id) return;
    state.audit = { ...(state.audit || {}), postmortem };
    renderAudit();
    showToast("Self-verifying postmortem generated");
  } catch (_) {
    if (state.incidents[state.selected]?.id !== incident.id) return;
    state.audit = { error: "Postmortem generation is unavailable" };
    renderAudit();
  }
}

function shortHash(value) {
  const text = String(value ?? "").slice(0, 8);
  return text ? escapeHtml(text) : "--------";
}

function renderEvidenceProvenance(provenance) {
  const rows = provenance.map((item) => {
    const source = escapeHtml(item.source || "unknown");
    const hasConnector = Boolean(item.connector);
    const connector = escapeHtml(hasConnector ? item.connector : "connector unrecorded");
    const accessText = String(item.access || "").toLowerCase();
    const accessBadge = accessText === "read-only"
      ? `<span class="provenance-flag">read-only</span>`
      : item.access ? `<span class="provenance-badge provenance-access">${escapeHtml(item.access)}</span>` : "";
    const contentValid = item.content_hash_valid === true;
    const chainValid = item.chain_link_valid === true;
    const provider = item.provider ? `<span class="provenance-detail">provider ${escapeHtml(item.provider)}</span>` : "";
    const query = item.query ? `<span class="provenance-detail">query ${escapeHtml(item.query)}</span>` : "";
    const runbookId = item.runbook_ref && (item.runbook_ref.runbook_id || item.runbook_ref.runbook_title);
    const runbook = runbookId ? `<span class="provenance-detail">runbook ${escapeHtml(runbookId)}</span>` : "";
    const claim = item.claim ? `<div class="provenance-claim">${escapeHtml(item.claim)}</div>` : "";
    return `<div class="provenance-row">
      <div class="provenance-line"><span class="provenance-badge provenance-source">${source}</span><span class="provenance-badge provenance-connector ${hasConnector ? "" : "fixture"}" title="${hasConnector ? "recorded connector" : "no connector provenance recorded"}">${connector}</span>${accessBadge}<span class="provenance-hash">${shortHash(item.hash)} ← ${shortHash(item.previous_hash)}</span></div>
      <div class="provenance-line"><span class="provenance-state ${contentValid ? "valid" : "invalid"}">content hash ${contentValid ? "valid" : "invalid"}</span><span class="provenance-state ${chainValid ? "valid" : "invalid"}">chain link ${chainValid ? "valid" : "invalid"}</span>${provider}${query}${runbook}</div>
      ${claim}
    </div>`;
  }).join("");
  return `<div class="provenance-list"><div class="provenance-heading">Evidence provenance</div>${rows}</div>`;
}

function renderMemories() {
  const active = state.memories.filter((memory) => memory.status === "active").length;
  $("#memoryCount").textContent = `${active} active`;
  renderMemoryAssessment();
  if (!state.memories.length) {
    $("#memoryList").innerHTML = `<div class="empty-state">${state.api ? "No pending memory candidates." : "Memory review appears when the API is running."}</div>`;
    return;
  }
  $("#memoryList").innerHTML = state.memories.slice(0, 6).map((memory) => {
    const review = reviewSummary(memory, "memory");
    return `
    <div class="memory-item" data-memory-id="${escapeHtml(memory.id)}">
      <div><strong>${escapeHtml(memory.fact || memory.content || "Untitled memory")}</strong><span>${escapeHtml(memory.service || "global")} · ${escapeHtml(memory.status)} · confidence ${Number(memory.confidence || 0).toFixed(2)}</span><small class="review-note ${escapeHtml(review.tone)}">${escapeHtml(review.label)}${review.reason ? ` · ${escapeHtml(review.reason)}` : ""}</small></div>
      <div class="memory-actions">
        ${memory.status === "candidate" ? `<button data-memory-action="verified">Verify</button>` : ""}
        ${memory.status === "verified" ? `<button data-memory-action="approved">Approve</button>` : ""}
        ${memory.status === "approved" ? `<button data-memory-action="active">Activate</button>` : ""}
        ${memory.status === "active" ? `<button data-memory-action="tombstone">Tombstone</button>` : ""}
      </div>
    </div>`;
  }).join("");
  document.querySelectorAll("[data-memory-action]").forEach((button) => button.addEventListener("click", async () => {
    const row = button.closest("[data-memory-id]");
    try {
      await apiJson(`/api/memories/${row.dataset.memoryId}/transition`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: button.dataset.memoryAction }) });
      await loadMemories(); renderMemories(); showToast(`Memory moved to ${button.dataset.memoryAction}`);
    } catch (_) { showToast("Memory transition needs the running API"); }
  }));
}

function renderMemoryAssessment() {
  const container = $("#memoryAssessment");
  const assessment = state.memoryAssessment;
  if (!assessment) { container.innerHTML = ""; return; }
  if (assessment.error) {
    container.innerHTML = `<div class="memory-assessment-error">${escapeHtml(assessment.error)}</div>`;
    return;
  }
  const conflicts = assessment.conflicts || [];
  const conflictText = conflicts.length
    ? conflicts.map((item) => item.content || item.value || item.fact || "Contradictory fact").join(" · ")
    : "None detected";
  container.innerHTML = `<div class="memory-assessment-result"><div><span class="assessment-label">${escapeHtml(assessment.service)} · decision</span><strong>${escapeHtml(assessment.decision || "abstain")}</strong><span class="assessment-reason">${escapeHtml(assessment.reason || "No reason provided")}</span></div><div><span class="assessment-label">conflicts</span><span class="assessment-conflicts">${escapeHtml(conflictText)}</span></div></div>`;
}

async function assessMemoryConflicts() {
  const incident = state.incidents[state.selected];
  const service = incident?.service || state.memories.find((memory) => memory.service)?.service;
  if (!service) {
    state.memoryAssessment = { error: "Choose an incident or load a service-scoped memory first." };
    renderMemoryAssessment();
    showToast("Memory assessment needs a service");
    return;
  }
  const button = $("#assessMemories");
  const requestId = ++state.memoryAssessmentRequest;
  button.disabled = true;
  try {
    const result = await apiJson("/api/memories/assess", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: service })
    });
    if (requestId !== state.memoryAssessmentRequest) return;
    state.memoryAssessment = { ...result, service };
    renderMemoryAssessment();
  } catch (_) {
    if (requestId !== state.memoryAssessmentRequest) return;
    state.memoryAssessment = { error: "Conflict assessment failed. Check that the API is running and try again." };
    renderMemoryAssessment();
    showToast("Memory conflict assessment failed");
  } finally {
    if (requestId === state.memoryAssessmentRequest) button.disabled = false;
  }
}

function reviewSummary(item, kind) {
  const citation = item.citation || {};
  const rawDecision = item.decision || item.review_status || item.review_decision || citation.decision;
  const rawReason = item.reason || item.review_reason || item.abstain_reason || citation.reason;
  const status = String(item.status || citation.status || "").toLowerCase();
  let decision = String(rawDecision || "").toLowerCase();
  let reason = rawReason || "";
  if (!decision) {
    if (["active", "approved", "supported", "accepted"].includes(status)) decision = "accepted";
    else if (["superseded", "tombstone", "rejected", "unknown"].includes(status)) decision = "rejected";
    else decision = "abstain";
  }
  if (!reason) {
    if (kind === "memory" && decision === "abstain") reason = "awaiting_promotion";
    else if (status && decision === "rejected") reason = `status_${status}`;
    else if (decision === "accepted") reason = "eligible_for_use";
  }
  const tone = decision === "accepted" ? "accepted" : decision === "rejected" ? "rejected" : "abstain";
  return { label: decision, reason, tone };
}

function renderKnowledge(results, query) {
  if (!results?.length) {
    $("#knowledgeResults").innerHTML = `<div class="empty-state">${query ? "No cited knowledge matches." : "Search the operational knowledge base to inspect cited chunks."}</div>`;
    return;
  }
  $("#knowledgeResults").innerHTML = results.map((item) => {
    const review = reviewSummary(item, "citation");
    const citation = item.citation || {};
    return `<div class="knowledge-item"><div><strong>${escapeHtml(item.title || item.id)}</strong><span>${escapeHtml(item.service || "global")} · score ${Number(item.score || 0).toFixed(2)}</span></div><p>${escapeHtml(item.snippet || item.body || "Source available")}</p><small>${escapeHtml(citation.source_type || item.source || "runbook")} · ${escapeHtml(citation.version || item.version || "current")} · <b class="review-note ${escapeHtml(review.tone)}">${escapeHtml(review.label)}${review.reason ? ` · ${escapeHtml(review.reason)}` : ""}</b></small></div>`;
  }).join("");
}

async function searchKnowledge() {
  const query = $("#knowledgeQuery").value.trim();
  if (!query || state.knowledgeLoading) return;
  state.knowledgeLoading = true;
  $("#knowledgeSearch").disabled = true;
  $("#knowledgeSearch").textContent = "Searching…";
  try {
    const payload = await apiJson(`/api/knowledge/search?q=${encodeURIComponent(query)}&limit=5`);
    state.knowledge = payload.results || [];
    $("#retrievalMode").textContent = payload.retrieval || "A0-RRF";
    renderKnowledge(state.knowledge, query);
  } catch (_) {
    renderKnowledge([], query);
    showToast("Knowledge search needs the running API");
  } finally {
    state.knowledgeLoading = false;
    $("#knowledgeSearch").disabled = false;
    $("#knowledgeSearch").textContent = "Search";
  }
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => toast.classList.remove("show"), 3200);
}

$("#approveButton").addEventListener("click", async () => {
  if (state.actionLoading) return;
  const incident = state.incidents[state.selected];
  const action = incident?.actions?.find((item) => item.status === "PENDING");
  if (!incident) return;
  state.actionLoading = true;
  renderInvestigation(incident);
  try {
    if (!action) {
      const run = await apiJson(`/api/incidents/${encodeURIComponent(incident.id)}/investigate`, { method: "POST" });
      showToast("Investigation started · collecting read-only evidence");
      if (run?.id) {
        incident.runs = [run, ...(incident.runs || []).filter((item) => item.id !== run.id)];
        renderInvestigation(incident);
        await followInvestigation(run.id, incident);
        return;
      }
    } else {
      await apiJson(`/api/actions/${encodeURIComponent(action.id)}/approve`, { method: "POST" });
      showToast("Approval recorded · simulated connector queued");
    }
    await loadData();
  } catch (_) {
    showToast("Action request failed. Refresh to check its status.");
  } finally {
    state.actionLoading = false;
    renderInvestigation(state.incidents[state.selected]);
  }
});
$("#knowledgeSearch").addEventListener("click", searchKnowledge);
$("#knowledgeQuery").addEventListener("keydown", (event) => { if (event.key === "Enter") searchKnowledge(); });
$("#assessMemories").addEventListener("click", assessMemoryConflicts);
$("#specialistButton").addEventListener("click", async () => {
  if (state.specialistLoading) return;
  const incident = state.incidents[state.selected];
  if (!incident || !state.api) { showToast("Specialist investigation needs the running API"); return; }
  state.specialistLoading = true;
  renderInvestigation(incident);
  try {
    state.specialist = await apiJson(`/api/incidents/${incident.id}/investigate/specialists`, { method: "POST" });
    showToast(`Specialists attached ${state.specialist.evidence_count || 0} evidence records`);
    await loadData();
  } catch (_) { showToast("Specialist investigation failed"); }
  finally {
    state.specialistLoading = false;
    renderInvestigation(state.incidents[state.selected]);
  }
});
$("#createIncident").addEventListener("click", () => {
  state.incidents.unshift({ id: `INC-${String(43 + state.incidents.length).padStart(3, "0")}`, title: "Synthetic alert · API error burst", service: "profile-api", severity: "critical", status: "investigating", age: "now", meta: "error rate · 8.4%", progress: 24, stages: ["Alert normalized", "Signals correlating", "Hypothesis ready", "Action review"], timeline: [{ tone: "red", title: "Synthetic alert received", detail: "profile-api · error burst", time: "now" }], hypothesis: "Awaiting corroborating signals", body: "SignalDesk is collecting read-only evidence from logs, deploys, and service health before making a recommendation." });
  state.selected = 0; render(); showToast("Sample alert added to this preview");
});
$("#verifyEvidenceButton").addEventListener("click", verifySelectedEvidence);
$("#postmortemButton").addEventListener("click", generateSelectedPostmortem);
$("#connectApi").addEventListener("click", connectApi);
$("#apiToken").addEventListener("keydown", (event) => { if (event.key === "Enter") connectApi(); });

loadData();
