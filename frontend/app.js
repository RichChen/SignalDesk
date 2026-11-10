const fallback = {
  incidents: [
    { id: "INC-042", title: "Notification API error storm", service: "notification-api", severity: "critical", status: "investigating", age: "18 min", meta: "5xx rate · 18%", progress: 72, stages: ["Alert normalized", "Signals correlated", "Hypothesis ready", "Action review"], timeline: [{ tone: "lime", title: "Deploy diff attached", detail: "notification-api · release 2026.11.07.3", time: "09:41" }, { tone: "blue", title: "Template dependency degraded", detail: "p95 · 2.4s", time: "09:38" }, { tone: "amber", title: "Error threshold crossed", detail: "http_5xx_rate > 15%", time: "09:24" }], hypothesis: "Dependency timeout after rollout", body: "Notification requests are waiting on template-renderer after the latest rollout. Error rate crossed the SLO while the primary process remains healthy." },
    { id: "INC-041", title: "Webhook delivery backlog", service: "events-worker", severity: "medium", status: "investigating", age: "42 min", meta: "queue depth · 3.1k", progress: 38, stages: ["Alert normalized", "Signals correlated", "Hypothesis ready", "Action review"], timeline: [{ tone: "amber", title: "Queue depth rising", detail: "events-worker · 3,104 pending", time: "09:18" }, { tone: "blue", title: "Consumer lag detected", detail: "p99 age · 12 min", time: "09:11" }], hypothesis: "Consumer retry storm in events-worker", body: "A partner returned intermittent 429s, causing exponential retries to accumulate behind a single worker partition." },
    { id: "INC-039", title: "Search index lag", service: "search-index", severity: "low", status: "monitoring", age: "2h", meta: "freshness · 17 min", progress: 100, stages: ["Alert normalized", "Signals correlated", "Hypothesis ready", "Resolved"], timeline: [{ tone: "lime", title: "Freshness recovered", detail: "index lag back under 5 min", time: "08:06" }, { tone: "blue", title: "Index worker restarted", detail: "search-index · worker 7b4", time: "07:51" }], hypothesis: "Transient index worker starvation", body: "The indexer missed two scheduled windows during a node pressure event. Freshness is back inside its SLO." }
  ]
};

let state = { incidents: [], selected: 0, memories: [], knowledge: [], specialist: null, memoryAssessment: null, evidenceReview: null, evidenceReviewLoading: false, evidenceReviewRequest: 0, memoryAssessmentRequest: 0, api: true };
const $ = (selector) => document.querySelector(selector);

async function apiJson(url, options = {}) {
  const response = await fetch(url, { headers: { Accept: "application/json", ...(options.headers || {}) }, ...options });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json();
}

function timeAgo(iso) {
  if (!iso) return "now";
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds / 3600)}h`;
}

function normalizeIncident(raw) {
  if (!raw.runs && raw.progress) return raw;
  const run = (raw.runs || [])[0];
  const stepIndex = ["queued", "triage", "telemetry", "runbook", "synthesis", "policy_gate"].indexOf(run?.current_step || "queued");
  const progress = run?.status === "AWAITING_APPROVAL" ? 100 : Math.max(8, Math.min(94, Math.round((stepIndex / 5) * 100)));
  const severity = ({ SEV1: "critical", SEV2: "critical", SEV3: "medium", SEV4: "low" })[raw.severity] || raw.severity?.toLowerCase() || "medium";
  const status = ({ OPEN: "open", INVESTIGATING: "investigating", AWAITING_APPROVAL: "review", RESOLVED: "resolved" })[raw.status] || raw.status?.toLowerCase() || "open";
  const timeline = (raw.timeline || []).map((item) => ({
    tone: item.kind === "evidence" ? "blue" : item.kind === "diagnosis" ? "lime" : item.kind === "approval" ? "amber" : "blue",
    title: item.kind === "step" ? "Investigation step" : item.kind === "diagnosis" ? "Diagnosis synthesized" : item.kind === "approval" ? "Action review opened" : "Evidence attached",
    detail: item.message,
    time: item.created_at ? new Date(item.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "now"
  }));
  return { ...raw, severity, status, age: timeAgo(raw.created_at), meta: raw.summary, progress, stages: ["Alert normalized", "Signals correlated", "Hypothesis ready", "Action review"], timeline, hypothesis: run?.diagnosis || "Awaiting corroborating signals", body: raw.summary, actions: raw.actions || [] };
}

async function loadData() {
  try {
    const demo = await apiJson("/api/demo");
    state.incidents = (demo.incidents || fallback.incidents).map(normalizeIncident);
    state.api = true;
    await loadMemories();
  } catch (_) {
    state.incidents = fallback.incidents;
    state.api = false;
    state.memories = [];
  }
  render();
  await loadEvidenceReview(state.incidents[state.selected]);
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
  renderIncidents();
  renderInvestigation(state.incidents[state.selected] || fallback.incidents[0]);
  $("#openCount").textContent = state.incidents.filter((item) => item.status !== "resolved").length;
  renderMemories();
}

function renderIncidents() {
  $("#incidentList").innerHTML = state.incidents.map((incident, index) => `
    <article class="incident-row ${index === state.selected ? "selected" : ""}" data-index="${index}">
      <span class="severity-bar ${incident.severity === "medium" ? "medium" : incident.severity === "low" ? "low" : ""}"></span>
      <div><strong class="incident-title">${escapeHtml(incident.title)}</strong><span class="incident-id">${escapeHtml(incident.id)} · ${escapeHtml(incident.service)}</span></div>
      <div class="incident-right"><span class="incident-status ${escapeHtml(incident.status)}"><span>●</span>${escapeHtml(incident.status)}</span><span class="incident-time">${escapeHtml(incident.age)} ago</span></div>
    </article>`).join("");
  document.querySelectorAll(".incident-row").forEach((row) => row.addEventListener("click", () => { state.selected = Number(row.dataset.index); state.specialist = null; state.memoryAssessment = null; state.memoryAssessmentRequest += 1; render(); loadEvidenceReview(state.incidents[state.selected]); }));
}

function renderInvestigation(incident) {
  $("#selectedTitle").textContent = incident.title;
  $("#selectedMeta").textContent = `${incident.id} · started ${incident.age} ago`;
  $("#progressBar").style.width = `${incident.progress}%`;
  const complete = incident.progress === 100 ? 4 : Math.max(1, Math.round(incident.progress / 25));
  $("#progressText").textContent = `${complete} of 4 stages complete`;
  $("#stageList").innerHTML = (incident.stages || fallback.incidents[0].stages).map((stage, index) => {
    const done = index < complete - (incident.progress === 100 ? 0 : 1);
    const current = !done && index === complete - 1;
    return `<div class="stage ${done ? "done" : current ? "current" : ""}"><span class="stage-mark">${done ? "✓" : current ? "◌" : "·"}</span>${escapeHtml(stage)}</div>`;
  }).join("");
  $("#hypothesisTitle").innerHTML = escapeHtml(incident.hypothesis).replace(/([\w-]+-api|\w+-worker|\w+-indexer)/g, "<code>$1</code>");
  $("#hypothesisBody").textContent = incident.body;
  $("#timeline").innerHTML = (incident.timeline || []).map((item) => `<div class="timeline-item"><span class="timeline-marker ${escapeHtml(item.tone || "")}"></span><span class="timeline-line"></span><div class="timeline-copy"><strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.detail)}</span></div><span class="timeline-time">${escapeHtml(item.time)} UTC</span></div>`).join("");
  renderEvidenceReview();
  const pendingAction = incident.actions?.find((item) => item.status === "PENDING");
  $("#approveButton").innerHTML = pendingAction ? "Approve next step <span>→</span>" : "Start investigation <span>→</span>";
  $("#specialistButton").textContent = state.specialist ? "Specialists complete" : "Run specialists";
  $("#specialistButton").disabled = Boolean(state.specialist);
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

function shortHash(value) {
  const text = String(value ?? "").slice(0, 8);
  return text ? escapeHtml(text) : "--------";
}

function renderEvidenceProvenance(provenance) {
  const rows = provenance.map((item) => {
    const source = escapeHtml(item.source || "unknown");
    const hasConnector = Boolean(item.connector);
    const connector = escapeHtml(hasConnector ? item.connector : "fixture");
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
  if (!query) return;
  try {
    const payload = await apiJson(`/api/knowledge/search?q=${encodeURIComponent(query)}&limit=5`);
    state.knowledge = payload.results || [];
    $("#retrievalMode").textContent = payload.retrieval || "A0-RRF";
    renderKnowledge(state.knowledge, query);
  } catch (_) {
    renderKnowledge([], query);
    showToast("Knowledge search needs the running API");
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
  const incident = state.incidents[state.selected];
  const action = incident?.actions?.find((item) => item.status === "PENDING");
  try {
    if (!action) {
      const response = await fetch(`/api/incidents/${incident.id}/investigate`, { method: "POST" });
      if (!response.ok) throw new Error("investigation unavailable");
      showToast("Investigation started · collecting read-only evidence");
    } else {
      const response = await fetch(`/api/actions/${action.id}/approve`, { method: "POST" });
      if (!response.ok) throw new Error("approval unavailable");
      showToast("Approval recorded · simulated connector queued");
    }
    await loadData();
  } catch (_) {
    showToast("Demo action recorded locally · connect the API for persistence");
  }
});
$("#draftButton").addEventListener("click", () => showToast("Incident update drafted with 3 cited signals"));
$("#knowledgeSearch").addEventListener("click", searchKnowledge);
$("#knowledgeQuery").addEventListener("keydown", (event) => { if (event.key === "Enter") searchKnowledge(); });
$("#assessMemories").addEventListener("click", assessMemoryConflicts);
$("#specialistButton").addEventListener("click", async () => {
  const incident = state.incidents[state.selected];
  if (!incident || !state.api) { showToast("Specialist investigation needs the running API"); return; }
  try {
    state.specialist = await apiJson(`/api/incidents/${incident.id}/investigate/specialists`, { method: "POST" });
    showToast(`Specialists attached ${state.specialist.evidence_count || 0} evidence records`);
    await loadData();
  } catch (_) { showToast("Specialist investigation failed"); }
});
$("#createIncident").addEventListener("click", () => {
  state.incidents.unshift({ id: `INC-${String(43 + state.incidents.length).padStart(3, "0")}`, title: "Synthetic alert · API error burst", service: "profile-api", severity: "critical", status: "investigating", age: "now", meta: "error rate · 8.4%", progress: 24, stages: ["Alert normalized", "Signals correlating", "Hypothesis ready", "Action review"], timeline: [{ tone: "red", title: "Synthetic alert received", detail: "profile-api · error burst", time: "now" }], hypothesis: "Awaiting corroborating signals", body: "SignalDesk is collecting read-only evidence from logs, deploys, and service health before making a recommendation." });
  state.selected = 0; render(); showToast("Synthetic alert created · investigation started");
});
$("#viewAll").addEventListener("click", () => showToast("History view is available through the API at /api/incidents"));

loadData();
