import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from risk_model import score, contributions, WEIGHTS
import fetch_market_context as market

BASE = dict(t10y2y=1, hy_spread=2.5, sahm_rule=0, jobless_claims=200000,
            sloos=-10, sentiment=95, policy_upper=0, policy_annual_delta=0, margin_yoy=-20)


class RiskModelTests(unittest.TestCase):
    def test_new_inputs_add_twenty_points_at_maximum(self):
        self.assertAlmostEqual(sum(WEIGHTS.values()), 1)
        self.assertEqual(score(BASE), 0)
        stressed = {**BASE, 'policy_upper': 6, 'policy_annual_delta': 2, 'margin_yoy': 40}
        self.assertEqual(score(stressed), 20)
        self.assertEqual(contributions(stressed)['policy_upper'], 10)
        self.assertEqual(contributions(stressed)['margin_yoy'], 10)

    def test_missing_values_do_not_become_zero_risk(self):
        for key in [*WEIGHTS, 'policy_annual_delta']:
            self.assertIsNone(score({**BASE, key: None}))
        self.assertEqual(score({**BASE, 'margin_yoy': -100}), 0)

    def test_python_and_browser_match(self):
        fixtures = [BASE, {**BASE, 'policy_annual_delta': None}, {**BASE, 'policy_upper': 4, 'policy_annual_delta': 0, 'margin_yoy': 22.3634609438},
                    {**BASE, 'policy_upper': 6, 'policy_annual_delta': 2, 'margin_yoy': 40},
                    {**BASE, 'policy_upper': 4, 'policy_annual_delta': -2, 'margin_yoy': None},
                    {**BASE, 'sahm_rule': .315, 'policy_upper': 0, 'margin_yoy': -20}]
        directory = Path(__file__).resolve().parents[1]
        result = subprocess.run(['node', '-e', "const fs=require('fs'),m=require('./public/data-state.js');console.log(JSON.stringify(JSON.parse(fs.readFileSync(0,'utf8')).map(m.score)));"],
                                cwd=directory, input=json.dumps(fixtures), text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), [score(v) for v in fixtures])

    def test_collector_writes_eight_factor_snapshot(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(market, 'DATA_DIR', Path(directory)):
            path = Path(directory) / 'macro_latest.json'
            path.write_text(json.dumps({'latest': BASE, 'previous': {'latest': BASE}}))
            context = {'checked_at': '2026-12-06T00:00:00Z',
                       'rates': {'ok': True, 'updated_at': '2026-12-06T00:00:00Z', 'data': {'upper': 6, 'annual_delta_pp': 2, 'as_of': '2026-12-05'}},
                       'margin': {'ok': True, 'updated_at': '2026-12-06T00:00:00Z', 'data': {'yoy_pct': 40, 'as_of': '2026-10'}}}
            market.update_composite(context)
            data = json.loads(path.read_text())
            self.assertEqual(data['risk_score'], 20)
            self.assertEqual(data['score_model'], 'eight-factor-v2')
            self.assertEqual(data['previous']['latest'], BASE)
            context['margin']['data']['yoy_pct'] = None
            market.update_composite(context)
            self.assertIsNone(json.loads(path.read_text())['risk_score'])
