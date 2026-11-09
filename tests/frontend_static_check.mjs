import { readFile } from 'node:fs/promises';
import assert from 'node:assert/strict';

const source = await readFile(new URL('../frontend/app.js', import.meta.url), 'utf8');
assert.match(source, /function escapeHtml\(value\)/);
assert.match(source, /escapeHtml\(incident\.title\)/);
assert.match(source, /escapeHtml\(item\.detail\)/);
assert.match(source, /escapeHtml\(memory\.fact \|\| memory\.content/);
assert.match(source, /escapeHtml\(assessment\.error\)/);
assert.match(source, /const requestId = \+\+state\.memoryAssessmentRequest/);
assert.match(source, /if \(requestId !== state\.memoryAssessmentRequest\) return;/);
assert.match(source, /if \(requestId === state\.memoryAssessmentRequest\) button\.disabled = false;/);
console.log('frontend static safety checks passed');
