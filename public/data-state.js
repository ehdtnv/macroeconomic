(function (root) {
  'use strict';
  const METRICS = [
    ['t10y2y', '장단기 금리차', 0.20, v => (1 - v) / 2 * 100],
    ['hy_spread', '하이일드 스프레드', 0.20, v => (v - 2.5) / 4.5 * 100],
    ['sahm_rule', '삼의 법칙', 0.25, v => v / 0.6 * 100],
    ['jobless_claims', '신규 실업수당', 0.10, v => (v / 1000 - 200) / 150 * 100],
    ['sloos', '은행 대출태도', 0.15, v => (v + 10) / 60 * 100],
    ['sentiment', '소비자심리', 0.10, v => (95 - v) / 45 * 100]
  ];
  const validValues = values => values && METRICS.every(([key]) =>
    typeof values[key] === 'number' && Number.isFinite(values[key]));
  function validSnapshot(data) {
    return Boolean(data && typeof data.updated_at === 'string' &&
      Number.isFinite(Date.parse(data.updated_at)) && validValues(data.latest));
  }
  function breakdown(values) {
    return METRICS.map(([key, label, weight, normalize]) => {
      const risk = Math.max(0, Math.min(100, normalize(values[key])));
      return { key, label, risk, points: risk * weight };
    });
  }
  function score(values) {
    return Math.round(breakdown(values).reduce((sum, item) => sum + item.points, 0));
  }
  function changes(current, previous) {
    const before = breakdown(previous);
    return breakdown(current).map((item, i) => ({ ...item, delta: item.points - before[i].points }))
      .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta));
  }
  function selectSnapshot(network, cached) {
    return [network, cached].filter(validSnapshot)
      .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))[0] || null;
  }
  const api = { METRICS, validValues, validSnapshot, breakdown, score, changes, selectSnapshot };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.MacroData = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
