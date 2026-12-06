import os
import json
import math
import time
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from urllib.error import HTTPError, URLError
from datetime import datetime, timezone

FRED_API_KEY = os.environ.get("FRED_API_KEY")
BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
DATA_DIR = Path(__file__).resolve().parents[1] / "public" / "data"

# 수집할 FRED 시리즈 ID 매핑
SERIES_MAP = {
    "t10y2y": "T10Y2Y",           # 10년-2년 장단기 금리차 (%p)
    "hy_spread": "BAMLH0A0HYM2",  # 하이일드 스프레드 (%p)
    "sahm_rule": "SAHMREALTIME",  # 삼의 법칙 실시간 지수 (%p)
    "jobless_claims": "ICSA",     # 주간 신규 실업수당 청구건수 (명)
    "sloos": "DRTSCILM",          # 은행 기업대출 태도 강화 비율 (%)
    "sentiment": "UMCSENT"        # 미시간대 소비자심리지수 (ISM 대체 선행지표)
}

def fetch_latest_series(series_id, limit=60):
    params = {
        "series_id": series_id,
        "api_key": FRED_API_KEY,
        "file_type": "json",
        "sort_order": "desc",
        "limit": limit
    }
    # Never propagate a URL-bearing exception: the query contains the API key.
    for attempt in range(3):
        try:
            with urlopen(BASE_URL + "?" + urlencode(params), timeout=15) as response:
                observations = json.load(response)["observations"]
            break
        except HTTPError as error:
            retryable = error.code == 429 or error.code >= 500
            if not retryable or attempt == 2:
                raise RuntimeError(f"FRED 요청 실패: {series_id}, HTTP {error.code}") from None
        except (URLError, TimeoutError, OSError):
            if attempt == 2:
                raise RuntimeError(f"FRED 연결 실패: {series_id}") from None
        except (ValueError, KeyError, TypeError):
            raise RuntimeError(f"FRED 응답 형식 오류: {series_id}") from None
        time.sleep(2 ** attempt)
    
    # '.' (발표 전 결측치) 제거 및 숫자 변환
    try:
        valid = [
            {"date": obs["date"], "value": float(obs["value"])}
            for obs in observations if obs["value"] != "."
        ]
        for item in valid:
            datetime.strptime(item["date"], "%Y-%m-%d")
            if not math.isfinite(item["value"]):
                raise ValueError("Non-finite value")
        if not valid:
            raise ValueError("No observations")
    except (ValueError, KeyError, TypeError):
        raise RuntimeError(f"FRED 관측값 검증 실패: {series_id}") from None
    return valid

def calculate_risk_score(latest):
    # 프로토타입과 동일한 정규화 및 가중치 산출 로직
    s_t10y2y = max(0, min(100, (1.0 - latest["t10y2y"]) / 2.0 * 100))
    s_hy = max(0, min(100, (latest["hy_spread"] - 2.5) / 4.5 * 100))
    s_sahm = max(0, min(100, (latest["sahm_rule"] / 0.6) * 100))
    # ICSA는 명 단위이므로 천 명 단위로 변환 후 계산
    claims_k = latest["jobless_claims"] / 1000.0
    s_claims = max(0, min(100, (claims_k - 200) / 150 * 100))
    s_sloos = max(0, min(100, (latest["sloos"] + 10) / 60 * 100))
    s_sent = max(0, min(100, (95 - latest["sentiment"]) / 45 * 100))

    total_score = math.floor(
        s_t10y2y * 0.20 +
        s_hy * 0.20 +
        s_sahm * 0.25 +
        s_claims * 0.10 +
        s_sloos * 0.15 +
        s_sent * 0.10 + 0.5
    )
    return total_score

def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def read_previous(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        datetime.fromisoformat(data["updated_at"])
        if all(type(data["latest"][key]) in (int, float) and math.isfinite(data["latest"][key]) for key in SERIES_MAP):
            return {"updated_at": data["updated_at"], "latest": data["latest"]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def collect():
    if not FRED_API_KEY:
        raise ValueError("FRED_API_KEY 환경변수가 설정되지 않았습니다.")

    raw_history = {}
    latest_values = {}

    for key, series_id in SERIES_MAP.items():
        data = fetch_latest_series(series_id)
        raw_history[key] = list(reversed(data)) # 과거 -> 최신순 정렬
        latest_values[key] = data[0]["value"]
        latest_values[f"{key}_date"] = data[0]["date"]

    risk_score = calculate_risk_score(latest_values)

    output = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "legacy_risk_score": risk_score,
        "risk_score": None,
        "score_model": "eight-factor-v2",
        "latest": latest_values,
        "history": raw_history
    }
    previous = read_previous(DATA_DIR / "macro_latest.json")
    if previous:
        output["previous"] = previous
    write_json(DATA_DIR / "macro_latest.json", output)

    print("기본 지표 수집 완료. 종합 점수는 금리·마진 부채 수집 단계에서 계산합니다.")


def main():
    attempted_at = datetime.now(timezone.utc).isoformat()
    try:
        collect()
    except Exception:
        # Keep the last complete snapshot; never print arbitrary exception text.
        write_json(DATA_DIR / "update_status.json", {
            "attempted_at": attempted_at, "ok": False,
            "message": "데이터 갱신 실패. 마지막 성공 데이터를 유지합니다."
        })
        print("데이터 갱신 실패. API 키 설정, FRED 응답 및 네트워크를 확인하세요.", file=sys.stderr)
        return 1
    write_json(DATA_DIR / "update_status.json", {"attempted_at": attempted_at, "ok": True})
    return 0

if __name__ == "__main__":
    sys.exit(main())
