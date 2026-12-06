"""Collect US policy rates and FINRA margin debt independently of recession scores."""
import json
import math
import re
import sys
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from urllib.parse import urljoin

from fetch_fred import DATA_DIR, FRED_API_KEY, fetch_latest_series, write_json
from risk_model import VERSION, contributions, score

FINRA_URL = 'https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics'
FED_CALENDAR = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
FRED_LOWER = 'https://fred.stlouisfed.org/series/DFEDTARL'
FRED_UPPER = 'https://fred.stlouisfed.org/series/DFEDTARU'


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.links, self.text = [], [], []
        self.row, self.cell = None, None

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.links.extend(v for k, v in attrs if k == 'href')
        if tag == 'tr':
            self.row = []
        if tag in ('td', 'th'):
            self.cell = []

    def handle_data(self, data):
        self.text.append(data)
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None:
            if self.row is not None:
                self.row.append(' '.join(self.cell).strip())
            self.cell = None
        if tag == 'tr' and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def get_html(url):
    with urlopen(Request(url, headers={'User-Agent': 'MacroRadar/1.0 (public economic data dashboard)'}), timeout=25) as response:
        return response.read().decode('utf-8')


def parse_margin(html):
    page = Page()
    page.feed(html)
    if not re.search(r'\$\s*millions', ' '.join(page.text), re.I):
        raise ValueError('Unrecognized FINRA units')
    debt_column = None
    values = {}
    for row in page.rows:
        if any('Month/Year' in cell for cell in row):
            debt_column = next((i for i, cell in enumerate(row)
                                if 'Debit Balances' in cell and 'Securities Margin Accounts' in cell), None)
            continue
        if not row or not re.fullmatch(r'[A-Za-z]{3}-\d{2,4}', row[0]):
            continue
        if debt_column is None or len(row) <= debt_column:
            raise ValueError('Missing FINRA debt column')
        month = datetime.strptime(row[0], '%b-%y' if len(row[0]) == 6 else '%b-%Y').strftime('%Y-%m')
        amount = float(row[debt_column].replace(',', ''))
        if not math.isfinite(amount) or amount <= 0 or month in values:
            raise ValueError('Invalid FINRA observation')
        values[month] = amount
    if not values:
        raise ValueError('No FINRA observations')
    latest = max(values)
    year, month = map(int, latest.split('-'))
    previous_month = (date(year, month, 1) - timedelta(days=1)).strftime('%Y-%m')
    previous_year = f'{year - 1:04d}-{month:02d}'
    def growth(reference):
        return (values[latest] / values[reference] - 1) * 100 if reference in values else None
    return {'as_of': latest, 'debt_millions_usd': values[latest],
            'mom_pct': growth(previous_month), 'yoy_pct': growth(previous_year),
            'history': [{'month': m, 'value': values[m]} for m in sorted(values)],
            'source_url': FINRA_URL, 'unit': 'million USD'}


def build_rates(lower, upper):
    low = {item['date']: item['value'] for item in lower}
    high = {item['date']: item['value'] for item in upper}
    # Never silently combine a fresh bound with an older one.
    if not low or not high or max(low) != max(high):
        raise ValueError('Rate observation dates differ')
    history = []
    for day in sorted(low.keys() & high.keys()):
        if not all(math.isfinite(v) for v in (low[day], high[day])) or low[day] > high[day]:
            raise ValueError('Invalid target range')
        history.append({'date': day, 'lower': low[day], 'upper': high[day]})
    changes = []
    for before, after in zip(history, history[1:]):
        dl, du = after['lower'] - before['lower'], after['upper'] - before['upper']
        if dl or du:
            changes.append({**after, 'delta_pp': ((dl + du) / 2),
                            'direction': 'hike' if dl > 0 and du > 0 else 'cut' if dl < 0 and du < 0 else 'range_change'})
    latest = history[-1]
    as_of = date.fromisoformat(latest['date'])
    try:
        anniversary = as_of.replace(year=as_of.year - 1)
    except ValueError:
        anniversary = as_of.replace(year=as_of.year - 1, day=28)
    baseline = next((item for item in reversed(history) if item['date'] <= anniversary.isoformat()), None)
    # A missing year-ago observation must not turn into a misleading annual change.
    if baseline and (anniversary - date.fromisoformat(baseline['date'])).days > 7:
        baseline = None
    annual = ((latest['lower'] + latest['upper'] - baseline['lower'] - baseline['upper']) / 2) if baseline else None
    cutoff = (as_of - timedelta(days=730)).isoformat()
    return {'as_of': latest['date'], 'lower': latest['lower'], 'upper': latest['upper'],
            'last_change': changes[-1] if changes else None, 'annual_delta_pp': annual,
            'history': [item for item in history if item['date'] >= cutoff],
            'recent_changes': changes[-8:], 'source_urls': [FRED_LOWER, FRED_UPPER]}


def statement_links(html, today):
    page = Page()
    page.feed(html)
    links = {}
    for href in page.links:
        url = urljoin(FED_CALENDAR, href)
        match = re.fullmatch(r'https://www\.federalreserve\.gov/newsevents/pressreleases/monetary(\d{8})a\.htm', url)
        if match:
            day = datetime.strptime(match[1], '%Y%m%d').date()
            if day <= today:
                links[day.isoformat()] = url
    if not links:
        raise ValueError('No FOMC statement links')
    return sorted(links.items(), reverse=True)


def parse_decision(html, day, url):
    page = Page()
    page.feed(html)
    text = ' '.join(' '.join(page.text).split())
    # Match the Committee's decision, not dissenting voters or forward guidance.
    match = re.search(r'(?:the\s+)?Committee decided to (maintain|raise|lower|increase|reduce) the target range for the federal funds rate\b', text, re.I)
    if not match:
        raise ValueError('Unrecognized FOMC decision wording')
    action = {'maintain': 'hold', 'raise': 'hike', 'increase': 'hike', 'lower': 'cut', 'reduce': 'cut'}[match[1].lower()]
    return {'date': day, 'action': action, 'source_url': url}


def collect_rates():
    if not FRED_API_KEY:
        raise ValueError('FRED API key is missing')
    return build_rates(fetch_latest_series('DFEDTARL', 10000), fetch_latest_series('DFEDTARU', 10000))


def collect_decision():
    day, url = statement_links(get_html(FED_CALENDAR), datetime.now(timezone.utc).date())[0]
    return parse_decision(get_html(url), day, url)


def update_composite(context):
    path = DATA_DIR / 'macro_latest.json'
    try:
        macro = json.loads(path.read_text(encoding='utf-8'))
        latest = macro['latest']
    except (OSError, ValueError, KeyError, TypeError):
        return
    rates = (context.get('rates') or {}).get('data') or {}
    margin = (context.get('margin') or {}).get('data') or {}
    latest.update(policy_upper=rates.get('upper'), policy_annual_delta=rates.get('annual_delta_pp'),
                  margin_yoy=margin.get('yoy_pct'), policy_upper_date=rates.get('as_of'),
                  margin_yoy_date=f"{margin['as_of']}-01" if margin.get('as_of') else None)
    macro['risk_score'] = score(latest)
    macro['score_contributions'] = contributions(latest)
    macro['score_model'] = VERSION
    macro['score_updated_at'] = context['checked_at']
    macro['score_inputs'] = {key: {field: (context.get(key) or {}).get(field) for field in ('ok', 'updated_at')} for key in ('rates', 'margin')}
    write_json(path, macro)


def main():
    destination = DATA_DIR / 'market_context.json'
    try:
        previous = json.loads(destination.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}
    now = datetime.now(timezone.utc).isoformat()
    output = {'checked_at': now}
    failures = []
    for name, collect in [('rates', collect_rates), ('margin', lambda: parse_margin(get_html(FINRA_URL))), ('decision', collect_decision)]:
        try:
            data = collect()
            output[name] = {'ok': True, 'updated_at': now, 'data': data}
            print(f'{name}: collected')
        except Exception:
            old = previous.get(name) or {}
            output[name] = {'ok': False, 'updated_at': old.get('updated_at'), 'data': old.get('data')}
            failures.append(name)
            # Do not print network exceptions, which may contain credentials.
            print(f'{name}: collection failed; previous data retained', file=sys.stderr)
    write_json(destination, output)
    update_composite(output)
    # A decision-page outage is optional: rate direction remains available with an explicit notice.
    return int(any(name in failures for name in ('rates', 'margin')))


if __name__ == '__main__':
    sys.exit(main())
