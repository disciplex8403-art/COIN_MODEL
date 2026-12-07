"""매수·매도 신호표 — 12개 전략 규칙 + 10분봉 특이 코인 조건을 중복 없이 하나로 정리.

각 신호는 매수 또는 매도 중 하나로만 분류된다. 비슷한 신호는 같은 그룹으로 묶여 점수를 두 번 세지 않는다.

기본 점수(0~100) = 근거 점수(논문·자료) + 중요도 보정, 실측 적중률이 있으면 표본 수만큼 섞는다.
  근거 점수 = 20 + 12 × 근거 등급(1~5)                       → 1등급 32점 … 5등급 80점
  중요도 보정 = 4 × (중요도 − 3)                              → ±8점
  실측 점수 = 50 + 2.5 × 초과 적중률                             → 초과 +10%p = 75점, −10%p = 25점
    초과 적중률 = 7일 적중률 − 기준선 (매수: 아무 날 상승 비율, 매도: 아무 날 하락 비율)
  섞는 비중 w = n / (n + 30), 최대 80% (근거 점수를 최소 20%는 남김)
코인 점수(매수점수·매도점수)는 coin_score() 참고.
"""
from __future__ import annotations
import math

# code: (방향, 이름, 그룹, 기간, 근거 등급, 중요도, 쉬운 설명, 근거 메모)
#   기간: "1d" 일봉 / "10m" 10분봉 / "pos" 내 매수가 기준
#   유형: trend(추세 추종) / counter(역추세) — 추세 국면 가중치에 쓴다
SIGNALS = {
    # ---------------- 매수 ----------------
    "B_BREAKOUT": ("BUY", "거래량 동반 고점 돌파", "돌파", "1d", 5, 5, "trend",
                   "20일 최고가를 평소 거래량의 1.5배 이상으로 뚫고 마감", "고점 돌파(TRB)는 비트코인에서 가장 일관되게 유효한 규칙"),
    "B_SQUEEZE": ("BUY", "횡보 후 급등 돌파 (10분)", "돌파", "10m", 3, 3, "trend",
                  "조용하던 코인이 48봉 최고가를 장대양봉·거래량 3배로 돌파", "고빈도 돌파 규칙 근거 있음, 단 단기라 잡음 큼"),
    "B_SURGE": ("BUY", "단기 급등 가속 (10분)", "단기 급등", "10m", 2, 2, "trend",
                "10분봉 급등·급락 점수표 80점↑ (상승 쪽)", "단기 거래량 급증 뒤에는 되돌림도 잦음"),
    "B_SUPPORT": ("BUY", "지지선 반등 (아랫꼬리)", "지지 반등", "1d", 2, 3, "counter",
                  "주봉·월봉 저점이나 30일 박스 하단에서 아랫꼬리를 남기고 지지선 위 마감", "캔들 꼬리 단독의 예측력은 약함"),
    "B_CAPITULATION": ("BUY", "투매 후 매도세 소진", "투매 소진", "1d", 3, 4, "counter",
                       "하락 중 거래량 폭발(또는 대량 청산) 뒤 거래량이 크게 줄고 아랫꼬리", "거래량을 동반한 단기 반전 근거 있음"),
    "B_CAPITULATION_10M": ("BUY", "투매 후 매도세 소진 (10분)", "투매 소진", "10m", 3, 2, "counter",
                           "12봉 −8% 하락 뒤 거래량 폭발 봉 다음 봉에서 거래량 45% 이하로 급감, 저점 방어", "위와 같은 원리의 단기판"),
    "B_OVERSOLD_EXIT": ("BUY", "과매도 탈출 (RSI 30 회복)", "과매도", "1d", 2, 2, "counter",
                        "RSI가 30 아래에 있다가 다시 30 위로 올라옴", "RSI 과매수·과매도 규칙은 대규모 검증에서 우위가 없었음"),
    "B_OVERSOLD": ("BUY", "과매도 진입 (RSI 30 하회)", "과매도", "1d", 1, 1, "counter",
                   "RSI가 30 아래로 내려감 (미보유일 때만, 관찰용)", "하락장에서는 '떨어지는 칼날'이 되기 쉬움"),
    "B_MA50_UP": ("BUY", "50일선 회복", "추세 전환↑", "1d", 4, 3, "trend",
                  "종가가 50일 이동평균 위로 올라감", "이동평균 규칙은 암호화폐에서 예측력 확인, 매수 신호가 더 유효"),
    "B_EMA150_UP": ("BUY", "장기 추세선(150일) 회복", "추세 전환↑", "1d", 4, 4, "trend",
                    "종가가 150일 지수이동평균 위로 올라감", "단, 장기선 상향 돌파의 상당수는 한 달 안에 되돌아감"),
    "B_GOLDEN": ("BUY", "골든크로스 (20일>100일)", "추세 전환↑", "1d", 4, 4, "trend",
                 "20일선이 100일선을 위로 교차", "이동평균 교차 규칙 근거 있음"),
    "B_ATR_UP": ("BUY", "추세 재진입 (ATR)", "추세 전환↑", "1d", 4, 3, "trend",
                 "저점 대비 ATR 3배 이상 반등해 추적선 위로 마감", "시계열 모멘텀(추세 추종) 근거 강함"),
    "B_SHORT_CROWD": ("BUY", "숏 과밀 역발상", "파생 쏠림", "1d", 2, 2, "counter",
                      "펀딩비가 며칠 연속 음수(숏 쏠림) + 아랫꼬리 또는 미결제약정 증가", "숏 쏠림 뒤 반등 사례는 많지만 단기 검증은 일관되지 않음"),
    # ---------------- 매도 ----------------
    "S_BREAKDOWN": ("SELL", "지지선·직전 저점 이탈", "하락 이탈", "1d", 4, 5, "trend",
                    "주봉·월봉 저점, 박스 하단, 직전 저점 아래로 종가 마감", "돌파 규칙의 반대 방향, 손실 제한 효과"),
    "S_FAILED_BREAKOUT": ("SELL", "돌파 실패 (돌파선 재이탈)", "하락 이탈", "1d", 3, 4, "trend",
                          "최근 거래량 동반 돌파 뒤 다시 돌파선 아래로 마감", "가짜 돌파는 빠른 되돌림으로 이어지는 경우가 많음"),
    "S_CRASH": ("SELL", "거래량 동반 저점 붕괴 (10분)", "단기 급락", "10m", 3, 3, "trend",
                "48봉 최저가를 장대음봉·거래량 3배로 이탈", "단기 하락 돌파"),
    "S_PLUNGE": ("SELL", "단기 급락 가속 (10분)", "단기 급락", "10m", 2, 2, "trend",
                 "10분봉 급등·급락 점수표 80점↑ (하락 쪽)", "단기 급락 뒤 되돌림도 잦음"),
    "S_RESIST": ("SELL", "저항선 돌파 실패 (윗꼬리)", "저항 실패", "1d", 2, 3, "counter",
                 "위쪽 저항(주봉·월봉 고점, 박스 상단)에 닿았다가 못 넘고 마감", "캔들 꼬리 단독 근거 약함"),
    "S_EXHAUST": ("SELL", "급등 후 매수세 소진", "과열 소진", "1d", 3, 4, "counter",
                  "상승 중 거래량 폭발 뒤 거래량이 크게 줄고 윗꼬리", "비정상적 거래량 급증 뒤 수익률이 낮아지는 경향(암호화폐)"),
    "S_EXHAUST_10M": ("SELL", "단기 과열 고점 (10분)", "과열 소진", "10m", 3, 3, "counter",
                      "12봉 +8% 상승 뒤 거래량 3.5배 + 긴 윗꼬리 또는 RSI 78↑", "위와 같은 원리의 단기판"),
    "S_MA20_DN": ("SELL", "20일선 이탈", "추세 이탈↓", "1d", 3, 2, "trend",
                  "보유 중 종가가 20일선 아래로 내려감", "단기 추세 이탈"),
    "S_MA50_DN": ("SELL", "50일선 이탈", "추세 이탈↓", "1d", 4, 3, "trend",
                  "종가가 50일 이동평균 아래로 내려감", "이동평균 규칙 근거"),
    "S_EMA150_DN": ("SELL", "장기 추세선(150일) 이탈", "추세 이탈↓", "1d", 4, 4, "trend",
                    "종가가 150일 지수이동평균 아래로 내려감", "장기 추세 이탈은 큰 하락 구간을 피하는 데 유효"),
    "S_DEAD": ("SELL", "데드크로스 (20일<100일)", "추세 이탈↓", "1d", 4, 4, "trend",
               "20일선이 100일선을 아래로 교차", "이동평균 교차 규칙 근거"),
    "S_ATR_DN": ("SELL", "추적 손절선 이탈 (ATR)", "추세 이탈↓", "1d", 4, 4, "trend",
                 "최고점 대비 ATR 3배 넘게 밀려 마감", "추세 추종의 기본 청산 규칙"),
    "S_LONG_CROWD": ("SELL", "롱 과열 (펀딩비)", "파생 쏠림", "1d", 3, 3, "counter",
                     "펀딩비가 과열 기준 이상이거나 며칠 연속 양수 + 미결제약정 증가", "롱 쏠림·레버리지 과열 뒤 되돌림 사례 다수"),
    "S_TARGET": ("SELL", "반등 목표 도달 (RSI 50)", "목표 도달", "1d", 2, 2, "counter",
                 "과매도 반등으로 산 뒤 RSI가 50에 도달 (보유 중일 때만)", "평균회귀 익절"),
    "P_STOP": ("SELL", "내 손절선 도달", "내 포지션", "pos", 5, 5, "trend",
               "입력한 매수가 대비 손절 기준(기본 −5%) 도달", "손실 제한 원칙"),
    "P_TP": ("SELL", "내 목표 수익 도달", "내 포지션", "pos", 4, 3, "counter",
             "입력한 매수가 대비 익절 기준 도달", "수익 실현 원칙"),
}

# 기존 규칙(규칙번호, 세부)과 10분봉 조건 → 신호 코드
RULE_MAP = {
    (1, "stop"): "P_STOP", (1, "tp"): "P_TP",
    (2, "buy"): "B_OVERSOLD_EXIT", (2, "sell50"): "S_TARGET", (2, "sell20"): "S_MA20_DN", (2, "sellpl"): "S_BREAKDOWN",
    (3, "buy"): "B_SUPPORT", (3, "stop"): "S_BREAKDOWN", (3, "tp"): "S_RESIST",
    (4, "buy"): "B_BREAKOUT", (4, "sell"): "S_FAILED_BREAKOUT",
    (5, "buy"): "B_CAPITULATION", (5, "sell"): "S_EXHAUST",
    (6, "short"): "B_SHORT_CROWD", (6, "liq"): "B_CAPITULATION", (6, "sellpl"): "S_BREAKDOWN", (6, "hot"): "S_LONG_CROWD",
    (7, "buy"): "B_ATR_UP", (7, "sell"): "S_ATR_DN",
    (8, "buy"): "B_MA50_UP", (8, "sell"): "S_MA50_DN",
    (9, "buy"): "B_EMA150_UP", (9, "sell"): "S_EMA150_DN",
    (10, "buy"): "B_GOLDEN", (10, "sell"): "S_DEAD",
    (11, "buy"): "B_OVERSOLD",
    (12, "buy"): "B_SHORT_CROWD", (12, "sell"): "S_LONG_CROWD",
}
PATTERN_MAP = {"SURGE_START": "B_SQUEEZE", "PANIC_BOTTOM": "B_CAPITULATION_10M", "SHORT_TOP": "S_EXHAUST_10M", "CRASH_START": "S_CRASH"}

# 실측 7일 적중률 — 2023-12-07~2026-12-06 일봉, BTC·ETH·XRP·SOL·DOGE·ADA·LINK·AVAX 8개 코인 규칙 검증 합산
# code: (적중률 %, 표본 수).  적중 = 신호 7일 뒤 신호 방향으로 움직임
EMPIRICAL = {
    "S_RESIST": (56.8, 2461),
    "B_SUPPORT": (41.9, 1420),
    "S_BREAKDOWN": (57.5, 1213),
    "B_BREAKOUT": (54.2, 323),
    "S_MA50_DN": (56.0, 257),
    "B_MA50_UP": (47.2, 250),
    "S_EXHAUST": (52.5, 242),
    "B_CAPITULATION": (39.1, 233),
    "S_FAILED_BREAKOUT": (45.5, 165),
    "B_OVERSOLD": (43.7, 158),
    "B_OVERSOLD_EXIT": (39.0, 154),
    "S_ATR_DN": (56.6, 152),
    "B_ATR_UP": (52.8, 144),
    "S_EMA150_DN": (64.7, 139),
    "B_EMA150_UP": (40.5, 131),
    "S_DEAD": (61.8, 55),
    "B_GOLDEN": (42.6, 47),
    "B_SHORT_CROWD": (0.0, 15),
}
# 같은 기간 '아무 날이나' 7일 뒤 오른 비율. 매도 신호는 이 기간에 우연히 맞을 확률이 높으므로 기준선 대비 초과분으로 평가한다
BASE_UP = 44.2
EMPIRICAL_NOTE = "2023-12~2026-12 · 주요 8개 코인 · 일봉 · 7일 뒤 기준 (같은 기간 아무 날 상승 확률 44.2%)"


def code_of_signal(rule_id, key):
    tag = (key or "").split("|")[1] if "|" in (key or "") else ""
    return RULE_MAP.get((rule_id, tag))


def code_of_hit(h):
    if h.get("kind") == "pattern":
        return PATTERN_MAP.get(h.get("label"))
    return "B_SURGE" if h.get("dir", 0) > 0 else "S_PLUNGE"


def info(code):
    side, name, group, tf, ev, imp, typ, cond, why = SIGNALS[code]
    return dict(code=code, side=side, name=name, group=group, tf=tf, evidence=ev, importance=imp, type=typ, cond=cond, why=why)


def excess(code, hit):
    """기준선 대비 초과 적중률(%p)."""
    base = BASE_UP if SIGNALS[code][0] == "BUY" else 100 - BASE_UP
    return hit - base


def base_score(code, empirical=None):
    """(기본 점수, 계산 내역)."""
    side, name, group, tf, ev, imp, *_ = SIGNALS[code]
    prior = 20 + 12 * ev
    emp = (empirical if empirical is not None else EMPIRICAL).get(code)
    if emp and emp[1] > 0:
        hit, n = emp
        lift = excess(code, hit)
        e_score = max(0.0, min(100.0, 50 + 2.5 * lift))
        w = min(0.8, n / (n + 30))
        s = (1 - w) * prior + w * e_score
        how = f"근거 {ev}등급 {prior}점 × {1 - w:.0%} + 실측(적중 {hit:.0f}%, 기준선 대비 {lift:+.1f}%p, {n}건) {e_score:.0f}점 × {w:.0%}"
    else:
        s = prior
        how = f"근거 {ev}등급 {prior}점 (실측 없음)"
    s += 4 * (imp - 3)
    how += f" {'+' if imp >= 3 else '−'} 중요도 {abs(4 * (imp - 3))}점"
    return round(max(10.0, min(95.0, s))), how


# ---------------- 코인 점수: 매수점수·매도점수 ----------------
TF_W = {("1d", "close"): 1.0, ("1d", "live"): 0.7, ("10m", "close"): 0.6, ("10m", "live"): 0.45, ("pos", "price"): 1.0, ("pos", "live"): 1.0,
        ("pos", "close"): 1.0, ("1d", "price"): 0.7}
DAY_DECAY = {0: 1.0, 1: 0.75, 2: 0.5}         # 일봉 신호: 오늘 / 1일 전 / 2일 전
TENMIN_HALF = 90                               # 10분봉 신호: 90분마다 영향 절반
REGIME_W = {   # (국면, 방향, 유형) → 배율.  추세 국면에 맞는 신호는 키우고 거스르는 신호는 줄인다
    ("up", "BUY", "trend"): 1.15, ("up", "BUY", "counter"): 1.05, ("up", "SELL", "trend"): 0.9, ("up", "SELL", "counter"): 0.8,
    ("down", "BUY", "trend"): 0.9, ("down", "BUY", "counter"): 0.75, ("down", "SELL", "trend"): 1.15, ("down", "SELL", "counter"): 1.05,
}
GAP = 20          # 매수·매도 점수 차이가 이 이상이어야 '우위'
WEAK = 30         # 둘 다 이 미만이면 '신호 약함'


def regime(status):
    """상승: 종가 > 150일 EMA 그리고 20일선 > 100일선 / 하락: 둘 다 반대 / 그 외 횡보."""
    if not status:
        return "flat"
    a = status.get("vs_ema150")
    b = status.get("cross_20_100") or ""
    up = (a == "위") + ("20일선>100일선" in b)
    dn = (a == "아래") + ("20일선<100일선" in b)
    return "up" if up == 2 else "down" if dn == 2 else "flat"


def effective(code, stage, age_days=0.0, age_min=None, reg="flat"):
    """신호 하나의 실제 반영 점수와 이유."""
    i = info(code)
    b, _ = base_score(code)
    tw = TF_W.get((i["tf"], stage), 0.7)
    if i["tf"] == "10m":
        dec = 0.5 ** ((age_min or 0) / TENMIN_HALF)
    elif i["tf"] == "pos":
        dec = 1.0
    else:
        dec = DAY_DECAY.get(int(age_days), 0.0)
    rw = 1.0 if i["tf"] == "pos" else REGIME_W.get((reg, i["side"], i["type"]), 1.0)   # 내 손절·익절은 국면과 무관
    return min(100.0, b * tw * dec * rw), dict(base=b, tfw=tw, decay=round(dec, 2), regime_w=rw)


def coin_score(items, reg="flat"):
    """items: [dict(code, stage, age_days, age_min)].
    같은 그룹 안: 가장 큰 점수 + 나머지의 25% (겹치는 신호 중복 계산 방지)
    그룹끼리: 100 × (1 − Π(1 − 그룹점수/100))  — 여러 근거가 겹칠수록 높아지되 100을 넘지 않음."""
    groups = {"BUY": {}, "SELL": {}}
    detail = []
    for it in items:
        code = it["code"]
        if code not in SIGNALS:
            continue
        e, parts = effective(code, it.get("stage", "close"), it.get("age_days", 0), it.get("age_min"), reg)
        if e <= 0:
            continue
        inf = info(code)
        groups[inf["side"]].setdefault(inf["group"], []).append(e)
        detail.append(dict(code=code, name=inf["name"], side=inf["side"], group=inf["group"], tf=inf["tf"], score=round(e), **parts))
    out = {}
    for side, gs in groups.items():
        prod = 1.0
        for vals in gs.values():
            vals = sorted(vals, reverse=True)
            g = min(95.0, vals[0] + 0.25 * sum(vals[1:]))
            prod *= 1 - g / 100
        out[side] = round(100 * (1 - prod))
    b, s = out["BUY"], out["SELL"]
    if max(b, s) < WEAK:
        verdict = "신호 약함"
    elif b - s >= GAP:
        verdict = "매수 우위"
    elif s - b >= GAP:
        verdict = "매도 우위"
    else:
        verdict = "혼조 (관망)"
    # 기간 충돌: 10분봉과 일봉이 서로 반대 방향이면 알려 준다
    tf_side = {}
    for d in detail:
        k = "단기(10분)" if d["tf"] == "10m" else "일봉"
        tf_side.setdefault(k, {"BUY": 0, "SELL": 0})[d["side"]] += d["score"]
    lean = {k: ("BUY" if v["BUY"] > v["SELL"] else "SELL") for k, v in tf_side.items() if v["BUY"] != v["SELL"]}
    conflict = len(set(lean.values())) > 1
    detail.sort(key=lambda d: -d["score"])
    return dict(buy=b, sell=s, verdict=verdict, regime=reg, conflict=conflict, lean=lean, signals=detail)


def table():
    """설명 페이지·앱용 신호표."""
    rows = []
    for code in SIGNALS:
        i = info(code)
        b, how = base_score(code)
        emp = EMPIRICAL.get(code)
        rows.append(dict(i, base=b, how=how, hit=emp[0] if emp else None, n=emp[1] if emp else 0,
                         lift=round(excess(code, emp[0]), 1) if emp else None))
    return rows


def _check():
    assert all(c in SIGNALS for c in RULE_MAP.values()) and all(c in SIGNALS for c in PATTERN_MAP.values())
    assert not math.isnan(sum(base_score(c)[0] for c in SIGNALS))


_check()
