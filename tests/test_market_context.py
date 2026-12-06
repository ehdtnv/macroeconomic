import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fetch_market_context as market


def table(rows):
    return '<p>shown in $ millions</p><table><tr><th>Month/Year</th><th>Debit Balances in Customers\' Securities Margin Accounts</th></tr>' + ''.join('<tr><td>' + month + '</td><td>' + value + '</td></tr>' for month, value in rows) + '</table>'


def rates(rows):
    return market.build_rates([{'date': d, 'value': lo} for d, lo, hi in rows], [{'date': d, 'value': hi} for d, lo, hi in rows])


class MarketTests(unittest.TestCase):
    def test_margin_units_and_calendar_comparisons(self):
        data = market.parse_margin(table([('Oct-26', '1,200,000'), ('Sep-26', '1,000,000'), ('Oct-25', '800,000')]))
        self.assertEqual(data['as_of'], '2026-10')
        self.assertAlmostEqual(data['mom_pct'], 20)
        self.assertAlmostEqual(data['yoy_pct'], 50)
        self.assertEqual(data['debt_millions_usd'], 1200000)

    def test_missing_month_is_not_substituted(self):
        data = market.parse_margin(table([('Oct-26', '120'), ('Aug-26', '100')]))
        self.assertIsNone(data['mom_pct'])
        self.assertIsNone(data['yoy_pct'])

    def test_bad_finra_structure_or_amount_fails(self):
        for html in [table([('Oct-26', 'NaN')]), table([('Oct-26', '0')]), table([('Oct-26', '1'), ('Oct-26', '2')]), table([('Oct-26', '1')]).replace('$ millions', '$ billions'), '<html>Access denied</html>']:
            with self.subTest(html=html), self.assertRaises(ValueError):
                market.parse_margin(html)

    def test_last_actual_change_and_annual_difference(self):
        data = rates([('2025-12-01', 4, 4.25), ('2026-09-01', 3.5, 3.75), ('2026-09-02', 3.75, 4), ('2026-12-01', 3.75, 4)])
        self.assertEqual(data['last_change']['direction'], 'hike')
        self.assertEqual(data['last_change']['date'], '2026-09-02')
        self.assertEqual(data['annual_delta_pp'], -0.25)

    def test_unchanged_series_is_not_a_fomc_hold(self):
        data = rates([('2026-12-01', 3.75, 4), ('2026-12-02', 3.75, 4)])
        self.assertIsNone(data['last_change'])
        self.assertIsNone(data['annual_delta_pp'])

    def test_mismatched_bound_dates_fail(self):
        with self.assertRaises(ValueError):
            market.build_rates([{'date': '2026-12-01', 'value': 3.75}], [{'date': '2026-12-02', 'value': 4}])

    def test_decision_parser_ignores_dissent(self):
        text = '<p>The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent.</p><p>One member preferred to raise the target range.</p>'
        self.assertEqual(market.parse_decision(text, '2026-10-28', 'https://www.federalreserve.gov/example')['action'], 'hold')
        with self.assertRaises(ValueError):
            market.parse_decision('<p>One member preferred to raise the target range.</p>', '2026-10-28', '')

    def test_calendar_excludes_future_and_external_links(self):
        html = '<a href="/newsevents/pressreleases/monetary20261028a.htm">HTML</a><a href="/newsevents/pressreleases/monetary20261209a.htm">Future</a><a href="https://evil.example/newsevents/pressreleases/monetary20261201a.htm">Fake</a>'
        self.assertEqual(len(market.statement_links(html, date(2026, 12, 6))), 1)

    def test_independent_failure_preserves_previous_source(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'market_context.json'
            old = {'updated_at': '2026-12-01T00:00:00Z', 'data': {'as_of': '2026-11'}}
            destination.write_text(json.dumps({'margin': old}), encoding='utf-8')
            with patch.object(market, 'DATA_DIR', Path(directory)), patch.object(market, 'collect_rates', return_value={'lower': 3.75}), patch.object(market, 'get_html', side_effect=RuntimeError('offline')), patch.object(market, 'collect_decision', side_effect=RuntimeError('offline')):
                self.assertEqual(market.main(), 1)
            result = json.loads(destination.read_text(encoding='utf-8'))
            self.assertTrue(result['rates']['ok'])
            self.assertFalse(result['margin']['ok'])
            self.assertEqual(result['margin']['data'], old['data'])
            self.assertEqual(result['margin']['updated_at'], old['updated_at'])


if __name__ == '__main__':
    unittest.main()
