"""계산 담당 파일: 데이터를 받아 오고, 사건을 찾고, 성과를 잽니다."""
import io
import re
import zipfile

import numpy as np
import pandas as pd
import requests

FRENCH = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
INDUSTRY_URL = FRENCH + "10_Industry_Portfolios_CSV.zip"
FACTOR_URL = FRENCH + "F-F_Research_Data_Factors_CSV.zip"
OIL_URLS = [
    "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILWTICO",
    # FRED 접속이 안 될 때 쓰는 예비 주소 (같은 EIA 자료)
    "https://raw.githubusercontent.com/datasets/oil-prices/main/data/wti-daily.csv",
]
INDUSTRIES = {
    "Enrgy": "에너지",
    "HiTec": "기술",
    "Hlth": "헬스케어",
    "Utils": "유틸리티",
    "Telcm": "통신",
    "NoDur": "필수소비재",
    "Durbl": "자동차·내구재",
    "Manuf": "제조",
    "Shops": "유통·서비스",
    "Other": "기타(금융·건설 등)",
}
HORIZONS = [1, 3, 6]
MIN_CASES = 10


# ---------- 1. 데이터 받기 ----------
def download(url):
    reply = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    reply.raise_for_status()
    return reply.content


def parse_french(content):
    """압축 파일 안의 첫 번째 월별 표만 읽어 소수 수익률로 바꿉니다."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        lines = z.read(z.namelist()[0]).decode("latin-1").splitlines()
    head = next(i for i, line in enumerate(lines) if line.strip().startswith(","))
    columns = [c.strip() for c in lines[head].split(",")[1:]]
    rows = {}
    for line in lines[head + 1:]:
        if not re.match(r"^\s*\d{6}\s*,", line):
            break
        cells = [c.strip() for c in line.split(",")]
        rows[pd.Period(cells[0], freq="M")] = [float(c) for c in cells[1:]]
    table = pd.DataFrame.from_dict(rows, orient="index", columns=columns)
    return table.mask(table <= -99) / 100  # -99.99는 '자료 없음' 표시


def load_returns():
    """업종 10개와 시장 전체의 월 수익률"""
    industry = parse_french(download(INDUSTRY_URL))[list(INDUSTRIES)]
    factors = parse_french(download(FACTOR_URL))
    market = (factors["Mkt-RF"] + factors["RF"]).rename("market")
    return industry.rename(columns=INDUSTRIES).join(market, how="inner").dropna()


def load_oil():
    """WTI 유가의 월말 가격"""
    error = None
    for url in OIL_URLS:
        try:
            raw = pd.read_csv(io.BytesIO(download(url)))
            dates = pd.to_datetime(raw.iloc[:, 0])
            price = pd.to_numeric(raw.iloc[:, 1], errors="coerce")
            daily = pd.Series(price.values, index=dates).dropna()
            return daily.groupby(daily.index.to_period("M")).last()
        except Exception as e:  # 첫 주소가 실패하면 예비 주소로
            error = e
    raise RuntimeError(f"유가 데이터를 받지 못했습니다: {error}")


# ---------- 2. 사건 찾기 ----------
def find_events(oil, lookback, threshold, rising, gap):
    """유가가 lookback개월 동안 threshold 이상 움직인 달. 사건 사이는 gap개월 이상 띄웁니다."""
    change = (oil / oil.shift(lookback) - 1).dropna()
    hit = change >= threshold if rising else change <= -threshold
    events, last = [], None
    for month in change.index[hit]:
        if last is None or (month - last).n >= gap:
            events.append(month)
            last = month
    return change, events


# ---------- 3. 성과 재기 ----------
def future_excess(returns, horizon):
    """다음 달부터 horizon개월 동안 (업종 누적수익률 - 시장 누적수익률)"""
    growth = (1 + returns).cumprod()
    future = growth.shift(-horizon) / growth - 1
    return future.drop(columns="market").sub(future["market"], axis=0).dropna()


def chance_probability(values, positions):
    """사건 날짜를 통째로 밀어 봤을 때, 이만큼 큰 차이가 우연히 나오는 비율"""
    size, base = len(values), values.mean()
    observed = abs(values[positions].mean() - base)
    shifts = np.arange(1, size)[:, None]
    shifted = values[(np.asarray(positions) + shifts) % size].mean(axis=1)
    return (1 + np.sum(np.abs(shifted - base) >= observed - 1e-12)) / size


def analyze(returns, change, events):
    """업종 x 기간별 요약표와, 상세 화면에 쓸 사건별 결과"""
    rows, cases = [], {}
    for horizon in HORIZONS:
        excess = future_excess(returns, horizon)
        excess = excess.loc[excess.index.isin(change.index)]
        used = [e for e in events if e in excess.index]
        if not used:
            continue
        positions = excess.index.get_indexer(used)
        middle = len(excess) // 2
        for industry in excess.columns:
            values = excess[industry].to_numpy()
            picked = values[positions]
            base = values.mean()
            early, late = picked[positions < middle], picked[positions >= middle]
            chance = chance_probability(values, positions)
            same_side = (
                min(len(early), len(late)) >= 3
                and (early.mean() - base) * (late.mean() - base) > 0
            )
            if len(picked) < MIN_CASES:
                verdict = "사례 부족"
            elif chance < 0.05 and same_side:
                verdict = "비교적 일관됨"
            else:
                verdict = "우연과 구분 어려움"
            rows.append({
                "업종": industry,
                "기간": horizon,
                "사례": len(picked),
                "성공률": (picked > 0).mean(),
                "평소": (values > 0).mean(),
                "평균초과": picked.mean(),
                "평소초과": base,
                "전반": early.mean() if len(early) else np.nan,
                "후반": late.mean() if len(late) else np.nan,
                "우연확률": chance,
                "판정": verdict,
            })
            cases[industry, horizon] = pd.Series(picked, index=used)
    return pd.DataFrame(rows), cases
