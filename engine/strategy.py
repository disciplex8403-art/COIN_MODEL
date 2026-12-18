"""전략표 (조건별 배점·판정) 만들기 + 실시간 점수 계산.

  python -m engine.strategy --research research/result.json --out docs/data/strategy.json
연구 결과(research.py)로 조건별 배점을 정한다. 배점 = 학습 기간 '기준 대비 적중률 차이 + 평균 초과수익' 을 0~20점으로 환산
(표본이 적으면 깎음). 0점이면 '제외'. 점수 = 켜진 조건 배점의 합 (방식 1, 합산).
엔진·모의투자 봇·앱이 docs/data/strategy.json 을 읽는다.
"""
from __future__ import annotations
import argparse
import json
import os
from datetime import datetime, timedelta, timezone

from . import features as FT

KST = timezone(timedelta(hours=9))
PATH = os.path.join("docs", "data", "strategy.json")
W_LONG = 3
PULLBACK_W = 55       # 단기 상방: '큰 장 눌림목 재출발'은 혼자서도 진입 기준(55점)을 넘게
DEFAULT = dict(long=dict(buy_th=47, sell_th=23, short_daily_min=24), short=dict(up_th=55, down_th=20), weights={})


# 쉬운 이름 · 한 줄 설명 (앱·엑셀 표시용). 단기는 상방(UP)/하방(DOWN) 설명을 따로.
PLAIN = {
    "LB_RSI_TURN": ("많이 빠진 뒤 반등 시작", "과하게 떨어졌던 코인이 양봉으로 돌아섬"),
    "LB_BB_BACK": ("평소 범위 아래로 빠졌다 복귀", "급락으로 가격 범위 밖에 있다가 다시 안으로 들어옴"),
    "LB_EMA60_120": ("장기 평균선 회복", "석 달 평균선이 오르기 시작하고, 가격이 넉 달 평균선 위로 올라섬"),
    "LB_BRK20": ("거래량 실린 20일 신고가", "평소의 1.5배 넘는 거래량으로 최근 20일 최고가를 넘김"),
    "LB_GOLDEN": ("골든크로스", "20일 평균선이 100일 평균선을 위로 뚫음"),
    "LB_OBV": ("조용히 사 모으는 흔적", "가격은 박스권인데 매수 쪽 누적 거래량이 최고치"),
    "LB_CMF": ("돈이 들어오기 시작", "20일 자금 흐름 지표가 마이너스에서 플러스로 바뀜"),
    "LB_SQZ_UP": ("잠잠하다 위로 터짐", "가격 폭이 좁게 눌려 있다가 거래량 실린 상승"),
    "LB_RSI4H": ("4시간봉 바닥에서 반등", ""), "LB_VOL_DRY": ("저점 다시 와도 매도 약함", ""), "LB_HIGHER_LOW": ("저점이 높아짐", ""),
    "LB_DEEP": ("고점 대비 40%↓ 구간", ""), "LB_CAPIT": ("투매 뒤 매도 소진", ""), "LB_SUPPORT": ("지지선 아랫꼬리 반등", ""),
    "LB_EMA4H_X": ("4시간봉 골든크로스", ""), "LB_MACD4H": ("4시간봉 MACD 전환", ""), "LB_RSI50": ("일봉 RSI 50 돌파", ""),
    "LB_MA50": ("50일선 회복", ""), "LB_VOL_BOX": ("박스권에서 거래량 증가", ""),
    "LS_EMA20_60": ("단기 평균선이 꺾임", "20일 평균선이 60일 평균선 아래로 내려감"),
    "LS_SUPPORT": ("20일 신저가", "최근 20일 최저가 아래로 마감"),
    "LS_EMA60_120": ("장기 평균선 아래로 안착", "석 달 평균선이 내려가고 가격이 넉 달 평균선 아래 3일째"),
    "LS_RSI50": ("힘이 꺾인 뒤 회복 못 함", "상승 힘(RSI)이 중간선 50 아래로 내려가 며칠째"),
    "LS_MACD": ("하락 전환 신호", "MACD가 아래로 꺾이고 하락 폭이 커짐"),
    "LS_OBV_DIV": ("가격만 오르고 매수세는 약함", "신고가인데 매수 쪽 누적 거래량은 못 따라옴"),
    "LS_CMF": ("돈이 빠져나감", "20일 자금 흐름 지표가 3일 연속 마이너스"),
    "LS_DOWNVOL": ("내리는 날 거래가 더 많음", "최근 10일 하락일 거래량이 상승일의 1.5배 이상"),
    "LS_ATR": ("요동치며 신저가", "변동폭이 평소 1.5배로 커지면서 20일 최저가 이탈"),
    "LS_BTC": ("비트코인 약세 + 더 약함", "비트코인이 50일 평균선 아래로 꺾였고 이 코인은 비트코인보다 더 약함"),
    "LS_ATR_TRAIL": ("고점에서 크게 밀림", "20일 최고 종가에서 평소 변동폭의 3배 넘게 떨어짐"),
    "LS_EXHAUST": ("급등 뒤 매수세 소진", ""), "LS_RESIST": ("저항선 윗꼬리", ""),
    "M_PULLBACK": ("큰 장 눌림 뒤 재출발", "하루 새 8%↑(↓) 움직인 코인이 잠깐 되돌렸다가 다시 같은 방향으로 출발"),
    "M_RET": ("10분 만에 크게 움직임", "이번 10분 변동이 평소 변동의 1.5배 이상"),
    "M_EMA": ("짧은 평균선 정렬", "9봉 평균선이 21봉 평균선 위(아래)이고 둘 다 같은 방향"),
    "M_RVOL": ("거래량 1.5배", "같은 방향 봉의 거래량이 평소 1.5배 이상"),
    "M_BRKVOL": ("거래량 2배 돌파", "최근 20봉 최고가(최저가)를 거래량 2배로 넘김"),
    "M_RSI": ("힘이 같은 쪽으로", "RSI가 50을 넘어서(밑돌아) 같은 방향으로 움직임"),
    "M_MACD": ("추세 힘 커짐", "MACD 막대가 같은 방향으로 커짐"),
    "M_BRK": ("20봉 신고가(신저가)", "최근 20개 10분봉 최고가(최저가)를 종가로 넘김"),
    "M_ATRBRK": ("크게 뚫음", "돌파한 폭이 평소 변동폭의 0.3배 이상"),
    "M_FLOW": ("사는(파는) 쪽이 셈", "10분봉이 고가(저가) 근처에서 마감한 큰 몸통 봉"),
    "M_EXHAUST": ("급등(급락) 뒤 꺾임", "2시간 ±8% 움직인 뒤 거래량 3.5배 + 반대쪽 긴 꼬리"),
    "M_SCORE80": ("급등락 점수 80점", "예전 특이 코인 점수표(거래량·변동률·가속) 80점 이상"),
    "M_SQZ_BRK": ("잠잠하다 터진 돌파(이탈)", "좁게 눌려 있다가 8시간 최고가(최저가)를 거래량 3배 장대봉으로 뚫음"),
    "M_ADXPB": ("ADX 추세 눌림목", "ADX 25↑ 추세가 강한 코인이 EMA20까지 눌렸다가 추세 방향으로 다시 출발"),
    "M_TURN": ("추세 전환 초입", "평균선이 아래(위)였던 코인이 EMA20 위(아래)로 올라서며 2시간 최고가(최저가)를 뚫음"),
    "M_PB5": ("눌림 뒤 재출발(5%)", "하루 새 5%↑(↓) 움직인 코인이 EMA20까지 눌렸다가 다시 같은 방향으로 출발"),
    "M_SQZ2": ("수축 뒤 6시간 고점 돌파", "볼린저 폭이 좁아진 뒤 6시간 최고가(최저가)를 거래량 2.5배 꼬리 짧은 봉으로 뚫음"),
    "V_RSI30": ("과매도 RSI 30 재돌파", "RSI 25 아래까지 빠졌다가 30을 다시 넘으며 직전 봉 고가 돌파"),
    "V_BB_REVERT": ("밴드 밖으로 튀었다 복귀", "볼린저밴드 밖으로 과하게 빠졌다(올랐다)가 다시 안으로 들어오는 봉"),
    "V_RSI_EXT": ("과매도(과매수) 뒤 반전", "RSI 25 이하(75 이상)에서 돌아서는 봉"),
    "V_STRETCH": ("평균선에서 너무 벌어진 뒤 반등", "20봉 평균선에서 평소 변동폭 2.5배 넘게 벌어졌다가 되돌아오는 봉"),
    "V_RETEST": ("돌파 뒤 눌림 지지", "최근 1시간 안에 신고가(신저가) 돌파 → 돌파선까지 되밀렸다가 다시 출발"),
    "X_VOLSPIKE": ("거래량 폭발 2.5배", "같은 방향 10분봉 거래량이 직전 20봉 평균의 2.5배 이상"),
    "X_BOXBRK": ("박스권·밴드 동시 돌파", "최근 2시간 최고가(최저가)와 볼린저밴드 끝을 함께 뚫음"),
    "X_WICK": ("꼬리 짧은 장대봉", "반대쪽 꼬리가 35% 이하 — 매도(매수) 물량에 밀리지 않음"),
    "X_TREND": ("10분봉 정배열 + 거래 충분", "20봉 평균선이 60봉 평균선 위(아래), 24시간 거래대금 100억↑"),
    "X_SQZ": ("눌려 있다가 폭이 벌어짐", "볼린저 폭이 좁아졌다가 이번 봉에서 넓어지기 시작"),
    "X_NOTFAR": ("평균선에서 너무 멀지 않음", "20봉 평균선과 4.5% 이내 — 끝물 추격 방지"),
    "M_HOT_RSI": ("단숨에 과열", "2시간 ±8% 움직이며 거래량 3.5배, 과열 지표(RSI) 78 이상(22 이하)"),
    "M_PANIC": ("몰아친 뒤 힘 빠짐", "2시간 ±8% 몰아친 다음 봉에서 거래량이 반 이하로 줄고 더 못 감"),
}


# 예전 신호표(catalog.py, 12개 전략 + 10분봉 조건) → 새 전략표에서 어떻게 됐는지
OLD_MAP = [
    ("거래량 동반 고점 돌파", "→ 20일 고점 돌파 (거래량 동반)"), ("횡보 후 급등 돌파 (10분)", "→ 돌파 거래량 (10분, 상방)"),
    ("단기 급등 가속 (10분)", "→ 10분 변동률·상대 거래량 (10분, 상방)"), ("지지선 반등 (아랫꼬리)", "그대로 (검증 결과 제외)"),
    ("투매 후 매도세 소진", "그대로 (표본 적어 제외, 참고만)"), ("투매 후 매도세 소진 (10분)", "→ 투매(급등) 후 소진 (10분)"),
    ("과매도 탈출·진입 (RSI 30)", "→ 일봉 과매도 후 반전 (둘을 하나로)"), ("50일선 회복", "그대로 (검증 결과 제외)"),
    ("장기 추세선(150일) 회복", "→ EMA60 상승 + EMA120 회복"), ("골든크로스 (20일>100일)", "그대로 (핵심)"),
    ("추세 재진입 (ATR)", "폐기 — 20일 고점 돌파와 겹침"), ("숏 과밀 역발상 / 롱 과열 (펀딩비)", "폐기 — 서버에서 선물 데이터를 못 받아 검증·사용 불가"),
    ("지지선·직전 저점 이탈", "→ 20일 저점 이탈"), ("돌파 실패 (돌파선 재이탈)", "폐기 — 20일 저점 이탈·EMA 하향과 겹침"),
    ("거래량 동반 저점 붕괴 (10분)", "→ 돌파 거래량 (10분, 하방)"), ("단기 급락 가속 (10분)", "→ 10분 변동률·상대 거래량 (10분, 하방)"),
    ("저항선 돌파 실패 (윗꼬리)", "그대로 (검증 결과 제외)"), ("급등 후 매수세 소진", "그대로 (검증 결과 제외 — 오히려 더 오름)"),
    ("단기 과열 고점 (10분)", "→ 단기 과열 반전 (RSI 78 조건 삭제: 강한 상승마다 매도 신호가 떠서 매수를 막았음)"),
    ("20일선·50일선 이탈 / 데드크로스", "→ EMA20<EMA60 하향 돌파"), ("장기 추세선(150일) 이탈", "→ EMA60 하락 + EMA120 아래 안착"),
    ("추적 손절선 이탈 (ATR)", "그대로 (핵심)"), ("반등 목표 도달 (RSI 50)", "폐기 — 봇의 추적 손절로 대체"),
    ("내 손절선·목표 수익 도달", "폐기 — 봇·즐겨찾기 매수가 기준 손절/추적 손절로 대체"),
]


COMBO_FILTERS = {"X_WICK": "꼬리", "X_NOTFAR": "이격", "X_TREND": "정배열", "X_VOLSPIKE": "거래량 2.5배"}   # research combos_up 이름과 맞춤
DUPS = [("M_SCORE80", "M_RET"), ("M_SCORE80", "M_RVOL"), ("M_SQZ_BRK", "M_BRKVOL")]


def _norm(ws):
    """표 하나의 배점을 합계 100점으로 (엑셀 점수표처럼). 돌려주는 값: (정수 배점, 배율)"""
    tot = sum(w for w in ws.values() if w > 0)
    f = 100.0 / tot if tot else 1.0
    return {k: (max(1, round(w * f)) if w > 0 else 0) for k, w in ws.items()}, f


def build(R):
    """연구 결과 → 전략표. 0점(검증에서 손해) 조건은 표와 점수에서 뺀다. 장기 매수·장기 매도·단기 하방은 합계 100점으로 맞춤."""
    L, S = R["long"], R["short"]
    df = S.get("dfilter", {}).get("15", {})
    bcodes = [k for k, x in FT.COND.items() if x[0] == "long" and x[1] == "BUY"]
    scodes = [k for k, x in FT.COND.items() if x[0] == "long" and x[1] == "SELL"]
    mcodes = [k for k, x in FT.COND.items() if x[0] == "short"]
    emp_dn = S["emp"].get("-1") or S["emp"].get(-1) or {}
    ba, sa = L["buy"]["all"], L["sell"]["all"]
    # 표본 20건 미만이거나 전체 기간 결과 방향이 반대(매수 신호 뒤 다른 코인보다 약함 / 매도 신호 뒤 더 강함)면 0점
    okb = lambda k: (ba.get(k, {}).get("n") or 0) >= 20 and (ba[k].get("avg_x") or 0) > 0  # noqa: E731
    oks = lambda k: (sa.get(k, {}).get("n") or 0) >= 20 and (sa[k].get("avg_x") or 0) <= 0  # noqa: E731
    wb, fb = _norm({k: L["emp_buy"].get(k, 0.0) if okb(k) else 0.0 for k in bcodes})
    ws, fs = _norm({k: L["emp_sell"].get(k, 0.0) if oks(k) else 0.0 for k in scodes})
    wd, fd = _norm({k: emp_dn.get(k, 0.0) for k in mcodes})
    # 단기 상방 (로직표 v2 융합): '눌림 뒤 재출발' + 검증에서 승률을 올린 v2 필터 조합을 100점표로.
    #   눌림 뒤 재출발 50점(필수) + 고른 필터들이 나머지 50점 → 100점이면 진입. 필터가 없으면 눌림 뒤 재출발 100점.
    combo = None
    up_th = 55
    cc = [((v["win"] or 0), (v["avg"] or -99), k) for k, v in (S.get("combo_cmp") or {}).items() if k.startswith("롱|") and (v["n"] or 0) >= 20 and (v["avg"] or 0) > 0]
    if cc:
        _, _, combo = max(cc)
    if combo:
        fl_ = [k for k, nm in COMBO_FILTERS.items() if nm in combo.split("|")[1]]
        wu = {k: 0 for k in mcodes}
        if fl_:
            wu["M_PULLBACK"] = 50
            for k in fl_:
                wu[k] = round(50 / len(fl_))
            up_th = 100
        else:
            wu["M_PULLBACK"] = 100
    elif S.get("emp_up_f") and sum(S["emp_up_f"].values()) > 0:
        wu = {k: round(S["emp_up_f"].get(k, 0)) for k in mcodes}
    elif S.get("win_short"):                            # 재산정 표본이 부족하면: 모의 실행에서 확인된 '눌림 뒤 재출발'만
        wu = {k: (100 if k == "M_PULLBACK" else 0) for k in mcodes}
    else:
        wu = {k: (PULLBACK_W if k == "M_PULLBACK" else int(FT.COND[k][5]) if (df.get(f"{k}|1", {}).get("avg") or 0) > 0 else 0) for k in mcodes}
    # 겹치는 조건(특이 코인 예전 조건 ↔ 전략표 조건)은 점수가 높은 쪽 하나만
    for a_, b_ in DUPS:
        for w in (wu, wd):
            if w.get(a_, 0) > 0 and w.get(b_, 0) > 0:
                w[a_ if w[a_] < w[b_] else b_] = 0
    # 단기 일봉 필터: 모의 실행에서 승률이 가장 높았던 기준 (거래 15건 이상)
    best_T = 15
    if S.get("upf_sims"):
        cand = [(v["win"] or 0, int(k.split("|")[0])) for k, v in S["upf_sims"].items() if (v["n"] or 0) >= 15 and (v["avg"] or 0) > 0]
        if cand:
            best_T = max(cand)[1]
    # 평가 기간(찰나 vs 최근 N일·N봉): 모의 실행 승률이 가장 높은 것 (거래 20건↑ / 단기 15건↑, 평균 수익 > 비교 대상 최저)
    win_l, tb_e, ts_e = 3, 30, 20
    if L.get("win_long"):
        cand = [((v["win"] or 0), (v["avg"] or -99), k) for k, v in L["win_long"].items() if (v["n"] or 0) >= 20]
        if cand:
            _, _, k = max(cand)
            win_l, tb_e, ts_e = (int(x) for x in k.split("|"))
    win_up, win_dn = 1, 1
    ws_ = S.get("win_short") or {}
    up_c = [((v["win"] or 0), (v["avg"] or -99), int(k.split("|")[1]), int(k.split("|")[2])) for k, v in ws_.items() if k.startswith("롱|") and (v["n"] or 0) >= 15 and (v["avg"] or 0) > 0]
    dn_c = [((v["win"] or 0), (v["avg"] or -99), int(k.split("|")[1])) for k, v in ws_.items() if k.startswith("숏|") and (v["n"] or 0) >= 15 and (v["avg"] or 0) > 0]
    if up_c:
        _, _, win_up, best_T = max(up_c)                  # 평가 기간과 일봉 기준을 함께 고름
    if combo:
        best_T = int(combo.split("|")[2])                 # 고른 조합의 일봉 기준
    if dn_c:
        win_dn = max(dn_c)[2]
    tf = 10
    tc = S.get("tf_cmp") or {}
    if tc.get("5") and tc.get("10"):                    # 5분봉이 롱 전략 승률에서 확실히 낫다면 5분봉
        w10 = [v["win"] or 0 for k, v in tc["10"]["sims"].items() if k.startswith("롱")]
        w5 = [v["win"] or 0 for k, v in tc["5"]["sims"].items() if k.startswith("롱")]
        tf = 5 if sum(w5) / len(w5) > sum(w10) / len(w10) + 3 else 10
    W = {**wb, **ws, **{f"{k}|1": v for k, v in wu.items()}, **{f"{k}|-1": v for k, v in wd.items()}}
    conds, dropped = [], []

    def add(code, tab, k, w, **stat):
        name, desc = PLAIN.get(k, (FT.COND[k][3], ""))
        if w <= 0:
            dropped.append(dict(table=tab, name=name))
            return
        conds.append(dict(code=code, table=tab, name=name, desc=desc or FT.COND[k][4], tech=FT.COND[k][3], weight=w, source=FT.COND[k][6],
                          xlsx=FT.COND[k][5], **stat))
    for k in bcodes:
        a, base = L["buy"]["all"].get(k, {}), L["buy"]["all"]["_base"]
        add(k, "장기 매수", k, wb[k], n=a.get("n"), hit=a.get("hit"), base=base["hit"], avg=a.get("avg"), vs=a.get("avg_x"))
    for k in scodes:
        a, base = L["sell"]["all"].get(k, {}), L["sell"]["all"]["_base"]
        add(k, "장기 매도", k, ws[k], n=a.get("n"), hit=a.get("hit"), base=base["hit"], avg=a.get("avg"), vs=a.get("avg_x"))
    for k in mcodes:
        f, a = df.get(f"{k}|1", {}), S["cond_all"].get(f"{k}|1", {})
        if k in ("M_EXHAUST", "M_PANIC", "M_HOT_RSI"):    # 반전 조건: 상방 표에서는 쓰지 않음
            wu[k] = 0
        add(f"{k}|1", "단기 상방", k, wu[k], n=f.get("n"), avg=f.get("avg"), r4h=f.get("r24"), solo=a.get("avg"))
    for k in mcodes:
        a = S["cond_all"].get(f"{k}|-1", {})
        add(f"{k}|-1", "단기 하방", k, wd[k], n=a.get("n"), hit=a.get("hit"), base=a.get("base"), avg=a.get("avg"), r4h=a.get("r24"))
    order = {"장기 매수": 0, "장기 매도": 1, "단기 상방": 2, "단기 하방": 3}
    conds.sort(key=lambda r: (order[r["table"]], -r["weight"]))
    rank = {}
    for r in conds:
        rank[r["table"]] = rank.get(r["table"], 0) + 1
        r["rank"] = rank[r["table"]]
    cl = L["compare"]
    cmp = dict(long={k: dict(avg_x=v["buy"].get("top10", {}).get("avg_x"), hit=v["buy"].get("top10", {}).get("hit"), n=v["buy"].get("top10", {}).get("n")) for k, v in cl.items()},
               short={k: dict(dir=v.get("top5", {}).get("dir"), avg=v.get("top5", {}).get("avg"), n=v.get("top5", {}).get("n")) for k, v in S["compare"].items()})
    # 기준값: 모의 실행에서 가장 나았던 조합(연구 배점 기준 매수 30 · 매도 20 · 단기 일봉 15 · 하방 9)을 100점 배점으로 환산
    return dict(generated=datetime.now(KST).isoformat(timespec="minutes"), research=R["generated"], universe=len(R["universe"]),
                long=dict(buy_th=round(tb_e * fb), sell_th=round(ts_e * fs), short_daily_min=round(best_T * fb), win=win_l),
                short=dict(up_th=up_th, down_th=round(9 * fd), tf=tf, win_up=win_up, win_down=win_dn, combo=combo, setups=pick_setups(S.get("act_cmp") or {})),
                combo_compare=S.get("combo_cmp"), xlsx_compare=S.get("xlsx_cmp"),
                win_compare=dict(long=L.get("win_long"), short=ws_),
                tf_compare={k: v.get("sims") for k, v in tc.items()},
                method=dict(choice="합산", compare=cmp), weights=W, conds=conds, dropped=dropped, not_testable=FT.NOT_TESTABLE,
                old_map=[dict(old=a, new=b) for a, b in OLD_MAP])


def load(path=PATH):
    try:
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
        if s.get("weights"):
            return s
    except Exception:  # noqa
        pass
    s = dict(DEFAULT)
    s["weights"] = {k: float(x[5]) for k, x in FT.COND.items() if x[0] == "long"}
    for k, x in FT.COND.items():
        if x[0] == "short":
            s["weights"][f"{k}|1"] = PULLBACK_W if k == "M_PULLBACK" else float(x[5])
            s["weights"][f"{k}|-1"] = float(x[5])
    return s


def _on(F, i, codes, win):
    return [k for k in codes if any(F[k][max(0, i - win + 1):i + 1])]


def long_eval(d, h4, btc, S, i=None):
    """일봉(+4시간봉) 장기 매수·매도 점수. i = 기준 봉 (기본: 마지막 봉, 진행 중 봉이면 장중 잠정)."""
    if not d or len(d) < 30:
        return dict(buy=0, sell=0, buy_on=[], sell_on=[], note="일봉 부족")
    F = FT.daily_flags(d, h4, btc)
    i = len(d) - 1 if i is None else i
    W = S["weights"]
    bc = [k for k, x in FT.COND.items() if x[0] == "long" and x[1] == "BUY"]
    sc = [k for k, x in FT.COND.items() if x[0] == "long" and x[1] == "SELL"]
    wl = int((S.get("long") or {}).get("win", W_LONG))          # 평가 기간: 최근 wl일 안에 켜진 조건
    bo, so = _on(F, i, bc, wl), _on(F, i, sc, wl)
    item = lambda k: dict(code=k, name=PLAIN.get(k, (FT.COND[k][3],))[0], w=W.get(k, 0))  # noqa: E731
    return dict(buy=round(min(100.0, sum(W.get(k, 0) for k in bo)), 1), sell=round(min(100.0, sum(W.get(k, 0) for k in so)), 1),
                buy_on=sorted([item(k) for k in bo], key=lambda x: -x["w"]), sell_on=sorted([item(k) for k in so], key=lambda x: -x["w"]))


def m10_eval(bars, S, i=None):
    """10분봉 단기 상방·하방 점수 (마지막 '마감된' 봉 기준)."""
    if not bars or len(bars) < 60:
        return dict(up=0, down=0, up_on=[], down_on=[], r24=None)
    F = FT.m10_flags(bars)
    i = len(bars) - 1 if i is None else i
    W = S["weights"]
    sh = S.get("short") or {}
    out = {}
    for d, key in ((1, "up"), (-1, "down")):
        w = int(sh.get("win_up" if d > 0 else "win_down", 1))      # 평가 기간: 최근 w봉 안에 켜진 조건
        on = [k for k in F if any(F[k][d][max(0, i - w + 1):i + 1])]
        out[key] = round(min(100.0, sum(W.get(f"{k}|{d}", 0) for k in on)), 1)
        out[key + "_on"] = sorted([dict(code=k, name=PLAIN.get(k, (FT.COND[k][3],))[0], w=W.get(f"{k}|{d}", 0)) for k in on], key=lambda x: -x["w"])
    out["r24"] = round((bars[i]["c"] / bars[i - 144]["c"] - 1) * 100, 2) if i >= 144 else None
    out["r2h"] = round((bars[i]["c"] / bars[i - 12]["c"] - 1) * 100, 2) if i >= 12 else None      # 추격 매수 판단용 (2시간 등락)
    return out


EXITS = {   # 셋업별 청산 방식 (research.py 모의와 같은 값)
    "trend": dict(label="추세(손절5·추적5·최대 12시간)", stop_loss=5.0, take_profit=0.0, trail=5.0, max_h=12),
    "trend7": dict(label="추세 손절7(손절7·추적5·최대 12시간)", stop_loss=7.0, take_profit=0.0, trail=5.0, max_h=12),
    "trend10": dict(label="추세 손절10(손절10·추적5·최대 12시간)", stop_loss=10.0, take_profit=0.0, trail=5.0, max_h=12),
    "trend_atr": dict(label="추세 ATR손절(10분봉 ATR×3, 3~10%·추적5·최대 12시간)", stop_loss=5.0, take_profit=0.0, trail=5.0, max_h=12, sl_atr=(3.0, 3.0, 10.0)),
    "trend_be": dict(label="추세+본전(+4% 닿으면 손절선을 본전으로·손절5·추적5·최대 12시간)", stop_loss=5.0, take_profit=0.0, trail=5.0, max_h=12, be=4.0),
    "mr": dict(label="되돌림(평균선 복귀 청산·손절3·최대 2시간)", stop_loss=3.0, take_profit=0.0, trail=50.0, max_h=2),
    "quick": dict(label="빠른(익절2·손절2·최대 2시간)", stop_loss=2.0, take_profit=2.0, trail=50.0, max_h=2),
}


SETUP_MIN = dict(n=50, win=40.0, avg=0.2)   # 채택 기준: 검증 거래 50건↑, 승률 40%↑, 비용 뺀 평균 +0.2%↑
SETUP_NAMES = {("M_PULLBACK", 1): "상승장 눌림 뒤 재상승", ("M_PULLBACK", -1): "하락장 반등 실패 뒤 재하락",
               ("M_PANIC", 1): "투매 뒤 힘 빠짐(반등)", ("M_PANIC", -1): "급등 뒤 힘 빠짐(되밀림)",
               ("M_EXHAUST", 1): "급락 뒤 꺾임(반등)", ("M_EXHAUST", -1): "급등 뒤 꺾임(하락)",
               ("M_TURN", 1): "하락 추세 이탈 & 정배열 초입", ("M_TURN", -1): "상승 추세 이탈 & 역배열 초입",
               ("M_PB5", 1): "오른 코인 눌림 뒤 재상승(5%)", ("M_PB5", -1): "내린 코인 반등 뒤 재하락(5%)",
               ("M_SQZ2", 1): "수축 뒤 6시간 고점 돌파", ("M_SQZ2", -1): "수축 뒤 6시간 저점 이탈",
               ("V_RSI30", 1): "과매도 RSI 30 재돌파", ("V_RSI30", -1): "과매수 RSI 70 재이탈",
               ("M_HOT_RSI", 1): "급락 과매도 뒤 반등", ("M_HOT_RSI", -1): "급등 과열 뒤 꺾임",
               ("M_BRKVOL", 1): "거래량 2배 고점 돌파", ("M_BRKVOL", -1): "거래량 2배 저점 이탈",
               ("V_RETEST", 1): "돌파 뒤 눌림 지지", ("V_RETEST", -1): "이탈 뒤 되돌림 저항",
               ("M_ADXPB", 1): "ADX 추세 눌림목(상승)", ("M_ADXPB", -1): "ADX 추세 눌림목(하락)"}
for (_k, _d), _nm in list(SETUP_NAMES.items()):                      # 확인 진입 셋업 이름 = 원래 이름 + (확인 진입)
    if _k in FT.CONF_BASE:
        SETUP_NAMES[(_k + "_C", _d)] = _nm + " (확인 진입)"
FLT = {"전체": {}, "24h 변동폭 10%↑": {"v24_min": 10}, "일봉 15↑": {"dl_min": 15},      # research.SETUP_FILTERS 와 같은 이름
       "숏 차단 필터": {"lock": True}, "BTC 같은 방향": {"btc": True}, "정배열·유동성": {"trend": True},
       "숏 차단+BTC": {"lock": True, "btc": True}, "일봉 15↑+BTC": {"dl_min": 15, "btc": True},
       "BTC 레짐": {"regime": True}, "정배열·유동성+BTC 레짐": {"trend": True, "regime": True}}


# ── 로직표 12-16 (사용자 '단기매매 개선전략표'): 셋업별 진입 조건·청산. research 가 기존 필터·청산과 비교해 나은 것만 채택.
# 필터 키: v24_min/v24_max = 24시간 변동폭(%) 범위 · r2h_max = 직전 2시간 등락(%) 상한 · b24_min/b24_max = BTC 24시간 등락(%) 범위
#          btr = BTC 10분봉 EMA20 vs EMA60 방향(1 정배열/−1 역배열) · trend = 10분봉 정배열(롱)/역배열(숏)+거래대금 100억↑ · dl_min = 일봉 매수점수
TABLE_F = {
    ("M_SQZ2", 1): dict(v24_min=10, v24_max=45, btr=1),
    ("M_SQZ2", -1): dict(b24_max=0, btr=-1, trend=True),
    ("M_EXHAUST", -1): dict(v24_max=60, b24_max=1.5, r2h_max=20),
    ("M_PULLBACK", -1): dict(trend=True, b24_max=1.5, r2h_max=2.5),
    ("M_TURN", 1): dict(trend=True, btr=1, dl_min=15),
    ("M_PB5", -1): dict(trend=True, btr=-1, r2h_max=2.0),
    ("M_SQZ_BRK", 1): dict(v24_min=10, v24_max=40, b24_min=-1, r2h_max=8),
    ("M_HOT_RSI", 1): dict(v24_max=80),
    ("V_BB_REVERT", -1): dict(trend=True, r2h_max=3),
    ("V_BB_REVERT", 1): dict(dl_min=20, b24_min=0),
}
# 청산 키: stop_loss 손절% · be/be_lock = +be% 닿으면 손절선을 +be_lock%로 · trail_at/trail = +trail_at%부터 최고점 대비 trail% 되밀리면 청산
#          take_profit 전량 익절% · max_h 최대 보유 · early_h/early_min = early_h 시간 안에 최고 수익이 early_min% 못 가면 정리
EXIT_T = {
    ("M_SQZ2", 1): dict(stop_loss=3.5, be=3.0, be_lock=0.3, trail_at=5.0, trail=2.0, take_profit=9.5, max_h=12, early_h=6, early_min=1.5),
    ("M_SQZ2", -1): dict(stop_loss=3.5, be=3.0, be_lock=0.3, trail_at=5.5, trail=2.0, take_profit=10.0, max_h=10),
    ("M_EXHAUST", -1): dict(stop_loss=4.0, be=3.5, be_lock=0.3, trail_at=6.0, trail=2.2, take_profit=9.5, max_h=12, early_h=4, early_min=1.0),
    ("M_PULLBACK", -1): dict(stop_loss=3.5, be=3.0, be_lock=0.3, trail_at=5.0, trail=1.8, take_profit=9.0, max_h=8),
    ("M_TURN", 1): dict(stop_loss=3.0, be=2.5, be_lock=0.3, trail_at=4.5, trail=1.8, take_profit=8.5, max_h=12, early_h=6, early_min=1.0),
    ("M_PB5", -1): dict(stop_loss=3.0, be=2.5, be_lock=0.3, trail_at=4.5, trail=1.5, take_profit=8.0, max_h=8),
    ("M_SQZ_BRK", 1): dict(stop_loss=3.5, be=3.0, be_lock=0.3, trail_at=5.5, trail=2.0, take_profit=10.0, max_h=10),
    ("M_HOT_RSI", 1): dict(stop_loss=2.5, be=2.0, be_lock=0.3, trail_at=4.0, trail=1.2, take_profit=6.0, max_h=3),
    ("V_BB_REVERT", -1): dict(stop_loss=2.5, be=2.0, be_lock=0.2, trail_at=3.5, trail=1.2, take_profit=6.5, max_h=6),
    ("V_BB_REVERT", 1): dict(stop_loss=2.5, be=2.0, be_lock=0.2, trail_at=3.5, trail=1.2, take_profit=6.5, max_h=6),
}
TABLE_F[("M_ADXPB", 1)] = dict(btr=1, v24_min=12, v24_max=50, trend=True)
TABLE_F[("M_ADXPB", -1)] = dict(btr=-1, v24_min=12, v24_max=50, trend=True)
EXIT_T[("M_ADXPB", 1)] = EXIT_T[("M_ADXPB", -1)] = dict(stop_loss=3.5, be=3.0, be_lock=0.3, trail_at=5.5, trail=2.0, take_profit=10.0, max_h=10)
for (_k, _d) in list(TABLE_F):                                      # 확인 진입 셋업은 원래 셋업의 표 조건·표 청산을 그대로 씀
    if _k in FT.CONF_BASE:
        TABLE_F[(_k + "_C", _d)] = TABLE_F[(_k, _d)]
for (_k, _d) in list(EXIT_T):
    if _k in FT.CONF_BASE:
        EXIT_T[(_k + "_C", _d)] = EXIT_T[(_k, _d)]
TABLE_FLT = "로직표 12-16 조건"
TABLE_EX = "표 청산"


# ── 로직표 12-18 (사용자 '전략표 개선안'): 숏은 약세 코인·약세장에서만, 손절 4~4.5%, +3.5%부터 2~2.5% 추적, 최대 6시간
_S18 = dict(dl_max=15, v24_min=10, v24_max=35, b24_max=0)
TABLE_F2 = {
    ("M_BRKVOL", 1): dict(dl_min=15, b24_min=0, v24_min=10, v24_max=40),
    ("M_PULLBACK", 1): dict(dl_min=15, b24_min=0, v24_min=10, v24_max=40),
    ("M_PB5", 1): dict(dl_min=15, b24_min=0, v24_min=15, v24_max=40),
    ("M_PULLBACK", -1): dict(_S18, r2h_max=2.0),
    ("M_PB5", -1): dict(dl_max=15, v24_min=10, v24_max=35, btr=-1),
    ("M_SQZ2", -1): dict(_S18),
    ("V_BB_REVERT", -1): dict(_S18),
    ("M_BRKVOL", -1): dict(_S18),
    ("M_SQZ_BRK", -1): dict(_S18),
}
_L18 = dict(stop_loss=4.0, take_profit=0.0, trail_at=3.5, trail=2.0, max_h=6)
_X18 = dict(stop_loss=4.5, take_profit=0.0, trail_at=3.5, trail=2.5, max_h=6)
EXIT_T2 = {("M_BRKVOL", 1): dict(_L18), ("M_PULLBACK", 1): dict(_L18), ("M_PB5", 1): dict(_L18, stop_loss=3.5),
           ("M_PULLBACK", -1): dict(_X18), ("M_PB5", -1): dict(_X18), ("M_SQZ2", -1): dict(_X18), ("V_BB_REVERT", -1): dict(_X18),
           ("M_BRKVOL", -1): dict(_X18), ("M_SQZ_BRK", -1): dict(_X18, stop_loss=4.0)}
TABLE_FLT2 = "로직표 12-18 조건"
TABLE_EX2 = "표2 청산"
EXCLUDE = {("V_RETEST", -1)}
SHORT_SL_CAP = 7.0                      # 12-18 결정: 숏 손절 상한 (%)
SHORT_SIZE = 0.5                        # 12-18 결정: 숏 투입 비중 = 롱의 절반            # 사용자 결정(12-18): '이탈 뒤 되돌림 저항' 숏은 쓰지 않음


def table_of(ex):
    """청산 이름 → (표 이름, 청산표) 또는 None."""
    if ex.startswith(TABLE_EX2):
        return EXIT_T2
    if ex.startswith(TABLE_EX):
        return EXIT_T
    return None


def exit_label_t(e, tag="표 청산"):
    s = f"{tag}(손절{e['stop_loss']:g}"
    if e.get("be"):
        s += f"·+{e['be']:g}% 본전(+{e['be_lock']:g})"
    s += f"·+{e['trail_at']:g}%부터 {e['trail']:g}% 추적"
    if e.get("take_profit"):
        s += f"·익절{e['take_profit']:g}"
    s += f"·최대 {e['max_h']:g}시간"
    return s + (f"·{e['early_h']:g}시간 안 +{e['early_min']:g}% 못 가면 정리)" if e.get("early_h") else ")")


def setup_name(code, d):
    """셋업 이름 (확인 진입 '_C' 는 원래 이름 + (확인 진입))."""
    if (code, d) in SETUP_NAMES:
        return SETUP_NAMES[(code, d)]
    if code.endswith("_C"):
        return setup_name(code[:-2], d) + " (확인 진입)"
    return PLAIN.get(code, (code,))[0]


def pick_setups(act):
    """research act_cmp → 단기 봇이 쓸 셋업 (셋업·방향마다 가장 나은 필터·청산 하나)."""
    best = {}
    for key, x in act.items():
        side, code, flt, ex = key.split("|")
        if x["n"] < SETUP_MIN["n"] or (x["win"] or 0) < SETUP_MIN["win"] or (x["avg"] or 0) < SETUP_MIN["avg"]:
            continue
        d = 1 if side == "롱" else -1
        tbl = table_of(ex)
        style = "table" if tbl is not None else "trend7" if ex.startswith("손절7 ") else "trend10" if ex.startswith("손절10 ") else \
            "trend_atr" if ex.startswith("ATR손절") else "trend_be" if ex.startswith("추세+본전") else "trend" if ex.startswith("추세") else \
            "mr" if ex.startswith("되돌림") else "quick"
        k = (code, d)
        if k in EXCLUDE or (style == "table" and k not in tbl):
            continue
        if d < 0 and style in ("trend10", "trend_atr"):              # 12-18 결정: 숏 손절은 7% 이하 청산만 (ATR 손절은 최대 10%라 제외)
            continue
        flt_d = dict(TABLE_F.get(k, {}), table=True) if flt == TABLE_FLT else dict(TABLE_F2.get(k, {}), table="12-18") if flt == TABLE_FLT2 else FLT.get(flt, {})
        if k not in best or x["avg"] > best[k]["avg"] + 1e-9:
            best[k] = dict(code=code, dir=d, name=setup_name(code, d), filter=flt_d, filter_label=flt, exit=style,
                           exit_label=exit_label_t(tbl[k], "표 청산 12-18" if tbl is EXIT_T2 else "표 청산 12-16") if style == "table" else EXITS[style]["label"],
                           n=x["n"], win=x["win"], avg=x["avg"], per_day=x.get("per_day"))
            if style == "table":
                best[k]["exit_p"] = dict(tbl[k])
    for (code, d) in list(best):                                         # 확인 진입은 원래 셋업도 채택됐고 그보다 못하면 뺌 (같은 움직임 중복)
        if code.endswith("_C") and (code[:-2], d) in best and best[(code[:-2], d)]["avg"] >= best[(code, d)]["avg"]:
            del best[(code, d)]
    return sorted(best.values(), key=lambda x: -x["avg"])


def setup_eval(bars, S, i=None):
    """단기 셋업(검증으로 고른 진입 패턴) 중 마지막 마감 봉에서 켜진 것 + 평균선(EMA20)·24시간 변동폭."""
    sets = (S.get("short") or {}).get("setups") or []
    if not bars or len(bars) < 60 or not sets:
        return dict(fired=[], ema20=None, v24=None, lock=False, trend={1: False, -1: False})
    F = FT.m10_flags(bars)
    i = len(bars) - 1 if i is None else i
    from . import indicators as ind
    e20 = ind.ema([b["c"] for b in bars], 20)
    seg = bars[max(0, i - 144):i + 1]
    lo = min(b["l"] for b in seg)
    v24 = (max(b["h"] for b in seg) / lo - 1) * 100 if lo else 0
    fired = [x for x in sets if F.get(x["code"], {}).get(x["dir"], [False] * (i + 1))[i]]
    return dict(fired=fired, ema20=e20[i], v24=round(v24, 1), lock=FT.short_lock(bars)[i],
                trend={d: bool(F.get("X_TREND", {}).get(d, [False] * (i + 1))[i]) for d in (1, -1)})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--research", default="research/result.json")
    ap.add_argument("--out", default=PATH)
    a = ap.parse_args(argv)
    with open(a.research, encoding="utf-8") as f:
        R = json.load(f)
    s = build(R)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    print(f"전략표 {len(s['conds'])}개 조건 → {a.out}")


if __name__ == "__main__":
    main()
