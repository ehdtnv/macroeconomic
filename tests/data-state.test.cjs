const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const M = require('../public/data-state.js');
const fixture = JSON.parse(fs.readFileSync(require('node:path').join(__dirname, '../public/data/macro_latest.json'), 'utf8'));
fixture.latest = { ...fixture.latest, policy_upper: 4, policy_annual_delta: 0, margin_yoy: 20 };

test('validates data, picks freshest snapshot and rejects malformed inputs', () => {
  assert.ok(M.validSnapshot(fixture));
  for (const data of [null, {}, { ...fixture, updated_at: 'invalid' }, { ...fixture, latest: { ...fixture.latest, sentiment: null } }]) {
    assert.equal(M.validSnapshot(data), false);
  }
  const older = { ...fixture, updated_at: '2020-01-01T00:00:00Z' };
  assert.equal(M.selectSnapshot(older, fixture), fixture);
  assert.equal(M.selectSnapshot(null, fixture), fixture);
});

test('weighted contributions reconcile and round half points consistently', () => {
  const before = { t10y2y: 1, hy_spread: 2.5, sahm_rule: 0, jobless_claims: 200000, sloos: -10, sentiment: 95, policy_upper: 0, policy_annual_delta: 0, margin_yoy: -20 };
  const after = { ...before, sahm_rule: 0.3 };
  assert.equal(M.score(before), 0);
  assert.equal(M.score(after), 10);
  assert.equal(M.changes(after, before).reduce((sum, item) => sum + item.delta, 0), 10);
  assert.equal(M.changes(before, before).every(item => item.delta === 0), true);
});

function harness(network, cached, status, storageBlocked = false) {
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      value: 0, min: -1, max: 1, textContent: '', children: [], dataset: {},
      classList: { add() {}, remove() {}, toggle() {} },
      append(...children) { this.children.push(...children); },
      replaceChildren() { this.children = []; },
      addEventListener(event, fn) { this[event] = fn; }
    });
    return elements.get(id);
  }
  const presets = ['live', 'goldilocks', 'tightening', 'recession'].map(key => {
    const el = element(key); el.dataset.preset = key; return el;
  });
  const document = { getElementById: element, createElement: () => ({ style: {}, children: [], setAttribute() {}, append(...items) { this.children.push(...items); } }),
    querySelectorAll: selector => selector === '.preset-btn' ? presets : [] };
  class Chart { constructor(el, options) { this.data = options.data; } update() {} static getChart() {} }
  const context = vm.createContext({ document, Chart, MacroData: M, Date, setTimeout, clearTimeout, AbortController,
    localStorage: { getItem() { if (storageBlocked) throw Error(); return JSON.stringify(cached); }, setItem() { if (storageBlocked) throw Error(); } },
    fetch: async url => { const value = url.includes('update_status') ? status : network; if (value === null) throw Error('offline'); return { ok: true, json: async () => value }; }
  });
  const html = fs.readFileSync(require('node:path').join(__dirname, '../index.html'), 'utf8');
  const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)][0][1].replace(/    loadFredJson\(\);\s*$/, '');
  vm.runInContext(script, context);
  return { context, element, run: () => vm.runInContext('loadFredJson()', context), presets };
}

test('page renders eight risk bars and actual observations without clamping', async () => {
  const data = { ...fixture, updated_at: new Date().toISOString(), latest: { ...fixture.latest, jobless_claims: 600000 }, previous: fixture };
  const h = harness(data, null, { ok: true, attempted_at: data.updated_at });
  await h.run();
  assert.equal(h.element('risk-bars').children.length, 8);
  const claims = h.element('risk-bars').children[3];
  assert.equal(claims.children[1].textContent, '100.0점 · 높음');
  assert.equal(claims.children[2].children.length, 6);
  assert.equal(h.element('risk-score').textContent, M.score(data.latest));
  assert.equal(h.element('observation-dates').children.length, 8);
  assert.match(h.element('score-change').textContent, /이전 수집값 대비/);
  assert.match(h.element('view-mode').textContent, /실제 관측/);
});

test('offline page uses saved data and distinguishes stale/failed collection', async () => {
  const data = { ...fixture, updated_at: '2020-01-01T00:00:00Z' };
  const h = harness(null, data, { ok: false, attempted_at: new Date().toISOString() });
  await h.run();
  assert.match(h.element('data-notice').textContent, /이전 성공 데이터/);
  assert.match(h.element('data-notice').textContent, /36시간/);
  assert.match(h.element('data-notice').textContent, /최근 수집 실패/);
  assert.equal(h.element('retry-data').disabled, false);
});

test('first-visit failure has no invented scores; blocked storage does not prevent success', async () => {
  const failed = harness(null, null, null);
  await failed.run();
  assert.match(failed.element('view-mode').textContent, /실제 데이터 없음/);
  assert.ok(failed.element('risk-bars').children.every(card => card.children[1].textContent === '— · 자료 없음'));
  assert.equal(failed.element('last-updated').textContent, '없음');
  assert.equal(failed.element('risk-score').textContent, '—');
  const success = harness(fixture, null, null, true);
  await success.run();
  assert.match(success.element('view-mode').textContent, /실제 관측/);
  assert.match(success.element('data-notice').textContent, /확인되지 않았습니다/);
});

test('new factors change total and appear in eight-axis contributions', async () => {
  const neutral = { ...fixture.latest, policy_upper: 0, policy_annual_delta: 0, margin_yoy: -20 };
  const stressed = { ...neutral, policy_upper: 6, policy_annual_delta: 2, margin_yoy: 40 };
  assert.equal(M.score(stressed) - M.score(neutral), 20);
  assert.equal(M.breakdown(stressed).length, 8);
  assert.ok(Math.abs(M.METRICS.reduce((sum, item) => sum + item[2], 0) - 1) < 1e-10);
  const h = harness({ ...fixture, latest: stressed }, null, null);
  await h.run();
  assert.match(h.element('policy-contribution').textContent, /10.0 \/ 10점/);
  assert.match(h.element('margin-contribution').textContent, /10.0 \/ 10점/);
  assert.equal(h.element('score-contributions').children.length, 8);
  for (const key of ['policy_upper', 'policy_annual_delta', 'margin_yoy']) {
    assert.equal(M.score({ ...stressed, [key]: null }), null);
  }
});
