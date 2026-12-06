import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

spec = importlib.util.spec_from_file_location('fetch_fred', Path(__file__).resolve().parents[1] / 'scripts/fetch_fred.py')
fred = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fred)


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.data_dir = Path(self.directory.name)
        self.patcher = patch.object(fred, 'DATA_DIR', self.data_dir)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.old = {'updated_at': '2026-01-01T00:00:00+00:00', 'latest': {key: 1 for key in fred.SERIES_MAP}}
        fred.write_json(self.data_dir / 'macro_latest.json', self.old)

    def test_success_retains_one_previous_snapshot_and_no_key(self):
        with patch.object(fred, 'FRED_API_KEY', 'test-secret'), patch.object(fred, 'fetch_latest_series', return_value=[{'date': '2026-12-01', 'value': 2}]):
            self.assertEqual(fred.main(), 0)
            self.assertEqual(fred.main(), 0)
        content = (self.data_dir / 'macro_latest.json').read_text(encoding='utf-8')
        data = json.loads(content)
        self.assertEqual(data['previous']['latest']['t10y2y'], 2)
        self.assertNotIn('previous', data['previous'])
        self.assertNotIn('test-secret', content)
        self.assertTrue(json.loads((self.data_dir / 'update_status.json').read_text())['ok'])

    def test_partial_failure_preserves_snapshot_and_sanitizes_logs(self):
        before = (self.data_dir / 'macro_latest.json').read_bytes()
        stderr = io.StringIO()
        with patch.object(fred, 'FRED_API_KEY', 'test-secret'), patch.object(fred, 'fetch_latest_series', side_effect=[ [{'date': '2026-12-01', 'value': 2}], RuntimeError('https://example.invalid?api_key=test-secret') ]), contextlib.redirect_stderr(stderr):
            self.assertEqual(fred.main(), 1)
        self.assertEqual((self.data_dir / 'macro_latest.json').read_bytes(), before)
        self.assertNotIn('test-secret', stderr.getvalue())
        status = (self.data_dir / 'update_status.json').read_text(encoding='utf-8')
        self.assertFalse(json.loads(status)['ok'])
        self.assertNotIn('test-secret', status)

    def test_missing_key_preserves_data(self):
        with patch.object(fred, 'FRED_API_KEY', None), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(fred.main(), 1)
        self.assertEqual(json.loads((self.data_dir / 'macro_latest.json').read_text()), self.old)

    def test_transient_failure_retries(self):
        response = io.StringIO(json.dumps({'observations': [{'date': '2026-12-01', 'value': '1.5'}, {'date': '2026-11-30', 'value': '.'}]}))
        with patch.object(fred, 'urlopen', side_effect=[URLError('offline'), response]) as request, patch.object(fred.time, 'sleep'):
            self.assertEqual(fred.fetch_latest_series('T10Y2Y'), [{'date': '2026-12-01', 'value': 1.5}])
            self.assertEqual(request.call_count, 2)

    def test_auth_failure_not_retried_and_error_redacted(self):
        error = HTTPError('https://example.invalid?api_key=test-secret', 400, 'bad key', {}, None)
        with patch.object(fred, 'urlopen', side_effect=error) as request:
            with self.assertRaises(RuntimeError) as caught:
                fred.fetch_latest_series('T10Y2Y')
            self.assertNotIn('test-secret', str(caught.exception))
            self.assertEqual(request.call_count, 1)

    def test_empty_or_non_finite_observations_rejected(self):
        for observations in [[], [{'date': '2026-01-01', 'value': 'NaN'}], [{'date': 'invalid', 'value': '1'}]]:
            with self.subTest(observations=observations), patch.object(fred, 'urlopen', return_value=io.StringIO(json.dumps({'observations': observations}))):
                with self.assertRaises(RuntimeError):
                    fred.fetch_latest_series('T10Y2Y')

    def test_half_point_rounds_like_browser(self):
        values = dict(t10y2y=1, hy_spread=2.5, sahm_rule=0.3, jobless_claims=200000, sloos=-10, sentiment=95)
        self.assertEqual(fred.calculate_risk_score(values), 13)


if __name__ == '__main__':
    unittest.main()
