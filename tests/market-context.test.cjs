const { test } = require('node:test');
const assert = require('node:assert/strict');
const M = require('../public/market-context.js');
const rates = { ok: true, data: { lower: 3.75, upper: 4, as_of: '2026-12-05', annual_delta_pp: -.5,
  last_change: { date: '2026-09-17', direction: 'hike', delta_pp: .25 } } };
test('hold requires a verified later FOMC decision', () => {
  assert.equal(M.rateView(rates, null).label, '최근 변경: 인상 방향');
  const decision = { ok: true, data: { date: '2026-10-28', action: 'hold' } };
  assert.equal(M.rateView(rates, decision).label, '인상 후 동결');
  assert.equal(M.rateView(rates, { ...decision, ok: false }).label, '최근 변경: 인상 방향');
  assert.equal(M.rateView(rates, { ok: true, data: { date: '2026-08-01', action: 'hold' } }).label, '최근 변경: 인상 방향');
  assert.equal(M.rateView(rates, decision).range, '3.75~4.00%');
});
test('margin converts millions to billions and keeps missing comparisons missing', () => {
  const result = M.marginView({ data: { as_of: '2026-10', debt_millions_usd: 1448360, mom_pct: -2.14, yoy_pct: null } });
  assert.equal(result.amount, '1,448.36 십억 달러');
  assert.equal(result.mom, '-2.14%');
  assert.equal(result.yoy, '전년 동월 자료 없음');
});
test('invalid data cannot produce apparent zero rates or debt', () => {
  assert.equal(M.rateView({ data: { lower: null, upper: 4 } }), null);
  assert.equal(M.marginView({ data: { as_of: '2026-10', debt_millions_usd: 0 } }), null);
});
test('freshness distinguishes missing, failed, offline, and stale collection', () => {
  assert.match(M.freshness(null, false), /데이터 없음/);
  const section = { ok: true, updated_at: '2026-12-06T00:00:00Z', data: {} };
  const now = Date.parse('2026-12-06T01:00:00Z');
  assert.match(M.freshness(section, false, now), /수집 완료/);
  assert.match(M.freshness(section, true, now), /이전 자료/);
  assert.match(M.freshness({ ...section, ok: false }, false, now), /이전 자료/);
  assert.match(M.freshness(section, false, now + 40 * 3600000), /갱신 확인 필요/);
});
