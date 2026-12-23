"""화면 담당 파일: 버튼, 표, 그래프를 그립니다."""
import altair as alt
import pandas as pd
import streamlit as st

import engine

st.set_page_config(page_title="매크로 충격 검증기", page_icon="🛢️", layout="wide")
st.title("🛢️ 매크로 충격 검증기")
st.write("유가가 크게 움직인 뒤, 미국의 어떤 업종이 시장을 이겼을까요? 그 패턴은 믿을 만할까요?")


@st.cache_data(ttl=86400, show_spinner="데이터를 받는 중입니다…")
def load():
    return engine.load_returns(), engine.load_oil()


try:
    returns, oil = load()
except Exception as error:
    st.error("데이터를 받지 못했습니다. 잠시 뒤 새로고침해 주세요.")
    st.code(str(error))
    st.stop()

# ---------- 입력 ----------
with st.sidebar:
    st.header("조건 정하기")
    rising = st.radio("유가 방향", ["급등", "급락"], horizontal=True) == "급등"
    lookback = st.select_slider("몇 개월 동안의 변화?", [1, 3, 6, 12], value=3)
    threshold = st.slider("몇 % 이상 움직이면 사건?", 5, 50, 20, step=5)
    gap = st.slider("사건 사이 최소 간격(개월)", 1, 12, 6)
    st.caption("간격을 두는 이유: 같은 급등을 여러 번 세지 않기 위해서입니다.")

change, events = engine.find_events(oil, lookback, threshold / 100, rising, gap)
summary, cases = engine.analyze(returns, change, events)
if summary.empty:
    st.warning("조건에 맞는 사건이 없습니다. 왼쪽에서 기준 %를 낮춰 보세요.")
    st.stop()

word = "급등" if rising else "급락"
st.subheader(f"유가 {word} 뒤, 시장을 이긴 비율")
st.caption(
    f"조건: {lookback}개월 동안 {threshold}% 이상 {word} · 사례 {summary['사례'].max()}번 · "
    f"수익률 자료 {returns.index[-1]}까지. "
    "색은 평소 비율과의 차이입니다(파랑: 평소보다 높음, 주황: 낮음). ★는 비교적 일관된 칸입니다."
)

# ---------- 업종 x 기간 지도 ----------
grid = summary.assign(
    기간이름=summary["기간"].astype(str) + "개월 뒤",
    차이=(summary["성공률"] - summary["평소"]) * 100,
    글자=(summary["성공률"] * 100).round().astype(int).astype(str) + "%"
    + summary["판정"].eq("비교적 일관됨").map({True: " ★", False: ""}),
)
base = alt.Chart(grid).encode(
    x=alt.X("기간이름:N", title=None, sort=None, axis=alt.Axis(labelAngle=0, orient="top")),
    y=alt.Y("업종:N", title=None, sort=list(engine.INDUSTRIES.values())),
    tooltip=[
        "업종", "기간이름", "사례", "판정",
        alt.Tooltip("성공률:Q", format=".0%"),
        alt.Tooltip("평소:Q", format=".0%", title="평소 비율"),
        alt.Tooltip("평균초과:Q", format="+.1%", title="평균 초과수익률"),
        alt.Tooltip("우연확률:Q", format=".0%", title="우연일 때 나올 비율"),
    ],
)
cells = base.mark_rect(stroke="white", strokeWidth=2).encode(
    color=alt.Color(
        "차이:Q",
        scale=alt.Scale(range=["#d9822b", "#f3f3f3", "#3b7dd8"], domain=[-30, 0, 30], clamp=True),
        legend=alt.Legend(title="평소와 차이(%p)"),
    )
)
labels = base.mark_text(fontSize=14, color="#111").encode(text="글자:N")
st.altair_chart((cells + labels).properties(height=400), width="stretch")

stars = int(summary["판정"].eq("비교적 일관됨").sum())
st.info(
    f"칸 {len(summary)}개 중 ★는 {stars}개입니다. 아무 관계가 없어도 5% 기준이면 "
    f"약 {len(summary) * 0.05:.1f}개는 우연히 눈에 띌 수 있으니, ★도 확정이 아니라 더 살펴볼 후보로 보세요."
)

# ---------- 상세 ----------
st.subheader("한 칸 자세히 보기")
left, right = st.columns(2)
industry = left.selectbox("업종", list(engine.INDUSTRIES.values()))
horizons = sorted(summary["기간"].unique().tolist())
horizon = right.selectbox(
    "기간", horizons, index=min(1, len(horizons) - 1), format_func=lambda h: f"{h}개월 뒤"
)
row = summary[(summary["업종"] == industry) & (summary["기간"] == horizon)].iloc[0]
case = cases[industry, horizon]

a, b, c = st.columns(3)
a.metric("시장을 이긴 비율", f"{row['성공률']:.0%}", f"평소 {row['평소']:.0%}", delta_color="off", delta_arrow="off")
b.metric("평균 초과수익률", f"{row['평균초과']:+.1%}", f"평소 {row['평소초과']:+.1%}", delta_color="off", delta_arrow="off")
c.metric("사례 수", f"{row['사례']}번")

early = "-" if pd.isna(row["전반"]) else f"{row['전반']:+.1%}"
late = "-" if pd.isna(row["후반"]) else f"{row['후반']:+.1%}"
chance = "1% 미만" if row["우연확률"] < 0.01 else f"{row['우연확률']:.0%}"
st.markdown(
    f"""
- **판정:** {row['판정']}
- **과거를 반으로 나눈 평균:** 앞쪽 절반 {early}, 뒤쪽 절반 {late}
- **우연일 때 이만큼 차이가 날 비율:** {chance}
"""
)

table = pd.DataFrame({
    "사건": case.index.astype(str),
    "유가 변화": change.loc[case.index].values,
    "초과수익률": case.values,
})
table["결과"] = (table["초과수익률"] > 0).map({True: "시장보다 높음", False: "시장보다 낮음"})
bars = alt.Chart(table).mark_bar().encode(
    x=alt.X("사건:N", title="사건이 확인된 달", sort=None),
    y=alt.Y("초과수익률:Q", title="시장 대비 초과수익률", axis=alt.Axis(format="+.0%")),
    color=alt.Color(
        "결과:N", title=None,
        scale=alt.Scale(domain=["시장보다 높음", "시장보다 낮음"], range=["#3b7dd8", "#d9822b"]),
    ),
    tooltip=["사건", alt.Tooltip("유가 변화:Q", format="+.0%"), alt.Tooltip("초과수익률:Q", format="+.1%")],
)
st.altair_chart(bars.properties(height=300), width="stretch")

# ---------- 유가와 사건 ----------
st.subheader("유가와 사건 시점")
prices = pd.DataFrame({"월": oil.index.to_timestamp(), "유가": oil.values})
line = alt.Chart(prices).mark_line(color="#888").encode(
    x=alt.X("월:T", title=None), y=alt.Y("유가:Q", title="WTI (달러/배럴, 월말)")
)
dots = alt.Chart(prices[oil.index.isin(events)]).mark_circle(size=80, color="#d9822b", opacity=1).encode(
    x="월:T", y="유가:Q", tooltip=[alt.Tooltip("월:T", format="%Y-%m"), "유가"]
)
st.altair_chart((line + dots).properties(height=260), width="stretch")

with st.expander("계산 방법과 한계"):
    st.markdown(
        f"""
- **언제 투자했다고 보나:** 월말에 사건을 확인하고 **다음 달부터** 보유한 것으로 계산합니다.
- **성공이란:** 업종의 누적수익률이 미국 시장 전체보다 높으면 성공입니다.
- **★의 조건:** 사례 {engine.MIN_CASES}번 이상, 우연일 때 나올 비율 5% 미만, 과거 앞뒤 절반의 방향이 같음.
- **빠진 것:** 거래 비용과 세금은 넣지 않았습니다.
- **주의:** 유가가 원인이라는 뜻이 아닙니다. 경기나 금리가 함께 움직였을 수 있습니다.
- **조건을 바꿔 가며 좋은 결과만 고르면** 우연을 고르게 됩니다. 조건은 먼저 정하고 결과를 보세요.
"""
    )
st.caption(
    "자료: [Kenneth R. French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) · "
    "[미국 EIA, FRED DCOILWTICO](https://fred.stlouisfed.org/series/DCOILWTICO). 투자 권유가 아닌 학습용입니다."
)
