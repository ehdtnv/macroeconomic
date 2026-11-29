import os
import json
import requests
from datetime import datetime, timezone

FRED_API_KEY = os.environ.get("FRED_API_KEY")
BASE_URL = "https://api.stlouisfed.org/fred/series/observations"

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
    res = requests.get(BASE_URL, params=params, timeout=15)
    res.raise_for_status()
    observations = res.json().get("observations", [])
    
    # '.' (발표 전 결측치) 제거 및 숫자 변환
    valid = [
        {"date": obs["date"], "value": float(obs["value"])}
        for obs in observations if obs["value"] != "."
    ]
    return valid

def calculate_risk_score(latest):
    # 프로토타입과 동일한 정규화 및 가중치 산출 로직
    s_t10y2y = max(0, min(100, (1.0 - latest["t10y2y"]) / 2.0 * 100))
    s_hy = max(0, min(100, (latest["hy_spread"] - 2.5) / 4.5 * 100))
    s_sahm = max(0, min(100, (latest["sahm_rule"] / 0.6) * 100))
    # ICSA는 명 단위이므로 만 명 단위로 변환 후 계산
    claims_k = latest["jobless_claims"] / 1000.0
    s_claims = max(0, min(100, (claims_k - 200) / 150 * 100))
    s_sloos = max(0, min(100, (latest["sloos"] + 10) / 60 * 100))
    s_sent = max(0, min(100, (95 - latest["sentiment"]) / 45 * 100))

    total_score = round(
        s_t10y2y * 0.20 +
        s_hy * 0.20 +
        s_sahm * 0.25 +
        s_claims * 0.10 +
        s_sloos * 0.15 +
        s_sent * 0.10
    )
    return total_score

def main():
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
        "risk_score": risk_score,
        "latest": latest_values,
        "history": raw_history
    }

    os.makedirs("public/data", exist_ok=True)
    with open("public/data/macro_latest.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"업데이트 완료: 위험 지수 {risk_score}점")

if __name__ == "__main__":
    main()
