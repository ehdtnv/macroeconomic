"""Version 2 heuristic; weights/thresholds are not a calibrated recession forecast."""
import math

VERSION = 'eight-factor-v2'
WEIGHTS = {'t10y2y': .16, 'hy_spread': .16, 'sahm_rule': .20,
           'jobless_claims': .08, 'sloos': .12, 'sentiment': .08,
           'policy_upper': .10, 'margin_yoy': .10}


def contributions(values):
    formulas = {
        't10y2y': lambda: (1 - values['t10y2y']) / 2 * 100,
        'hy_spread': lambda: (values['hy_spread'] - 2.5) / 4.5 * 100,
        'sahm_rule': lambda: values['sahm_rule'] / .6 * 100,
        'jobless_claims': lambda: (values['jobless_claims'] / 1000 - 200) / 150 * 100,
        'sloos': lambda: (values['sloos'] + 10) / 60 * 100,
        'sentiment': lambda: (95 - values['sentiment']) / 45 * 100,
        'policy_upper': lambda: 70 * values['policy_upper'] / 6 + 30 * values['policy_annual_delta'] / 2,
        'margin_yoy': lambda: (values['margin_yoy'] + 20) / 60 * 100,
    }
    result = {}
    for key, weight in WEIGHTS.items():
        try:
            required = [key, 'policy_annual_delta'] if key == 'policy_upper' else [key]
            if not all(type(values.get(k)) in (int, float) and math.isfinite(values[k]) for k in required):
                raise ValueError('Missing input')
            raw = formulas[key]()
            result[key] = max(0, min(100, raw)) * weight
        except (KeyError, TypeError, ValueError):
            result[key] = None
    return result


def score(values):
    points = contributions(values)
    return None if any(v is None for v in points.values()) else math.floor(sum(points.values()) + .5)
