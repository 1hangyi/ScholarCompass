/* Run actual UI renderers with a minimal DOM: no browser, network or packages.
 * These checks cover displayed interaction semantics, not layout or visual QA.
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');

class Element {
  constructor(tag = 'div') {
    this.tagName = tag; this.children = []; this.dataset = {}; this.hidden = false;
    this.disabled = false; this.options = []; this._text = ''; this._value = '';
    const classes = new Set();
    this.classList = {toggle(name, enabled) {
      if (enabled === undefined) enabled = !classes.has(name);
      if (enabled) classes.add(name); else classes.delete(name);
    }};
  }
  append(...values) { this.children.push(...values); }
  replaceChildren(...values) { this.children = [...values]; this._text = ''; }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map(value => value.textContent ?? String(value)).join(''); }
  set value(value) { this._value = String(value); }
  get value() { return this._value; }
  addEventListener() {}
  setAttribute(name, value) { this[name] = String(value); }
  focus() { this.focused = true; }
  querySelector(selector) {
    const match = selector.match(/^option\[value="(.+)"\]$/);
    return match ? this.options.find(option => option.value === match[1]) : null;
  }
}

const html = fs.readFileSync(path.join(root, 'ui.html'), 'utf8');
const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(match => [match[1], new Element()]));
for (const match of html.matchAll(/<select\b[^>]*\bid="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)) {
  elements.get(match[1]).options = [...match[2].matchAll(/<option\b[^>]*\bvalue="([^"]*)"/g)].map(value => {
    const option = new Element('option'); option.value = value[1]; return option;
  });
}
const sources = ['arxiv', 'openalex', 'crossref'].map(value => {
  const input = new Element('input'); input.value = value; input.checked = true; return input;
});
const document = {
  body: new Element('body'),
  getElementById(id) { assert(elements.has(id), `UI references missing HTML ID: ${id}`); return elements.get(id); },
  createElement: tag => new Element(tag), createElementNS: (_, tag) => new Element(tag),
  createTextNode: value => ({textContent: String(value)}),
  querySelectorAll: selector => selector === 'input[name=source]' ? sources : []
};
const context = vm.createContext({document, window: {scrollTo() {}, location: {search: ''}},
  localStorage: {getItem() { return null; }, setItem() {}}, URL, URLSearchParams,
  console, setTimeout, clearTimeout});
const original = fs.readFileSync(path.join(root, 'static/app.js'), 'utf8');
assert(/initialize\(\);\s*$/.test(original), 'Expected the explicit startup call');
// Do not initialize fetch/polling: all tested functions below are the real source.
vm.runInContext(original.replace(/initialize\(\);\s*$/, '') +
  '\nglobalThis.ui = {app, renderRuntime, renderExecution, editCurrentResearch};', context);
const {app, renderRuntime, renderExecution, editCurrentResearch} = context.ui;
const get = id => elements.get(id);
const stages = () => new Map(get('executionSteps').children.map(item => [item.dataset.stage, item]));
const checks = [];

app.config = {model_configured: false, mode: 'retrieval_only'};
get('ranking').value = 'qwen';
renderRuntime();
assert.match(get('runtimeTitle').textContent, /仅支持检索与摘要摘录/);
assert.equal(get('ranking').querySelector('option[value="qwen"]').disabled, true);
assert.equal(get('ranking').value, 'lexical');
checks.push('no_model_mode_is_visible_and_semantic_ranking_is_disabled');

app.config = {model_configured: true, mode: 'local_llm'};
renderRuntime();
assert.equal(get('ranking').querySelector('option[value="qwen"]').disabled, false);
assert.match(get('runtimeTitle').textContent, /模型调研后端已配置/);
checks.push('configured_model_mode_is_visible');

const fixture = path.join(root, 'examples/codegen_evidence_v3');
app.data = {active: false, imported_history: {historical_result_not_a_live_execution: true}};
for (const name of ['state', 'plan', 'cards', 'source_requests', 'synthesis', 'semantic_audit']) {
  app.data[name] = JSON.parse(fs.readFileSync(path.join(fixture, `${name}.json`), 'utf8'));
}
renderExecution();
assert.match(get('executionSummary').textContent, /历史.*没有重新执行/);
assert.equal(stages().size, 6);
assert([...stages().values()].every(item => item.dataset.status === 'done'));
assert([...stages().values()].every(item => item.textContent.includes('归档产出')));
checks.push('frozen_real_history_is_labeled_and_shows_six_archived_stages');

app.data = {active: false, state: {mode: 'retrieval_only', question: 'Synthetic software fixture',
  counts: {unique: 1, selected: 1}, model_calls: []}, plan: {topics: [{name: '直接查询'}]},
  cards: [{claims: [{statement: 'Extractive software fixture'}]}],
  report: '# An export exists but no model has run', synthesis: {themes: [{name: 'An unrelated cached field'}]}};
renderExecution();
assert.equal(stages().get('auditor').dataset.status, 'skipped');
assert.equal(stages().get('synthesizer').dataset.status, 'skipped');
assert.match(get('executionSummary').textContent, /模型阅读、语义审计与综合未启用/);
checks.push('retrieval_mode_does_not_claim_model_audit_or_synthesis');

app.data = {active: true, state: {mode: 'local_llm', question: 'Synthetic lifecycle fixture', model_calls: []},
  events: [{role: 'synthesizer', action: 'synthesis_started'}]};
renderExecution();
assert.equal(stages().get('synthesizer').dataset.status, 'active');
app.data.active = false;
app.data.events.push({role: 'synthesizer', action: 'synthesis_completed'});
app.data.synthesis = {themes: [{name: 'Synthetic completed theme'}]};
renderExecution();
assert.equal(stages().get('synthesizer').dataset.status, 'done');
checks.push('actual_synthesis_events_drive_active_then_completed_state');

app.config = {model_configured: false};
app.data = {state: {question: '调研代码生成的验证器', year_from: 2021, year_to: 2025, data_mode: 'replay',
  budgets: {top_k: 5, rounds: 3, sources: ['openalex'], request_budget_requested: 6, ranking_mode: 'qwen'}}};
app.editing = false;
editCurrentResearch();
assert.equal(get('question').value, '调研代码生成的验证器');
assert.equal(get('yearFrom').value, '2021');
assert.equal(get('yearTo').value, '2025');
assert.equal(get('topK').value, '5');
assert.equal(get('rounds').value, '3');
assert.equal(get('requestBudget').value, '6');
assert.equal(get('mode').value, 'replay');
assert.equal(get('ranking').value, 'lexical');
assert.deepEqual(sources.map(input => input.checked), [false, true, false]);
assert.equal(get('composer').hidden, false);
get('question').value += '，重点比较测试方法';
assert.equal(get('requestBudget').value, '6');
assert.deepEqual(sources.map(input => input.checked), [false, true, false]);
checks.push('editing_question_preserves_years_sources_and_request_budget');

console.log(JSON.stringify({kind: 'minimal_dom_interaction_semantics_not_visual_qa', passed: checks.length, checks}, null, 2));
