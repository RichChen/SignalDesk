import { readFile } from 'node:fs/promises';
import assert from 'node:assert/strict';
import { runInNewContext } from 'node:vm';

const source = await readFile(new URL('../frontend/app.js', import.meta.url), 'utf8');
const markup = await readFile(new URL('../frontend/index.html', import.meta.url), 'utf8');
assert.match(source, /function escapeHtml\(value\)/);
assert.match(source, /escapeHtml\(incident\.title\)/);
assert.match(source, /escapeHtml\(item\.detail\)/);
assert.match(source, /escapeHtml\(memory\.fact \|\| memory\.content/);
assert.match(source, /escapeHtml\(assessment\.error\)/);
assert.match(source, /const requestId = \+\+state\.memoryAssessmentRequest/);
assert.match(source, /if \(requestId !== state\.memoryAssessmentRequest\) return;/);
assert.match(source, /if \(requestId === state\.memoryAssessmentRequest\) button\.disabled = false;/);
assert.match(source, /if \(state\.actionLoading\) return;/);
assert.match(source, /state\.specialistLoading = true;/);
assert.match(source, /state\.knowledgeLoading = true;/);
assert.match(source, /Searching…/);
assert.match(source, /evidence\/verify/);
assert.match(source, /postmortem/);
assert.match(source, /\/api\/runs\/\$\{encodeURIComponent\(runId\)\}\/events/);
assert.match(source, /text\/event-stream/);
assert.match(source, /function followRunEvents\(/);
assert.match(source, /window\.sessionStorage/);
assert.doesNotMatch(source, /window\.localStorage/);
assert.match(source, /function renderExecutionMode\(mode\)/);
assert.match(source, /no production side effects/);
for (const id of ['verifyEvidenceButton', 'postmortemButton', 'auditStatus', 'executionMode']) assert.match(markup, new RegExp(`id="${id}"`));
assert.doesNotMatch(markup, /https?:\/\/|94% match|synced 12s|Collectors operational|since yesterday|a7f3…9c2/);
for (const id of ['openCount', 'runCount', 'evidenceCount', 'pendingCount']) {
  assert.match(markup, new RegExp(`id="${id}">—<`));
}

const handoffSource = await readFile(new URL('../frontend/handoff.js', import.meta.url), 'utf8');
function element() {
  return {
    children: [], textContent: '', listeners: {},
    append(...children) { this.children.push(...children); },
    add(child) { this.append(child); },
    replaceChildren(...children) { this.textContent = ''; this.children = children; },
    addEventListener(event, listener) { this.listeners[event] = listener; },
  };
}
function textLines(node) {
  return [node.textContent, ...node.children.flatMap(textLines)].filter(Boolean);
}
const handoffNodes = Object.fromEntries(
  ['handoffRun', 'handoffBody', 'copyHandoff', 'refreshHandoff', 'checkLinkedServices', 'handoffManual'].map(id => [`#${id}`, element()]),
);
const manualText = { value: '', focus() {}, select() {} };
handoffNodes['#handoffManual'].querySelector = () => manualText;
const incident = { id: 'inc-test', runs: [{ id: 'run-test' }] };
const previousCard = { run_id: 'run-test', incident_id: 'inc-test', status: 'ABSTAINED', next_step: 'Legacy check' };
let card = previousCard;
let copied;
let traceQuery;
const handoff = runInNewContext(`${handoffSource}\nhandoff`, {
  document: {
    querySelector: () => ({ querySelector: id => handoffNodes[id] }),
    createDocumentFragment: element,
    createElement: element,
  },
  state: { api: true },
  apiJson: async url => url.endsWith('/trace-discovery') ? traceQuery() : card,
  URL, URLSearchParams,
  Option: class { constructor(text) { this.textContent = text; } },
  window: { location: new URL('http://localhost/?incident=inc-test&run=run-test#handoff') },
  navigator: { clipboard: { writeText: async text => { copied = text; } } },
  showToast() {},
});

const review = {
  service: 'checkout', metric: 'checkout_latency-90', direction: 'decreased', reference: 10, observed: 0, evidence_id: 11,
  interpretation: 'Observed p90 latency fell.', competing_explanation: '<strong>Collector gap</strong>',
  next_step: 'Check collector coverage.',
};
const reading = { service: 'gateway', metric: 'requests_total', reference: 12, observed: 0, unit: 'requests/s' };
const candidates = [
  { service: 'other-window', metric: 'other-window_latency-90', reference: 1, observed: 2, evidence_id: 9 },
  { service: 'unmeasured', metric: 'unmeasured_latency-50', reference: 1, evidence_id: 11 },
  { service: 'unrelated', metric: 'requests_total', reference: 1, observed: 2, evidence_id: 11 },
  { service: 'gateway', metric: 'gateway_latency-50', reference: 0.41667, observed: 0.5625, evidence_id: 11 },
];
const followups = [
  { status: 'recorded', evidence_id: 12, readings: [reading], missing: ['Upstream timestamps'] },
  { status: 'unavailable', readings: [], missing: ['Gateway observations'] },
  { status: 'not_run', readings: [], missing: [] },
  { status: 'recorded', evidence_id: 12, readings: [reading], missing: [] },
];
for (const [index, followup] of followups.entries()) {
  card = { ...previousCard, candidates, next_step: review.next_step, direction_review: { ...review, followup } };
  await handoff.sync(incident);
  await handoffNodes['#copyHandoff'].listeners.click();
  const displayed = textLines(handoffNodes['#handoffBody']).slice(2);
  assert.deepEqual(displayed.slice(0, displayed.indexOf('What the change supports')), [
    'What changed',
    'checkout · p90 latency · decreased from 10 to 0 · evidence #11',
    'gateway · p50 latency · increased from 0.41667 to 0.5625 · evidence #11',
  ]);
  assert.ok(displayed.includes(review.competing_explanation));
  assert.ok(displayed.includes(review.next_step));
  assert.ok(displayed.includes(['Partially observed · evidence #12', 'No independent reading available', 'Not run', 'Recorded · evidence #12'][index]));
  assert.equal(displayed.includes('gateway · requests_total · from 12 requests/s to 0 requests/s'), followup.status === 'recorded');
  if (followup.missing.length) assert.ok(displayed.includes('Missing · ' + followup.missing[0]));
  assert.deepEqual(copied.split('\n').slice(3, -2).filter(Boolean), displayed);
  assert.ok(!copied.includes(previousCard.next_step));
}
card = previousCard;
await handoff.sync(incident);
await handoffNodes['#copyHandoff'].listeners.click();
assert.ok(copied.includes(previousCard.next_step));
assert.ok(!copied.includes('Independent follow-up'));
assert.ok(!copied.includes('Recorded diagnosis'));
const check = handoffNodes['#checkLinkedServices'];
const clickLookup = () => check.listeners.click();
const copyHandoff = () => handoffNodes['#copyHandoff'].listeners.click();
const result = {
  run_id: previousCard.run_id, incident_id: previousCard.incident_id,
  discovery: {
    id: 'obs-7', seed: 'mail', selected_neighbor: null,
    windows: { reference: { start_unix_s: 1, stop_unix_s: 2 }, observed: { start_unix_s: 3, stop_unix_s: 4 } },
  },
};
card = { ...previousCard, trace_discovery_available: true };
let resolveTrace;
let reads = 0;
traceQuery = () => { reads++; return new Promise(resolve => { resolveTrace = resolve; }); };
await handoff.sync(incident);
assert.equal(reads, 0);
const load = clickLookup();
await clickLookup();
assert.equal(reads, 1);
assert.equal(check.disabled, true);
const refreshing = handoff.sync(incident);
resolveTrace(result);
await Promise.all([load, refreshing]);
await copyHandoff();
assert.ok(copied.includes('No additional candidate') && copied.includes('obs-7'));
assert.equal(check.hidden, true);

await handoff.sync(incident);
const stale = clickLookup();
handoff.reset('A different run is loading');
resolveTrace(result);
await stale;
assert.equal(handoffNodes['#copyHandoff'].disabled, true);
assert.equal(check.hidden, true);
traceQuery = async () => { throw new Error('503 unavailable'); };
await handoff.sync(incident);
await clickLookup();
assert.equal(check.disabled, false);
assert.match(check.textContent, /Retry/);
await copyHandoff();
assert.match(copied, /Could not load/);
traceQuery = async () => result;
await clickLookup();
await copyHandoff();
assert.match(copied, /No additional candidate/);
console.log('frontend static safety checks passed');
