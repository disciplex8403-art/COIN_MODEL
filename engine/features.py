"""매수·매도 조건 계산 (장기 = 일봉+4시간봉, 단기 = 10분봉). 연구(research.py)와 모의투자 봇(paper.py)이 같은 코드를 쓴다.

각 함수는 봉 배열과 같은 길이의 True/False 목록을 조건별로 돌려준다 (i 번째 봉 마감 시점에 조건이 맞았는가).
조건 정의는 COND 에 (모드, 방향, 그룹, 이름, 조건 설명, 엑셀 배점, 출처) 로 모아 둔다.
"""
from __future__ import annotations
from . import indicators as ind

# code: (mode, side, group, name, cond, xlsx_weight, source)
#   mode long = 장기(일봉·4시간봉), short = 단기(10분봉) / side BUY·SELL (단기는 UP·DOWN)
COND = {
    # ── 장기 매수: 하락 매집
    "LB_RSI_TURN": ("long", "BUY", "하락 매집", "일봉 과매도 후 반전", "일봉 RSI(14)가 최근 3일 안에 30 이하였고, 오늘 RSI 상승 + 양봉", 8, "엑셀+기존(과매도 진입·탈출 통합)"),
    "LB_RSI4H": ("long", "BUY", "하락 매집", "4시간 RSI 바닥 전환", "4시간봉 RSI가 25~35 구간에서 상승 전환", 7, "엑셀"),
    "LB_BB_BACK": ("long", "BUY", "하락 매집", "볼린저 하단 이탈 후 복귀", "최근 3일 안에 종가가 볼린저밴드(20,2) 하단 아래였다가 다시 밴드 안으로 마감", 7, "엑셀"),
    "LB_VOL_DRY": ("long", "BUY", "하락 매집", "저점 재시험 + 매도 거래량 감소", "30일 저점 5% 안 재시험인데 최근 3일 거래량이 앞선 하락 파동 최대 거래량의 40% 이하", 7, "엑셀"),
    "LB_HIGHER_LOW": ("long", "BUY", "하락 매집", "더 높은 저점", "확정된 직전 두 스윙 저점(좌우 3봉)이 높아졌고 종가가 그 위", 6, "엑셀"),
    "LB_DEEP": ("long", "BUY", "하락 매집", "고점 대비 40% 이상 하락 구간", "종가가 120일 최고가의 60% 이하 (빠질 때 나눠 사는 구간)", 0, "신규(장기 정의)"),
    "LB_CAPIT": ("long", "BUY", "하락 매집", "투매 후 매도세 소진", "최근 5일 안에 −8%↓ 음봉 + 거래량 3배↑, 오늘 거래량 그 절반 이하 + 저점 방어 + 아랫꼬리/양봉", 0, "기존"),
    "LB_SUPPORT": ("long", "BUY", "하락 매집", "지지선 반등 (아랫꼬리)", "30일 저점 3% 안에서 아랫꼬리 50%↑ 남기고 마감", 0, "기존"),
    # ── 장기 매수: 추세 전환
    "LB_EMA4H_X": ("long", "BUY", "추세 전환", "4시간 EMA20>EMA60 돌파", "4시간봉 EMA20이 EMA60을 위로 교차", 10, "엑셀"),
    "LB_EMA60_120": ("long", "BUY", "추세 전환", "EMA60 상승 + EMA120 회복", "일봉 EMA60이 5일 전보다 높고, 최근 5일 안에 종가가 EMA120 위로 올라섬", 8, "엑셀+기존(150일선 회복 통합)"),
    "LB_MACD4H": ("long", "BUY", "추세 전환", "4시간 MACD 골든크로스", "4시간봉 MACD가 시그널선을 위로 교차 (또는 음수 히스토그램 3봉 연속 개선)", 7, "엑셀"),
    "LB_BRK20": ("long", "BUY", "추세 전환", "20일 고점 돌파 (거래량 동반)", "종가가 직전 20일 최고가를 돌파 + 거래량 20일 평균의 1.5배↑", 9, "엑셀+기존(거래량 동반 고점 돌파 통합)"),
    "LB_RSI50": ("long", "BUY", "추세 전환", "일봉 RSI 50 상향 돌파", "최근 3일 안에 RSI가 50을 위로 넘고 지금 50~65", 6, "엑셀"),
    "LB_MA50": ("long", "BUY", "추세 전환", "50일선 회복", "종가가 50일 이동평균 위로 올라섬", 0, "기존"),
    "LB_GOLDEN": ("long", "BUY", "추세 전환", "골든크로스 (20일>100일)", "20일선이 100일선을 위로 교차", 0, "기존"),
    # ── 장기 매수: 거래량 축적
    "LB_OBV": ("long", "BUY", "거래량 축적", "횡보 중 OBV 신고점", "20일 가격 폭 30% 이하 박스권인데 OBV가 20일 최고치 경신", 7, "엑셀"),
    "LB_CMF": ("long", "BUY", "거래량 축적", "CMF 0 상향 돌파", "최근 3일 안에 CMF(20)가 0 위로 올라서고 양수 유지", 6, "엑셀"),
    "LB_VOL_BOX": ("long", "BUY", "거래량 축적", "박스권 거래량 증가", "5일 평균 거래량이 20일 평균의 1.5배↑인데 20일 등락 ±10% 안", 6, "엑셀"),
    "LB_SQZ_UP": ("long", "BUY", "거래량 축적", "변동성 수축 후 상방 이탈", "최근 10일 안에 볼린저 폭이 120일 하위 20%였고, 오늘 상단 돌파 + 거래량 1.5배↑", 6, "엑셀"),
    # ── 장기 매도·청산
    "LS_EMA20_60": ("long", "SELL", "추세 훼손", "EMA20<EMA60 하향 돌파", "일봉 EMA20이 EMA60 아래로 교차, 또는 종가가 두 선 아래 3일 지속(처음)", 15, "엑셀+기존(20일선 이탈·데드크로스 통합)"),
    "LS_SUPPORT": ("long", "SELL", "추세 훼손", "20일 저점 이탈", "종가가 직전 20일 최저가 아래로 마감", 15, "엑셀+기존(지지선 이탈 통합)"),
    "LS_EMA60_120": ("long", "SELL", "추세 훼손", "EMA60 하락 + EMA120 아래 안착", "EMA60이 5일 전보다 낮고, 종가가 EMA120 아래 3일째 (10일 안에 위에 있었음)", 10, "엑셀+기존(150일선 이탈 통합)"),
    "LS_RSI50": ("long", "SELL", "모멘텀 약화", "RSI 50 이탈 후 회복 실패", "3~6일 전 RSI가 50 아래로 내려간 뒤 계속 50 미만", 10, "엑셀"),
    "LS_MACD": ("long", "SELL", "모멘텀 약화", "MACD 데드크로스 + 음수 확대", "최근 3일 안 MACD 데드크로스 + 히스토그램 음수 확대", 10, "엑셀"),
    "LS_OBV_DIV": ("long", "SELL", "분배·수급", "OBV 약세 다이버전스", "가격은 20일 고점인데 OBV는 20일 최고치보다 2%↑ 낮음", 10, "엑셀"),
    "LS_CMF": ("long", "SELL", "분배·수급", "CMF 음수 유지", "CMF(20)가 3일 연속 음수 (10일 안에 양수였음)", 8, "엑셀"),
    "LS_DOWNVOL": ("long", "SELL", "분배·수급", "하락 봉 거래량 우세", "최근 10일 하락일 거래량 합이 상승일의 1.5배↑", 7, "엑셀"),
    "LS_ATR": ("long", "SELL", "위험 관리", "ATR 급증 + 지지 이탈", "ATR(14)가 50일 평균의 1.5배↑ + 20일 저점 이탈", 8, "엑셀"),
    "LS_BTC": ("long", "SELL", "위험 관리", "BTC 하락 전환 + 상대 약세", "BTC가 EMA50 아래 + EMA50 하락, 코인 20일 수익률이 BTC보다 낮음", 7, "엑셀"),
    "LS_EXHAUST": ("long", "SELL", "과열 소진", "급등 후 매수세 소진", "10일 +30%↑ 뒤 거래량 3배 폭발 다음 날 거래량 절반↓ + 윗꼬리", 0, "기존"),
    "LS_RESIST": ("long", "SELL", "과열 소진", "저항선 돌파 실패 (윗꼬리)", "30일 고점 3% 안에서 윗꼬리 50%↑ 남기고 마감", 0, "기존"),
    "LS_ATR_TRAIL": ("long", "SELL", "추세 훼손", "추적 손절선 이탈 (ATR)", "종가가 20일 최고 종가 − ATR×3 아래", 0, "기존"),
    # ── 단기(10분봉): 상방/하방 (같은 조건을 방향만 바꿔 계산)
    "M_RET": ("short", "BOTH", "가격 모멘텀", "10분 변동률 (변동성 대비)", "이번 10분 수익률이 최근 48봉 표준편차의 1.5배를 넘음", 10, "엑셀+기존(단기 급등·급락 가속 통합)"),
    "M_EMA": ("short", "BOTH", "가격 모멘텀", "EMA9/EMA21 정배열", "EMA9가 EMA21 위(아래)이고 두 선 모두 같은 방향 기울기", 10, "엑셀"),
    "M_RVOL": ("short", "BOTH", "거래량", "상대 거래량 1.5배↑", "같은 방향 봉의 거래량(또는 3봉 평균)이 20봉 평균의 1.5배↑", 15, "엑셀+기존"),
    "M_BRKVOL": ("short", "BOTH", "거래량", "돌파 거래량", "20봉 고점(저점) 돌파 + 거래량 20봉 평균의 2배↑", 10, "엑셀+기존(횡보 후 급등 돌파·저점 붕괴 통합)"),
    "M_RSI": ("short", "BOTH", "모멘텀", "RSI 50 돌파/추세 유지", "RSI가 50을 위(아래)로 넘거나, 55~75(25~45)에서 같은 방향으로 움직임", 8, "엑셀"),
    "M_MACD": ("short", "BOTH", "모멘텀", "MACD 히스토그램 확대", "MACD 교차 또는 히스토그램이 같은 방향으로 커짐", 7, "엑셀"),
    "M_BRK": ("short", "BOTH", "돌파", "20봉 고점(저점) 종가 돌파", "종가가 직전 20개 10분봉 최고가(최저가)를 넘음", 10, "엑셀"),
    "M_ATRBRK": ("short", "BOTH", "돌파", "돌파 폭 ATR 0.3배↑", "돌파 폭이 ATR(14)의 0.3배 이상", 5, "엑셀"),
    "M_FLOW": ("short", "BOTH", "수급", "체결 우위 (봉 위치 근사)", "종가가 봉 범위의 상위(하위) 25% + 몸통 50%↑ (체결강도 대신 봉 모양으로 근사)", 8, "엑셀(근사)"),
    "M_PULLBACK": ("short", "BOTH", "추세 눌림", "큰 장 눌림목 재출발", "24시간 ±8%↑ 같은 방향 장에서 최근 3봉 안에 EMA21까지 되돌렸다가 EMA9 위(아래)로 다시 마감", 0, "신규"),
    "M_EXHAUST": ("short", "BOTH", "과열 소진", "단기 과열 반전", "12봉 ±8%↑ 이동 + 거래량 3.5배 + 반대쪽 긴 꼬리(55%↑)", 0, "기존(RSI 78 조건 제외)"),
    "M_SCORE80": ("short", "BOTH", "가격 모멘텀", "급등락 점수표 80점↑", "예전 특이 코인 점수표(거래량 배율·Z점수·10분·5분 변동·가속·거래대금)가 80점 이상 — 5분 변동은 봉 안 절반으로 근사", 0, "특이 코인"),
    "M_SQZ_BRK": ("short", "BOTH", "돌파", "횡보 후 급등(급락) 돌파", "상방: 볼린저 폭이 하위 25%로 눌린 뒤 48봉 최고가를 장대양봉·거래량 3배로 돌파(2시간 +15% 미만) / 하방: 48봉 최저가를 장대음봉·거래량 3배로 이탈", 0, "특이 코인"),
    # ── 변동성 되돌림·재시험 (단기 활발 매매용 후보)
    "V_BB_REVERT": ("short", "BOTH", "되돌림", "밴드 밖 이탈 후 복귀", "직전 봉이 볼린저(20,2) 하단(상단) 밖에서 마감, 이번 봉이 안으로 복귀하며 반대 방향 봉", 0, "신규"),
    "V_RSI_EXT": ("short", "BOTH", "되돌림", "RSI 극단 후 반전", "직전 봉 RSI 25 이하(75 이상)에서 이번 봉 RSI가 돌아서며 반대 방향 봉", 0, "신규"),
    "V_STRETCH": ("short", "BOTH", "되돌림", "평균선에서 과하게 벌어진 뒤 반등", "직전 봉 종가가 EMA20보다 ATR 2.5배 넘게 아래(위), 이번 봉 반대 방향", 0, "신규"),
    "V_RETEST": ("short", "BOTH", "돌파 재시험", "돌파 뒤 되돌림 지지", "최근 6봉 안에 20봉 고점(저점) 돌파 → 돌파선까지 되돌렸다가(ATR 0.5배 이내) 다시 같은 방향 마감", 0, "신규"),
    # ── 급등주 단기매매 판별 로직표 v2 (엑셀): 매수 6개 조건 (하방은 같은 조건을 반대로)
    "X_VOLSPIKE": ("short", "BOTH", "로직표 v2", "거래량 스파이크 2.5배", "같은 방향 봉의 거래량이 직전 20봉 평균의 2.5배 이상", 30, "엑셀 v2"),
    "X_BOXBRK": ("short", "BOTH", "로직표 v2", "박스권 + 볼린저 상단 돌파", "종가가 직전 12봉 최고가(최저가)와 볼린저(20,2) 상단(하단)을 함께 넘음", 25, "엑셀 v2"),
    "X_WICK": ("short", "BOTH", "로직표 v2", "윗꼬리 35% 이하", "같은 방향 봉이고 반대쪽 꼬리가 봉 길이의 35% 이하 (몸통 65%↑)", 20, "엑셀 v2"),
    "X_TREND": ("short", "BOTH", "로직표 v2", "10분봉 정배열 + 유동성", "10분봉 EMA20 > EMA60(하방은 반대) + 24시간 거래대금 100억↑", 10, "엑셀 v2"),
    "X_SQZ": ("short", "BOTH", "로직표 v2", "볼린저 수축 후 확대", "직전 10봉 안에 볼린저 폭이 하위 25%였고 이번 봉에서 폭이 커짐(같은 방향 봉)", 10, "엑셀 v2"),
    "X_NOTFAR": ("short", "BOTH", "로직표 v2", "EMA20 이격 4.5% 이내", "가격이 EMA20 위(아래)에 있되 4.5% 이내 (끝물 추격 방지)", 5, "엑셀 v2"),
    "M_HOT_RSI": ("short", "BOTH", "과열 소진", "과열 지표 반전 후보", "12봉 ±8%↑ 이동 + 거래량 3.5배 + RSI 78↑(22↓) — 꼬리 없이도 (예전 '단기 과열 고점' 조건 그대로)", 0, "기존(검증용)"),
    "M_PANIC": ("short", "BOTH", "과열 소진", "투매(급등) 후 소진", "직전 봉 12봉 ±8% + 거래량 3.5배, 이번 봉 거래량 45%↓ + 극점 방어", 0, "기존"),
    # 로직표 v2 (2026-12-15, 반등장 롱 포착) — 단기 봇 셋업 후보. 점수 배점은 0 (셋업으로만 씀)
    "M_TURN": ("short", "BOTH", "추세 전환", "하락 추세 이탈 & 정배열 초입", "직전 봉까지 EMA20≤EMA60(역추세)인데 이번 봉이 EMA20 위 + 직전 12봉 최고가 돌파 양봉 마감, RSI 70 미만 (하방은 반대)", 0, "신규"),
    "M_PB5": ("short", "BOTH", "추세 눌림", "눌림 뒤 재출발(5%)", "24시간 ±5%↑ 장에서 저가가 EMA20 근처(0.5% 안)까지 눌린 뒤 EMA20 위 + 직전 봉 고가 돌파 마감, RSI 40~65 (하방은 반대)", 0, "신규"),
    "M_SQZ2": ("short", "BOTH", "돌파", "수축 뒤 6시간 고점 돌파", "볼린저 폭이 직전 50봉 하위 25%로 수축 → 직전 36봉 최고가를 거래량 2.5배·윗꼬리가 몸통 절반 이하 양봉으로 돌파, RSI 70 미만 (하방은 반대)", 0, "신규"),
    "V_RSI30": ("short", "BOTH", "되돌림", "과매도 RSI 30 재돌파", "최근 5봉 안에 RSI 25 이하였다가 RSI가 30을 다시 넘고 직전 봉 고가 돌파 마감 (하방: 75↑ 뒤 70 아래 + 직전 봉 저가 이탈)", 0, "신규"),
    # 로직표 12-16 신규: ADX 추세 눌림목 (점수 배점 0, 셋업으로만)
    "M_ADXPB": ("short", "BOTH", "추세 눌림", "ADX 추세 눌림목", "10분봉 정배열(EMA20>EMA60)·ADX(14) 25↑ 추세에서 EMA20 근처(0.3% 안)까지 눌린 뒤 EMA20 위 + 직전 봉 고가 돌파 양봉 마감 (하방은 반대)", 0, "신규"),
}
NOT_TESTABLE = {"호가 불균형": "근접 호가 매수/매도 잔량 비율 (엑셀 7점) — 과거 호가 기록이 없어 검증 불가, 반영 보류"}


def _f(n):
    return [False] * n


def _true_within(flags, i, k):
    return any(flags[max(0, i - k + 1):i + 1])


def macd(c, f=12, s=26, g=9):
    ef, es = ind.ema(c, f), ind.ema(c, s)
    m = [None if a is None or b is None else a - b for a, b in zip(ef, es)]
    first = next((i for i, x in enumerate(m) if x is not None), None)
    sig = [None] * len(c)
    if first is not None:
        e = ind.ema([x for x in m[first:]], g)
        sig[first:] = e
    hist = [None if a is None or b is None else a - b for a, b in zip(m, sig)]
    return m, sig, hist


def bbands(c, n=20, k=2.0):
    mid = ind.sma(c, n)
    up, lo, w = [None] * len(c), [None] * len(c), [None] * len(c)
    for i in range(n - 1, len(c)):
        seg = c[i - n + 1:i + 1]
        m = mid[i]
        sd = (sum((x - m) ** 2 for x in seg) / n) ** 0.5
        up[i], lo[i] = m + k * sd, m - k * sd
        w[i] = (4 * sd / m) if m else 0
    return up, mid, lo, w


def obv(c, v):
    out = [0.0] * len(c)
    for i in range(1, len(c)):
        out[i] = out[i - 1] + (v[i] if c[i] > c[i - 1] else -v[i] if c[i] < c[i - 1] else 0)
    return out


def cmf(h, l, c, v, n=20):
    mfv = [((cc - ll) - (hh - cc)) / (hh - ll) * vv if hh > ll else 0.0 for hh, ll, cc, vv in zip(h, l, c, v)]
    out = [None] * len(c)
    for i in range(n - 1, len(c)):
        sv = sum(v[i - n + 1:i + 1])
        out[i] = sum(mfv[i - n + 1:i + 1]) / sv if sv else 0.0
    return out


def daily_flags(d, h4=None, btc=None):
    """d: 일봉 [{t,o,h,l,c,v}] 시간순. h4: 4시간봉 [{t(datetime/epoch), d(UTC 날짜), ...}] (각 봉에 일봉 날짜 d 키). btc: BTC 일봉 (같은 날짜 기준).
    돌려주는 값: {code: [bool]*len(d)} (장기 조건만)"""
    n = len(d)
    o = [x["o"] for x in d]
    h = [x["h"] for x in d]
    l = [x["l"] for x in d]
    c = [x["c"] for x in d]
    v = [x["v"] for x in d]
    F = {k: _f(n) for k, x in COND.items() if x[0] == "long"}
    r = ind.rsi(c)
    up, mid, lo, bw = bbands(c)
    e20, e60, e120, e50 = ind.ema(c, 20), ind.ema(c, 60), ind.ema(c, 120), ind.ema(c, 50)
    s20, s50, s100 = ind.sma(c, 20), ind.sma(c, 50), ind.sma(c, 100)
    va20 = ind.sma(v, 20)
    m, sg, hist = macd(c)
    ob = obv(c, v)
    cf = cmf(h, l, c, v)
    at = ind.atr(h, l, c)
    lows, _ = ind.pivots(d, 3)
    bdate = {x["t"]: x for x in (btc or [])}
    bc = [x["c"] for x in (btc or [])]
    be50 = ind.ema(bc, 50) if bc else []
    bidx = {x["t"]: j for j, x in enumerate(btc or [])}
    belowlo = [lo[i] is not None and c[i] < lo[i] for i in range(n)]
    for i in range(1, n):
        rng = (h[i] - l[i]) or 1e-12
        lw = (min(o[i], c[i]) - l[i]) / rng
        uw = (h[i] - max(o[i], c[i])) / rng
        if i >= 3 and r[i] is not None and r[i - 1] is not None:
            if min(x for x in r[i - 3:i + 1] if x is not None) <= 30 and r[i] > r[i - 1] and c[i] > o[i]:
                F["LB_RSI_TURN"][i] = True
        if lo[i] is not None and not belowlo[i] and _true_within(belowlo, i - 1, 3):
            F["LB_BB_BACK"][i] = True
        if i >= 30:
            lo30 = min(l[i - 30:i])
            if l[i] <= lo30 * 1.05 and max(v[i - 30:i - 4]) > 0 and sum(v[i - 2:i + 1]) / 3 <= 0.4 * max(v[i - 30:i - 4]):
                F["LB_VOL_DRY"][i] = True
            if l[i] <= lo30 * 1.03 and lw >= 0.5 and c[i] > lo30:
                F["LB_SUPPORT"][i] = True
        pl = [p for p in lows if p[0] <= i - 3]
        if len(pl) >= 2 and pl[-1][1] > pl[-2][1] and i - pl[-1][0] <= 10 and c[i] > pl[-1][1]:
            F["LB_HIGHER_LOW"][i] = True
        if i >= 120 and c[i] <= 0.6 * max(h[i - 120:i + 1]):
            F["LB_DEEP"][i] = True
        if i >= 25:
            for k in range(max(1, i - 5), i):
                ret = (c[k] / c[k - 1] - 1) * 100
                if ret <= -8 and va20[k - 1] and v[k] >= 3 * va20[k - 1] and v[i] <= 0.5 * v[k] and l[i] >= l[k] and (c[i] >= o[i] or lw >= 0.4):
                    F["LB_CAPIT"][i] = True
                    break
        if e120[i] is not None and e60[i] is not None and i >= 5 and e60[i - 5] is not None and e60[i] > e60[i - 5] and c[i] > e120[i]:
            if any(e120[k] is not None and c[k] <= e120[k] for k in range(i - 5, i)):
                F["LB_EMA60_120"][i] = True
        if i >= 20 and c[i] > max(h[i - 20:i]) and va20[i - 1] and v[i] >= 1.5 * va20[i - 1]:
            F["LB_BRK20"][i] = True
        if r[i] is not None and 50 <= r[i] <= 65 and any(r[k - 1] is not None and r[k] is not None and r[k - 1] < 50 <= r[k] for k in range(max(1, i - 2), i + 1)):
            F["LB_RSI50"][i] = True
        if ind.crossed_up(c, s50, i):
            F["LB_MA50"][i] = True
        if ind.crossed_up(s20, s100, i):
            F["LB_GOLDEN"][i] = True
        if i >= 20:
            box = max(h[i - 19:i + 1]) / (min(l[i - 19:i + 1]) or 1e-12) - 1
            if box <= 0.30 and ob[i] >= max(ob[i - 20:i]):
                F["LB_OBV"][i] = True
            if va20[i] and sum(v[i - 4:i + 1]) / 5 >= 1.5 * va20[i] and abs(c[i] / c[i - 20] - 1) <= 0.10:
                F["LB_VOL_BOX"][i] = True
        if cf[i] is not None and cf[i] > 0 and any(cf[k - 1] is not None and cf[k] is not None and cf[k - 1] <= 0 < cf[k] for k in range(max(1, i - 2), i + 1)):
            F["LB_CMF"][i] = True
        if i >= 130 and up[i] is not None and c[i] > up[i] and va20[i - 1] and v[i] >= 1.5 * va20[i - 1]:
            ws = [x for x in bw[i - 120:i] if x is not None]
            if ws:
                q20 = sorted(ws)[int(0.2 * (len(ws) - 1))]
                if min(bw[i - 10:i]) <= q20:
                    F["LB_SQZ_UP"][i] = True
        # ── 매도
        if ind.crossed_down(e20, e60, i) or (i >= 3 and None not in e60[i - 3:i + 1] and all(c[k] < e20[k] and c[k] < e60[k] for k in range(i - 2, i + 1))
                                               and not (c[i - 3] < e20[i - 3] and c[i - 3] < e60[i - 3])):
            F["LS_EMA20_60"][i] = True
        if i >= 20 and c[i] < min(l[i - 20:i]):
            F["LS_SUPPORT"][i] = True
            if at[i] is not None and i >= 64 and None not in at[i - 50:i]:
                if at[i] >= 1.5 * sum(at[i - 50:i]) / 50:
                    F["LS_ATR"][i] = True
        if i >= 12 and e120[i] is not None and e60[i - 5] is not None and e60[i] < e60[i - 5]:
            if e120[i - 3] is not None and all(c[k] < e120[k] for k in range(i - 2, i + 1)) and c[i - 3] >= e120[i - 3]:
                F["LS_EMA60_120"][i] = True
        if r[i] is not None and r[i] < 50 and i >= 6:
            ks = [k for k in range(i - 6, i - 2) if r[k - 1] is not None and r[k] is not None and r[k - 1] >= 50 > r[k]]
            if ks and all(r[j] is not None and r[j] < 50 for j in range(ks[-1], i + 1)):
                F["LS_RSI50"][i] = True
        if hist[i] is not None and hist[i - 1] is not None and hist[i] < hist[i - 1] < 0:
            if any(ind.crossed_down(m, sg, k) for k in range(max(1, i - 2), i + 1)):
                F["LS_MACD"][i] = True
        if i >= 20 and h[i] >= max(h[i - 20:i]) and ob[i] < max(ob[i - 20:i]) - 0.02 * abs(max(ob[i - 20:i]) or 1):
            F["LS_OBV_DIV"][i] = True
        if i >= 10 and cf[i - 2] is not None and all(cf[k] < 0 for k in range(i - 2, i + 1)) and cf[i - 3] is not None and cf[i - 3] >= 0:
            F["LS_CMF"][i] = True
        if i >= 10:
            dn = sum(v[k] for k in range(i - 9, i + 1) if c[k] < c[k - 1])
            upv = sum(v[k] for k in range(i - 9, i + 1) if c[k] > c[k - 1])
            if dn > 1.5 * upv and dn > 0:
                F["LS_DOWNVOL"][i] = True
        if btc and d[i]["t"] in bidx and i >= 20:
            j = bidx[d[i]["t"]]
            if j >= 55 and be50[j] is not None and be50[j - 5] is not None and bc[j] < be50[j] and be50[j] < be50[j - 5]:
                if (c[i] / c[i - 20] - 1) < (bc[j] / bc[j - 20] - 1):
                    F["LS_BTC"][i] = True
        if i >= 12:
            for k in range(max(1, i - 3), i):
                if c[k - 1] and c[k - 1] / c[max(0, k - 11)] - 1 >= 0.30 and va20[k - 1] and v[k - 1] >= 3 * va20[k - 1] and v[k] <= 0.5 * v[k - 1]:
                    if uw >= 0.4 or (h[k] - max(o[k], c[k])) / ((h[k] - l[k]) or 1e-12) >= 0.4:
                        F["LS_EXHAUST"][i] = True
                        break
        if i >= 30 and h[i] >= max(h[i - 30:i]) * 0.97 and uw >= 0.5:
            F["LS_RESIST"][i] = True
        if i >= 21 and at[i] is not None and c[i] < max(c[i - 20:i + 1]) - 3 * at[i] and not (c[i - 1] < max(c[i - 21:i]) - 3 * (at[i - 1] or 0)):
            F["LS_ATR_TRAIL"][i] = True
    # 4시간봉 조건 → 해당 일봉 날짜에 하나라도 맞으면 그 날 True
    if h4:
        c4 = [x["c"] for x in h4]
        r4 = ind.rsi(c4)
        a20, a60 = ind.ema(c4, 20), ind.ema(c4, 60)
        m4, s4, hi4 = macd(c4)
        didx = {x["t"]: i for i, x in enumerate(d)}
        for j in range(3, len(h4)):
            i = didx.get(h4[j]["d"])
            if i is None:
                continue
            if r4[j] is not None and r4[j - 1] is not None and 25 <= r4[j - 1] <= 35 and r4[j] > r4[j - 1] + 1:
                F["LB_RSI4H"][i] = True
            if ind.crossed_up(a20, a60, j):
                F["LB_EMA4H_X"][i] = True
            if ind.crossed_up(m4, s4, j) or (None not in hi4[j - 3:j + 1] and hi4[j] < 0 and hi4[j - 3] < hi4[j - 2] < hi4[j - 1] < hi4[j]):
                F["LB_MACD4H"][i] = True
    return F


# 로직표 12-16: '확인 진입' — 셋업이 켜진 봉 뒤 1~2봉이 그 봉 중간값((시가+종가)/2) 너머에서 버티고, 이번 봉이 같은 방향으로 마감하면 진입
CONF_BASE = ("M_SQZ2", "M_SQZ_BRK", "M_BRKVOL", "M_TURN", "M_HOT_RSI")
for _k in CONF_BASE:
    COND[_k + "_C"] = ("short", "BOTH", "확인 진입", COND[_k][3] + " (확인 진입)", COND[_k][4] + " → 다음 1~2봉이 그 봉 중간값 너머에서 버티고 같은 방향 마감", 0, "신규")


LOCK_RSI, LOCK_VOL, LOCK_LOOK = 65.0, 3.0, 3     # 숏 차단 필터 기준 (단기 셋업 v4)


def short_lock(b):
    """숏 차단 필터 (봉마다 True = 숏 진입 금지): 종가가 EMA20 위 / RSI(14) 65↑ / 직전 3봉 안에 거래량이 그 직전 20봉 평균의 3배↑.
    상승 힘이 살아 있는 코인에 역추세 숏이 들어가는 것을 막는다. research.py 검증과 paper.py 실매매가 같은 함수를 쓴다."""
    n = len(b)
    c = [x["c"] for x in b]
    v = [x["v"] for x in b]
    e20, r = ind.ema(c, 20), ind.rsi(c)
    spike = [False] * n
    for k in range(20, n):
        av = sum(v[k - 20:k]) / 20
        spike[k] = bool(av) and v[k] >= LOCK_VOL * av
    out = [False] * n
    for i in range(n):
        out[i] = bool((e20[i] is not None and c[i] > e20[i]) or (r[i] is not None and r[i] >= LOCK_RSI)
                      or any(spike[max(0, i - LOCK_LOOK + 1):i + 1]))
    return out


def m10_flags(b, day_bars=144, bar_min=10):
    """10분봉(또는 5분봉) [{t,o,h,l,c,v}] 시간순 → {code: {1: [bool], -1: [bool]}} (단기 조건, 상방=1 / 하방=-1).
    day_bars: 24시간에 해당하는 봉 수 (10분봉 144, 5분봉 288). 그 밖의 봉 개수(20·48·12)는 봉 단위 그대로."""
    n = len(b)
    o = [x["o"] for x in b]
    h = [x["h"] for x in b]
    l = [x["l"] for x in b]
    c = [x["c"] for x in b]
    v = [x["v"] for x in b]
    codes = [k for k, x in COND.items() if x[0] == "short"]
    F = {k: {1: _f(n), -1: _f(n)} for k in codes}
    e9, e21 = ind.ema(c, 9), ind.ema(c, 21)
    r = ind.rsi(c)
    m, sg, hist = macd(c)
    at = ind.atr(h, l, c)
    va20 = ind.sma(v, 20)
    ret = [0.0] + [(c[i] / c[i - 1] - 1) * 100 if c[i - 1] else 0.0 for i in range(1, n)]
    val = [x.get("val") or x["c"] * x["v"] for x in b]
    e20, e60 = ind.ema(c, 20), ind.ema(c, 60)
    bu, _bm, bl, bw20 = bbands(c, 20, 2.0)
    ax = ind.adx(h, l, c)
    val144 = [0.0] * n
    acc = 0.0
    for k in range(n):
        acc += val[k]
        if k >= day_bars:
            acc -= val[k - day_bars]
        val144[k] = acc
    minval = 3e7 * bar_min / 10
    bbw = [None] * n
    for k in range(47, n):
        seg = c[k - 47:k + 1]
        mu = sum(seg) / 48
        bbw[k] = 4 * (sum((x - mu) ** 2 for x in seg) / 48) ** 0.5 / mu if mu else 0
    for i in range(50, n):
        seg = ret[i - 48:i]
        mu = sum(seg) / 48
        sd = (sum((x - mu) ** 2 for x in seg) / 48) ** 0.5
        rng = (h[i] - l[i]) or 1e-12
        clv = (c[i] - l[i]) / rng
        body = abs(c[i] - o[i]) / rng
        hi20, lo20 = max(h[i - 20:i]), min(l[i - 20:i])
        av = va20[i - 1] or 1e-12
        vr = v[i] / av
        vr3 = sum(v[i - 2:i + 1]) / 3 / av
        for d in (1, -1):
            if d * ret[i] > 0 and abs(ret[i]) > 1.5 * sd and sd > 0:
                F["M_RET"][d][i] = True
            if e21[i] is not None and e21[i - 1] is not None and d * (e9[i] - e21[i]) > 0 and d * (e9[i] - e9[i - 1]) > 0 and d * (e21[i] - e21[i - 1]) > 0:
                F["M_EMA"][d][i] = True
            if d * (c[i] - o[i]) > 0 and (vr >= 1.5 or vr3 >= 1.5):
                F["M_RVOL"][d][i] = True
            brk = c[i] > hi20 if d > 0 else c[i] < lo20
            if brk:
                F["M_BRK"][d][i] = True
                if vr >= 2:
                    F["M_BRKVOL"][d][i] = True
                if at[i] and (c[i] - hi20 if d > 0 else lo20 - c[i]) >= 0.3 * at[i]:
                    F["M_ATRBRK"][d][i] = True
            if r[i] is not None and r[i - 1] is not None:
                if d > 0 and ((r[i - 1] < 50 <= r[i]) or (55 <= r[i] <= 75 and r[i] > r[i - 1])):
                    F["M_RSI"][d][i] = True
                if d < 0 and ((r[i - 1] > 50 >= r[i]) or (25 <= r[i] <= 45 and r[i] < r[i - 1])):
                    F["M_RSI"][d][i] = True
            if hist[i] is not None and hist[i - 1] is not None:
                if (d > 0 and ind.crossed_up(m, sg, i)) or (d < 0 and ind.crossed_down(m, sg, i)) or (d * hist[i] > 0 and abs(hist[i]) > abs(hist[i - 1])):
                    F["M_MACD"][d][i] = True
            if body >= 0.5 and ((d > 0 and clv >= 0.75 and c[i] > o[i]) or (d < 0 and clv <= 0.25 and c[i] < o[i])):
                F["M_FLOW"][d][i] = True
            if i >= day_bars and e21[i] is not None and e9[i] is not None:
                r24 = (c[i] / c[i - day_bars] - 1) * 100
                if d * r24 >= 8 and d * (c[i] - e9[i]) > 0 and d * (c[i] - o[i]) > 0:
                    if any(e21[k] is not None and ((d > 0 and l[k] <= e21[k]) or (d < 0 and h[k] >= e21[k])) for k in range(i - 3, i)):
                        F["M_PULLBACK"][d][i] = True
            # 변동성 되돌림·재시험
            if bl[i - 1] is not None and bl[i] is not None:
                if d > 0 and c[i - 1] < bl[i - 1] and c[i] > bl[i] and c[i] > o[i]:
                    F["V_BB_REVERT"][d][i] = True
                if d < 0 and c[i - 1] > bu[i - 1] and c[i] < bu[i] and c[i] < o[i]:
                    F["V_BB_REVERT"][d][i] = True
            if r[i] is not None and r[i - 1] is not None:
                if d > 0 and r[i - 1] <= 25 and r[i] > r[i - 1] and c[i] > o[i]:
                    F["V_RSI_EXT"][d][i] = True
                if d < 0 and r[i - 1] >= 75 and r[i] < r[i - 1] and c[i] < o[i]:
                    F["V_RSI_EXT"][d][i] = True
            if at[i - 1] and e20[i - 1] is not None and d * (c[i] - o[i]) > 0 and d * (e20[i - 1] - c[i - 1]) >= 2.5 * at[i - 1]:
                F["V_STRETCH"][d][i] = True
            if i >= 30 and at[i]:
                for k in range(i - 6, i):
                    lvl = max(h[k - 20:k]) if d > 0 else min(l[k - 20:k])
                    if (d > 0 and c[k] > lvl) or (d < 0 and c[k] < lvl):
                        touched = any((d > 0 and l[j] <= lvl + 0.5 * at[i]) or (d < 0 and h[j] >= lvl - 0.5 * at[i]) for j in range(k + 1, i + 1))
                        if touched and d * (c[i] - lvl) > 0 and d * (c[i] - o[i]) > 0:
                            F["V_RETEST"][d][i] = True
                        break
            # 로직표 v2 (엑셀)
            if d * (c[i] - o[i]) > 0 and v[i] >= 2.5 * av:
                F["X_VOLSPIKE"][d][i] = True
            if bu[i] is not None and i >= 12 and ((d > 0 and c[i] > max(h[i - 12:i]) and c[i] > bu[i]) or (d < 0 and c[i] < min(l[i - 12:i]) and c[i] < bl[i])):
                F["X_BOXBRK"][d][i] = True
            if d * (c[i] - o[i]) > 0 and ((h[i] - c[i]) / rng if d > 0 else (c[i] - l[i]) / rng) <= 0.35:
                F["X_WICK"][d][i] = True
            if e60[i] is not None and d * (e20[i] - e60[i]) > 0 and val144[i] >= 1e10:          # 24시간 거래대금 100억↑
                F["X_TREND"][d][i] = True
            if i >= 140 and bw20[i] is not None and bw20[i - 1] is not None and d * (c[i] - o[i]) > 0 and bw20[i] > bw20[i - 1]:
                ws_ = sorted(x for x in bw20[i - 130:i - 10] if x is not None)
                if ws_ and min(x for x in bw20[i - 10:i] if x is not None) <= ws_[int(0.25 * (len(ws_) - 1))]:
                    F["X_SQZ"][d][i] = True
            if e20[i] is not None and 0 < d * (c[i] / e20[i] - 1) * 100 <= 4.5:
                F["X_NOTFAR"][d][i] = True
            # 특이 코인 점수표 (80점↑)
            if i >= 50:
                z = (v[i] - sum(v[i - 48:i]) / 48) / ((sum((x - sum(v[i - 48:i]) / 48) ** 2 for x in v[i - 48:i]) / 48) ** 0.5 or 1e-12)
                a10, a5, ap = d * ret[i], d * ret[i] / 2, d * (ret[i] - ret[i - 1])
                pts = (25 if vr >= 5 else 20 if vr >= 3 else 10 if vr >= 2 else 0) + (15 if z >= 3 else 10 if z >= 2 else 5 if z >= 1.5 else 0) \
                    + (25 if a10 >= 2 else 20 if a10 >= 1.5 else 15 if a10 >= 1 else 5 if a10 >= 0.5 else 0) \
                    + (15 if a5 >= 0.75 else 10 if a5 >= 0.5 else 5 if a5 >= 0.25 else 0) + int(round(max(0.0, min(10.0, ap * 10)))) + (10 if val[i] >= minval else 0)
                if pts >= 80:
                    F["M_SCORE80"][d][i] = True
            # 특이 코인 '횡보 후 급등 돌파' / '거래량 동반 저점 붕괴'
            if i >= 62:
                hi48, lo48 = max(h[i - 48:i]), min(l[i - 48:i])
                v48r = v[i] / ((sum(v[i - 48:i]) / 48) or 1e-12)
                if d > 0 and c[i] > hi48 and v48r >= 3 and c[i] > o[i] and body >= 0.65 and (c[i] / c[i - 12] - 1) * 100 < 15:
                    if i - 1 - 143 - 47 >= 0 and bbw[i - 1] is not None:
                        ws = sorted(x for x in bbw[i - 144:i] if x is not None)
                        if ws and bbw[i - 1] <= ws[int(0.25 * (len(ws) - 1))]:
                            F["M_SQZ_BRK"][d][i] = True
                if d < 0 and c[i] < lo48 and v48r >= 3 and c[i] < o[i] and body >= 0.65:
                    F["M_SQZ_BRK"][d][i] = True
            # 로직표 12-16: ADX 추세 눌림목
            if i >= 61 and e60[i] is not None and ax[i] is not None and ax[i] >= 25:
                if d > 0 and e20[i] > e60[i] and min(l[i], l[i - 1]) <= e20[i] * 1.003 and c[i] > e20[i] and c[i] > h[i - 1] and c[i] > o[i]:
                    F["M_ADXPB"][d][i] = True
                if d < 0 and e20[i] < e60[i] and max(h[i], h[i - 1]) >= e20[i] * 0.997 and c[i] < e20[i] and c[i] < l[i - 1] and c[i] < o[i]:
                    F["M_ADXPB"][d][i] = True
            # 로직표 v2: 추세 전환 초입 · 5% 눌림 · 수축 돌파 · RSI 30 재돌파
            if i >= 61 and e60[i - 1] is not None and r[i] is not None:
                if d > 0 and e20[i - 1] <= e60[i - 1] and c[i] > e20[i] and c[i] > max(h[i - 12:i]) and r[i] < 70 and c[i] > o[i]:
                    F["M_TURN"][d][i] = True
                if d < 0 and e20[i - 1] >= e60[i - 1] and c[i] < e20[i] and c[i] < min(l[i - 12:i]) and r[i] > 30 and c[i] < o[i]:
                    F["M_TURN"][d][i] = True
            if i >= day_bars and e20[i] is not None and r[i] is not None:
                r24 = (c[i] / c[i - day_bars] - 1) * 100
                if d > 0 and r24 >= 5 and l[i] <= e20[i] * 1.005 and c[i] > e20[i] and c[i] > h[i - 1] and 40 <= r[i] <= 65:
                    F["M_PB5"][d][i] = True
                if d < 0 and r24 <= -5 and h[i] >= e20[i] * 0.995 and c[i] < e20[i] and c[i] < l[i - 1] and 35 <= r[i] <= 60:
                    F["M_PB5"][d][i] = True
            if i >= 70 and bw20[i - 1] is not None and r[i] is not None and d * (c[i] - o[i]) > 0 and v[i] >= 2.5 * av:
                ws = sorted(x for x in bw20[i - 50:i] if x is not None)
                bd = abs(c[i] - o[i])
                wick = (h[i] - c[i]) if d > 0 else (c[i] - l[i])
                if ws and bw20[i - 1] <= ws[int(0.25 * (len(ws) - 1))] and wick <= 0.5 * bd:
                    if (d > 0 and c[i] > max(h[i - 36:i]) and r[i] < 70) or (d < 0 and c[i] < min(l[i - 36:i]) and r[i] > 30):
                        F["M_SQZ2"][d][i] = True
            if i >= 20 and r[i] is not None and r[i - 1] is not None and all(x is not None for x in r[i - 5:i]):
                if d > 0 and min(r[i - 5:i]) <= 25 and r[i - 1] < 30 <= r[i] and c[i] > h[i - 1]:
                    F["V_RSI30"][d][i] = True
                if d < 0 and max(r[i - 5:i]) >= 75 and r[i - 1] > 70 >= r[i] and c[i] < l[i - 1]:
                    F["V_RSI30"][d][i] = True
            # 기존: 단기 과열 반전 (d 방향 = 반전 후 예상 방향). 상승 과열 → 하방(-1)
            if i >= 12:
                r12 = (c[i] / c[i - 12] - 1) * 100
                uw, lw = (h[i] - max(o[i], c[i])) / rng, (min(o[i], c[i]) - l[i]) / rng
                v48 = sum(v[i - 48:i]) / 48 or 1e-12
                if d < 0 and r12 >= 8 and v[i] / v48 >= 3.5 and uw >= 0.55:
                    F["M_EXHAUST"][d][i] = True
                if d > 0 and r12 <= -8 and v[i] / v48 >= 3.5 and lw >= 0.55:
                    F["M_EXHAUST"][d][i] = True
                if r[i] is not None and v[i] / v48 >= 3.5:
                    if d < 0 and r12 >= 8 and r[i] >= 78:
                        F["M_HOT_RSI"][d][i] = True
                    if d > 0 and r12 <= -8 and r[i] <= 22:
                        F["M_HOT_RSI"][d][i] = True
                p12 = (c[i - 1] / c[i - 13] - 1) * 100
                pv = v[i - 1] / ((sum(v[i - 49:i - 1]) / 48) or 1e-12)
                if pv >= 3.5 and v[i] <= 0.45 * v[i - 1]:
                    if d > 0 and p12 <= -8 and l[i] >= l[i - 1] and (c[i] >= o[i] or lw >= 0.45):
                        F["M_PANIC"][d][i] = True
                    if d < 0 and p12 >= 8 and h[i] <= h[i - 1] and (c[i] <= o[i] or uw >= 0.45):
                        F["M_PANIC"][d][i] = True
    for k in CONF_BASE:                                # 확인 진입 (가장 최근에 켜진 봉 기준)
        for d in (1, -1):
            for i in range(51, n):
                for j in (i - 1, i - 2):
                    if F[k][d][j]:
                        mid = (o[j] + c[j]) / 2
                        if all(d * (c[t] - mid) > 0 for t in range(j + 1, i + 1)) and d * (c[i] - o[i]) > 0:
                            F[k + "_C"][d][i] = True
                        break
    return F


def additive(flags_at, weights):
    """조건별 점수 합산 (방식 1). flags_at: {code: bool}, weights: {code: 점수} → 0~100"""
    return min(100.0, sum(weights.get(k, 0) for k, on in flags_at.items() if on))


def prob_or(flags_at, strength, groups):
    """현재 방식 (방식 2): 조건별 강도(0~100)를 그룹 안에서는 최댓값+나머지 25%, 그룹끼리는 1−Π(1−p) 로 결합."""
    by = {}
    for k, on in flags_at.items():
        if on and strength.get(k, 0) > 0:
            by.setdefault(groups[k], []).append(strength[k])
    q = 1.0
    for g, ss in by.items():
        ss = sorted(ss, reverse=True)
        p = min(99.0, ss[0] + 0.25 * sum(ss[1:])) / 100
        q *= (1 - p)
    return round((1 - q) * 100, 1)
