(function (root) {
  'use strict';
  const finite = n => typeof n === 'number' && Number.isFinite(n);
  const signed = (value, digits = 2) => finite(value) ? `${value > 0 ? '+' : ''}${value.toFixed(digits)}` : '자료 부족';
  function rateView(section, decision) {
    const data = section?.data;
    if (!data || !finite(data.lower) || !finite(data.upper) || data.lower > data.upper || !Number.isFinite(Date.parse(data.as_of))) return null;
    const change = data.last_change;
    const direction = { hike: '인상 방향', cut: '인하 방향', range_change: '목표 범위 변경' }[change?.direction] || '방향 판정 자료 부족';
    const statement = decision?.data;
    const compatibleHold = decision?.ok === true && statement?.action === 'hold' && change &&
      statement.date >= change.date && statement.date <= data.as_of;
    const label = compatibleHold && ['hike', 'cut'].includes(change.direction)
      ? `${change.direction === 'hike' ? '인상' : '인하'} 후 동결` : `최근 변경: ${direction}`;
    return { label, range: `${data.lower.toFixed(2)}~${data.upper.toFixed(2)}%`,
      change: change ? `${change.date} · ${signed(change.delta_pp)}%p (효력 발생일)` : '수집 구간에 변경 기록 없음',
      annual: finite(data.annual_delta_pp) ? `${signed(data.annual_delta_pp)}%p` : '비교 데이터 부족',
      decision: statement ? `${statement.date}: ${{ hold: '동결', hike: '인상', cut: '인하' }[statement.action] || '판정 불가'}${decision.ok ? '' : ' · 이전 확인 자료'}` : 'FOMC 결정문 확인 불가',
      history: Array.isArray(data.history) ? data.history.filter(item => item && typeof item.date === 'string' && finite(item.lower) && finite(item.upper)) : [] };
  }
  function marginView(section) {
    const data = section?.data;
    if (!data || !finite(data.debt_millions_usd) || data.debt_millions_usd <= 0 || !/^\d{4}-(0[1-9]|1[0-2])$/.test(data.as_of)) return null;
    return { amount: `${(data.debt_millions_usd / 1000).toLocaleString('en-US', { maximumFractionDigits: 2 })} 십억 달러`,
      month: data.as_of, mom: finite(data.mom_pct) ? `${signed(data.mom_pct)}%` : '전월 자료 없음',
      yoy: finite(data.yoy_pct) ? `${signed(data.yoy_pct)}%` : '전년 동월 자료 없음',
      history: Array.isArray(data.history) ? data.history.filter(item => item && typeof item.month === 'string' && finite(item.value)) : [] };
  }
  function freshness(section, offline, now = Date.now()) {
    if (!section?.data) return '데이터 없음 · 다음 수집 후 표시됩니다.';
    const updated = Date.parse(section.updated_at);
    const old = !Number.isFinite(updated) || now - updated > 36 * 3600000;
    const warning = offline || section.ok !== true || old;
    const when = Number.isFinite(updated) ? new Date(updated).toLocaleString('ko-KR', { timeZone: 'Asia/Seoul' }) : '확인 불가';
    return `${warning ? '갱신 확인 필요 · 이전 자료' : '수집 완료'} / 수집: ${when} (한국시간)`;
  }
  const api = { rateView, marginView, freshness };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }
  root.MarketContext = api;
  const text = (id, value) => { document.getElementById(id).textContent = value; };
  function chart(id, labels, datasets) {
    if (typeof Chart === 'undefined') return;
    Chart.getChart(id)?.destroy();
    new Chart(document.getElementById(id), { type: 'line', data: { labels, datasets }, options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { labels: { color: '#cbd5e1' } } },
      scales: { x: { ticks: { color: '#94a3b8', maxTicksLimit: 5 }, grid: { display: false } },
        y: { ticks: { color: '#94a3b8' }, grid: { color: '#1e293b' } } }
    } });
  }
  function render(payload, offline) {
    const rates = rateView(payload?.rates, payload?.decision);
    const margin = marginView(payload?.margin);
    text('rate-status', freshness(rates ? payload.rates : null, offline));
    text('margin-status', freshness(margin ? payload.margin : null, offline));
    if (!rates) {
      text('rate-direction', '금리 데이터 확인 불가');
      text('rate-date', '금리 관측일: 자료 없음');
      text('rate-decision', 'FOMC 결정문 확인 불가');
    }
    if (!margin) text('margin-month', '발표 기준 월: 자료 없음');
    if (rates) {
      text('rate-direction', rates.label);
      text('rate-range', rates.range);
      text('rate-date', `금리 관측일: ${payload.rates.data.as_of}`);
      text('rate-last-change', rates.change);
      text('rate-annual', rates.annual);
      text('rate-decision', rates.decision);
      chart('chart-policy-rate', rates.history.map(item => item.date), [
        { label: '상단 (%)', data: rates.history.map(item => item.upper), borderColor: '#38bdf8', stepped: true, pointRadius: 0 },
        { label: '하단 (%)', data: rates.history.map(item => item.lower), borderColor: '#818cf8', stepped: true, pointRadius: 0 }
      ]);
    }
    if (margin) {
      text('margin-amount', margin.amount);
      text('margin-month', `발표 기준 월: ${margin.month} (월말 잔액)`);
      text('margin-mom', margin.mom);
      text('margin-yoy', margin.yoy);
      const monthAge = Date.now() - Date.parse(`${margin.month}-01T00:00:00Z`);
      if (monthAge > 120 * 86400000) text('margin-status', freshness(payload.margin, offline) + ' · 기준 월이 4개월 이상 지났습니다.');
      chart('chart-margin-debt', margin.history.map(item => item.month), [
        { label: '마진 부채 (십억 달러)', data: margin.history.map(item => item.value / 1000), borderColor: '#fbbf24', pointRadius: 2 }
      ]);
    }
  }
  async function load() {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    const cacheKey = 'macro-radar-market-context-v1';
    try {
      const response = await fetch(`./public/data/market_context.json?t=${Date.now()}`, { cache: 'no-store', signal: controller.signal });
      if (!response.ok) throw new Error('No market data');
      const data = await response.json();
      if (!rateView(data?.rates, data?.decision) && !marginView(data?.margin)) throw new Error('Invalid market data');
      render(data, false);
      try { localStorage.setItem(cacheKey, JSON.stringify(data)); } catch (_) { /* Storage optional */ }
    } catch (_) {
      let cached = null;
      try { cached = JSON.parse(localStorage.getItem(cacheKey)); } catch (_) { /* Storage optional */ }
      render(cached, true);
    } finally { clearTimeout(timeout); }
  }
  load();
})(typeof globalThis !== 'undefined' ? globalThis : this);
