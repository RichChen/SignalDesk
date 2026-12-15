// A handoff belongs to one persisted run. The incident timeline covers all its runs.
const handoff = (() => {
  const root = document.querySelector("#handoff");
  const runs = root.querySelector("#handoffRun");
  const body = root.querySelector("#handoffBody");
  const copy = root.querySelector("#copyHandoff");
  const refresh = root.querySelector("#refreshHandoff");
  const lookup = root.querySelector("#checkLinkedServices");
  const manual = root.querySelector("#handoffManual");
  let request = 0;
  let plainText = "";
  let activeCard;
  const pendingLookups = new Map();

  function reset(message) {
    request++;
    plainText = "";
    activeCard = null;
    lookup.hidden = true;
    copy.disabled = true;
    refresh.disabled = true;
    manual.hidden = true;
    manual.querySelector("textarea").value = "";
    body.textContent = message;
  }

  function locationIds() {
    const params = new URLSearchParams(window.location.search);
    return { incident: params.get("incident"), run: params.get("run") };
  }

  function runUrl(incidentId, runId) {
    const url = new URL(window.location.pathname, window.location.origin);
    url.searchParams.set("incident", incidentId);
    if (runId) url.searchParams.set("run", runId);
    url.hash = "handoff";
    return url;
  }

  function select(incidentId, runId) {
    if (!/^https?:$/.test(window.location.protocol)) return;
    window.history.replaceState(null, "", runUrl(incidentId, runId));
  }

  function words(value) {
    return value ? String(value).toLowerCase().replaceAll("_", " ") : "";
  }

  function displayNumber(value) {
    return Number(value.toPrecision(5)).toString();
  }

  function readingText(reading, direction) {
    const subject = [reading.service, reading.metric].filter(Boolean).join(" · ");
    if (!subject) return "";
    const unit = reading.unit ? " " + reading.unit : "";
    let values = "";
    if (Number.isFinite(reading.reference) && Number.isFinite(reading.observed)) {
      let before = displayNumber(reading.reference);
      let after = displayNumber(reading.observed);
      if (before === after && reading.reference !== reading.observed) {
        before = String(reading.reference);
        after = String(reading.observed);
      }
      values = `from ${before}${unit} to ${after}${unit}`;
    }
    const change = [direction, values].filter(Boolean).join(" ");
    return [subject, change].filter(Boolean).join(" · ");
  }

  function latencyMetric(reading) {
    if (reading.metric === `${reading.service}_latency-50`) return "p50 latency";
    if (reading.metric === `${reading.service}_latency-90`) return "p90 latency";
    return "";
  }

  function directionSections(review, candidates) {
    const sections = [];
    const { followup } = review;
    const direction = ["increased", "decreased", "unchanged"].includes(review.direction) ? review.direction : "";
    const change = readingText({ ...review, metric: latencyMetric(review) || review.metric }, direction);
    if (change) {
      const source = review.evidence_id != null ? " · evidence #" + review.evidence_id : "";
      const entries = [change + source];
      const competing = candidates?.find(item =>
        review.evidence_id != null && item.evidence_id === review.evidence_id &&
        item.service && item.service !== review.service && latencyMetric(item) &&
        Number.isFinite(item.reference) && Number.isFinite(item.observed),
      );
      if (competing) {
        const movement = competing.observed > competing.reference ? "increased"
          : competing.observed < competing.reference ? "decreased" : "unchanged";
        entries.push(readingText({ ...competing, metric: latencyMetric(competing) }, movement) + source);
      }
      sections.push(["What changed", entries]);
    }
    if (review.interpretation) sections.push(["What the change supports", [review.interpretation]]);
    if (review.competing_explanation) sections.push(["Competing explanation", [review.competing_explanation]]);
    if (followup) {
      const labels = {
        recorded: followup.missing?.length ? "Partially observed" : "Recorded",
        unavailable: "No independent reading available",
        not_run: "Not run",
      };
      const entries = [];
      if (Object.hasOwn(labels, followup.status)) {
        const source = followup.evidence_id != null ? " · evidence #" + followup.evidence_id : "";
        entries.push(labels[followup.status] + source);
      }
      if (followup.status === "recorded") {
        for (const reading of followup.readings || []) {
          const observation = readingText(reading);
          if (observation) entries.push(observation);
        }
      }
      for (const item of followup.missing || []) entries.push("Missing · " + item);
      if (entries.length) sections.push(["Independent follow-up", entries]);
    }
    return sections;
  }

  function handoffSections(card) {
    const sections = [];
    if (card.trace_discovery_available) {
      const result = card.trace_discovery_result;
      const checked = result?.run_id === card.run_id && result.incident_id === card.incident_id && result.discovery;
      const status = card.lookupError ? "Could not load the recorded calls. Retry the check."
        : pendingLookups.has(card.run_id) ? "Checking linked services…" : "Not checked in this run.";
      sections.push(["Linked services", checked ? linkedServiceLines(checked) : [status]]);
    }
    if (card.abstention_reason) sections.push(["Why the investigation stopped", [card.abstention_reason]]);
    if (card.diagnosis) sections.push(["Recorded diagnosis", [card.diagnosis]]);
    if (card.direction_review) sections.push(...directionSections(card.direction_review, card.candidates));
    const nextStep = card.next_step || card.direction_review?.next_step;
    if (nextStep) sections.push(["Next step", [nextStep]]);
    const actions = (card.actions || []).map(action => {
      const pieces = [action.label || action.kind || action.id, words(action.status)];
      if (action.risk) pieces.push(words(action.risk) + " risk");
      if (action.approvals_required != null) {
        pieces.push(action.approvals_received == null
          ? action.approvals_required + " approvals required"
          : action.approvals_received + "/" + action.approvals_required + " valid approvals");
      } else {
        pieces.push("approval requirement unrecorded");
      }
      if (action.execution_status || action.executor) {
        pieces.push("execution: " + [words(action.executor), words(action.execution_status)].filter(Boolean).join(" / "));
      } else {
        pieces.push("no execution recorded");
      }
      return pieces.filter(Boolean).join(" · ");
    });
    sections.push(["Actions and approvals", actions.length ? actions : ["No action recorded for this run."]]);
    const candidates = (card.candidates || []).map(item => {
      const parts = [item.service, item.metric].filter(Boolean);
      if (Number.isFinite(item.reference)) parts.push("reference " + displayNumber(item.reference));
      if (Number.isFinite(item.observed)) parts.push("observed " + displayNumber(item.observed));
      if (Number.isFinite(item.score)) parts.push("normalized shift " + displayNumber(item.score));
      if (item.evidence_id != null) parts.push("evidence #" + item.evidence_id);
      if (item.reference === 0 && Number.isFinite(item.observed) && item.observed !== 0) {
        parts.push("Zero reference median. Check the baseline before relying on this score.");
      }
      return parts.join(" · ");
    });
    if (candidates.length) sections.push(["Candidate services", candidates]);
    const evidence = (card.evidence || []).map(item => {
      const provenance = [item.id, item.source, item.connector].filter(Boolean).join(" · ");
      return [provenance, item.claim, item.detail !== item.claim && item.detail].filter(Boolean).join("\n");
    });
    sections.push(["Recorded evidence", evidence.length ? evidence : ["No evidence recorded for this run."]]);
    return sections;
  }

  function display(card) {
    activeCard = card;
    lookup.hidden = !card.trace_discovery_available || Boolean(card.trace_discovery_result);
    lookup.disabled = pendingLookups.has(card.run_id);
    lookup.textContent = lookup.disabled ? "Checking linked services…"
      : card.lookupError ? "Retry linked-service check" : "Check linked services";
    const status = words(card.status) || "status unrecorded";
    const stage = card.current_step ? " / " + words(card.current_step) : "";
    const service = card.service && card.service !== "unknown" ? "Service: " + card.service : "Service unassigned";
    const identity = [card.title, "Incident " + card.incident_id, service].filter(Boolean).join(" · ");
    const sections = handoffSections(card);
    const nodes = document.createDocumentFragment();
    const heading = document.createElement("strong");
    heading.className = "handoff-status";
    heading.textContent = status + stage;
    nodes.append(heading);
    const context = document.createElement("p");
    context.className = "handoff-identity";
    context.textContent = identity;
    nodes.append(context);
    for (const [label, entries] of sections) {
      const expandable = label === "Recorded evidence" && card.evidence?.length > 0;
      const group = document.createElement(expandable ? "details" : "div");
      const title = document.createElement(expandable ? "summary" : "h4");
      group.className = "handoff-section";
      title.textContent = expandable ? label + " (" + entries.length + ")" : label;
      group.append(title);
      for (const entry of entries) {
        const line = document.createElement("p");
        line.textContent = entry;
        group.append(line);
      }
      nodes.append(group);
    }
    body.replaceChildren(nodes);
    const lines = ["SignalDesk shift handoff", identity, "Run " + card.run_id + " · " + status + stage];
    for (const [label, entries] of sections) lines.push("", label, ...entries);
    lines.push("", runUrl(card.incident_id, card.run_id).href);
    plainText = lines.join("\n");
    if (!manual.hidden) manual.querySelector("textarea").value = plainText;
    copy.disabled = false;
  }

  function linkedServiceLines(packet) {
    const lines = [`Trace recording ${packet.id} · metric seed ${packet.seed}`];
    for (const phase of ["reference", "observed"]) {
      const window = packet.windows[phase];
      lines.push(`${phase} window [${window.start_unix_s}, ${window.stop_unix_s}) UTC epoch seconds`);
    }
    if (!packet.selected_neighbor) {
      lines.push("No additional candidate from the recorded direct calls. Retain the metric shortlist.");
      return lines;
    }
    const addition = packet.neighbors.find(item => item.service === packet.selected_neighbor);
    const edge = addition.edges[0];
    const sample = edge.observed.example;
    lines.push(
      `Investigate ${addition.service} · ${edge.direction} of ${packet.seed}`,
      `${edge.caller} → ${edge.callee} · distinct requests: ${edge.reference.trace_count} reference, ${edge.observed.trace_count} observed`,
      `Observed trace ${sample.trace_id} · parent ${sample.caller_span_id} · child ${sample.callee_span_id}`,
    );
    return lines;
  }

  lookup.addEventListener("click", async () => {
    const card = activeCard;
    if (!card?.trace_discovery_available || card.trace_discovery_result || pendingLookups.has(card.run_id)) return;
    const token = state.apiToken;
    const query = apiJson("/api/runs/" + encodeURIComponent(card.run_id) + "/trace-discovery");
    pendingLookups.set(card.run_id, query);
    display({ ...card, lookupError: false });
    try {
      const result = await query;
      if (result.run_id !== card.run_id || result.incident_id !== card.incident_id || !result.discovery) {
        throw new Error("Trace discovery identity mismatch");
      }
      if (activeCard?.run_id === card.run_id && activeCard.incident_id === card.incident_id && state.apiToken === token) {
        display({ ...activeCard, trace_discovery_result: result });
      }
    } catch (_) {
      if (activeCard?.run_id === card.run_id && state.apiToken === token) {
        pendingLookups.delete(card.run_id);
        display({ ...activeCard, lookupError: true });
        showToast("Linked-service check could not be loaded.");
      }
    } finally {
      pendingLookups.delete(card.run_id);
      if (activeCard?.run_id === card.run_id) lookup.disabled = false;
    }
  });

  async function sync(incident) {
    reset("Loading handoff...");
    const ticket = request;
    const link = locationIds();
    const recorded = incident?.runs || [];
    runs.replaceChildren();
    runs.disabled = true;
    const message = !state.api
      ? (state.authError ? "Connect with an authorized API token to view this handoff." : "Connect the API to view a recorded handoff.")
      : !incident && (link.incident || link.run) ? "The linked incident is unavailable in this workspace."
      : link.run && !link.incident ? "The handoff link is missing its incident ID."
      : link.run && !recorded.some(item => item.id === link.run) ? "The linked run is unavailable for this incident."
      : !recorded.length ? "No investigation run has been recorded for this incident." : "";
    if (!recorded.length || message) runs.add(new Option(recorded.length ? "Choose a recorded run" : "No run selected", ""));
    for (const item of recorded) runs.add(new Option(item.id + (item.status ? " · " + words(item.status) : ""), item.id));
    runs.disabled = !state.api || !recorded.length;
    if (message) {
      body.textContent = message;
      return;
    }
    const runId = link.run || recorded[0].id;
    const ongoing = pendingLookups.get(runId);
    runs.value = runId;
    try {
      const card = await apiJson("/api/runs/" + encodeURIComponent(runId) + "/handoff");
      if (ticket !== request) return;
      if (card.run_id !== runId || card.incident_id !== incident.id) throw new Error("Handoff identity mismatch");
      display(card);
      // A refresh can begin while a user-initiated lookup is in flight. Join
      // that request even if it finished while this handoff was being fetched.
      if (ongoing && card.trace_discovery_available && !card.trace_discovery_result) {
        try {
          const result = await ongoing;
          if (ticket === request && result.run_id === runId && result.incident_id === incident.id) {
            display({ ...card, trace_discovery_result: result });
          }
        } catch (_) {
          if (ticket === request) display({ ...card, lookupError: true });
        }
      }
    } catch (error) {
      if (ticket !== request) return;
      if (/^(401|403)\b/.test(error.message)) body.textContent = "Access denied. Connect with an authorized API token to view this handoff.";
      else if (/^404\b/.test(error.message)) body.textContent = "The selected run is unavailable in this workspace.";
      else body.textContent = "The handoff could not be loaded. Refresh to try again.";
    } finally {
      if (ticket === request) refresh.disabled = false;
    }
  }

  runs.addEventListener("change", () => {
    const incident = state.incidents[state.selected];
    if (!incident || !runs.value) return;
    select(incident.id, runs.value);
    sync(incident);
  });
  refresh.addEventListener("click", () => sync(state.incidents[state.selected]));
  copy.addEventListener("click", async () => {
    if (!plainText) return;
    const ticket = request;
    try {
      await navigator.clipboard.writeText(plainText);
      if (ticket === request) showToast("Shift handoff copied");
    } catch (_) {
      if (ticket !== request) return;
      manual.hidden = false;
      const area = manual.querySelector("textarea");
      area.value = plainText;
      area.focus();
      area.select();
    }
  });

  return { sync, select, reset, locationIds };
})();
