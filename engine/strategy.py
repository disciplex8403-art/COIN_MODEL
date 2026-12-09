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
DEFAULT = dict(long=dict(buy_th=30, sell_th=20, short_daily_min=15), short=dict(up_th=55, down_th=17.6), weights={})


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


def build(R):
    L, S = R["long"], R["short"]
    conds, W = [], {}
    df15 = S.get("dfilter", {}).get("15", {})

    def verdict(w):
        return "핵심" if w >= 5 else "보조" if w > 0 else "제외"
    for k, x in FT.COND.items():
        mode, side, group, name, cond, xw, src = x
        if mode == "long":
            tab = "장기 매수" if side == "BUY" else "장기 매도"
            st = (L["buy"] if side == "BUY" else L["sell"])
            w = (L["emp_buy"] if side == "BUY" else L["emp_sell"]).get(k, 0.0)
            a, t = st["all"].get(k, {}), st["test"].get(k, {})
            base = st["all"]["_base"]
            row = dict(code=k, table=tab, group=group, name=name, cond=cond, xlsx=xw, source=src, weight=w, verdict=verdict(w),
                       horizon="14일", n=a.get("n"), hit=a.get("hit"), base=base["hit"], hit_x=a.get("hit_x"), base_x=base["hit_x"],
                       avg=a.get("avg"), avg_x=a.get("avg_x"), test_n=t.get("n"), test_avg_x=t.get("avg_x"))
            W[k] = w
            conds.append(row)
        else:
            for d, tab in ((1, "단기 상방"), (-1, "단기 하방")):
                a, t = S["cond_all"].get(f"{k}|{d}", {}), S["cond_test"].get(f"{k}|{d}", {})
                if d > 0:
                    w = PULLBACK_W if k == "M_PULLBACK" else float(xw)          # 상방은 일봉 추세 필터와 함께 엑셀 배점 사용
                    f = df15.get(f"{k}|1", {})
                    v = "핵심" if k == "M_PULLBACK" else ("보조" if xw else "제외")
                    note = f"일봉 매수점수 15↑ 코인만: n {f.get('n')} · 60분 {f.get('avg')}% · 4시간 {f.get('r24')}%"
                else:
                    w = S["emp"]["-1"].get(k, 0.0) if "-1" in S["emp"] else S["emp"][-1].get(k, 0.0)
                    v = verdict(w)
                    note = ""
                W[f"{k}|{d}"] = w
                conds.append(dict(code=f"{k}|{d}", table=tab, group=x[2], name=name, cond=cond, xlsx=xw, source=src, weight=w, verdict=v,
                                  horizon="60분", n=a.get("n"), hit=a.get("hit"), base=a.get("base"), avg=a.get("avg"), r24=a.get("r24"),
                                  base_avg=a.get("base_avg"), test_n=t.get("n"), test_hit=t.get("hit"), note=note))
    order = {"장기 매수": 0, "장기 매도": 1, "단기 상방": 2, "단기 하방": 3}
    vo = {"핵심": 0, "보조": 1, "제외": 2}
    conds.sort(key=lambda r: (order[r["table"]], vo[r["verdict"]], -(r["weight"] or 0), -(r.get("avg_x") or r.get("avg") or 0)))
    rank = {}
    for r in conds:
        rank[r["table"]] = rank.get(r["table"], 0) + 1
        r["rank"] = rank[r["table"]]
    cl = L["compare"]
    cmp = dict(long={k: dict(avg_x=v["buy"].get("top10", {}).get("avg_x"), hit=v["buy"].get("top10", {}).get("hit"), n=v["buy"].get("top10", {}).get("n")) for k, v in cl.items()},
               short={k: dict(dir=v.get("top5", {}).get("dir"), avg=v.get("top5", {}).get("avg"), n=v.get("top5", {}).get("n")) for k, v in S["compare"].items()})
    th_b = cl["합산·경험배점"]["buy"].get("top5", {}).get("th") or 30
    return dict(generated=datetime.now(KST).isoformat(timespec="minutes"), research=R["generated"], universe=len(R["universe"]),
                long_period=f"{L['cut']} 이전 학습 / 이후 검증 (14일 뒤 수익률)", short_rows=S["n_rows"],
                long=dict(buy_th=30, sell_th=20, short_daily_min=15, top5_th=th_b),     # 모의 결과 가장 나은 조합: 매수 30 · 매도 20 · 추적 15%
                short=dict(up_th=55, down_th=round(S["compare"]["합산·경험배점"].get("top2", {}).get("th") or 17.6, 1)),
                method=dict(choice="합산", compare=cmp), weights=W, conds=conds, not_testable=FT.NOT_TESTABLE,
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
    bo, so = _on(F, i, bc, W_LONG), _on(F, i, sc, W_LONG)
    item = lambda k: dict(code=k, name=FT.COND[k][3], w=W.get(k, 0))  # noqa: E731
    return dict(buy=round(min(100.0, sum(W.get(k, 0) for k in bo)), 1), sell=round(min(100.0, sum(W.get(k, 0) for k in so)), 1),
                buy_on=sorted([item(k) for k in bo], key=lambda x: -x["w"]), sell_on=sorted([item(k) for k in so], key=lambda x: -x["w"]))


def m10_eval(bars, S, i=None):
    """10분봉 단기 상방·하방 점수 (마지막 '마감된' 봉 기준)."""
    if not bars or len(bars) < 60:
        return dict(up=0, down=0, up_on=[], down_on=[], r24=None)
    F = FT.m10_flags(bars)
    i = len(bars) - 1 if i is None else i
    W = S["weights"]
    out = {}
    for d, key in ((1, "up"), (-1, "down")):
        on = [k for k in F if F[k][d][i]]
        out[key] = round(min(100.0, sum(W.get(f"{k}|{d}", 0) for k in on)), 1)
        out[key + "_on"] = sorted([dict(code=k, name=FT.COND[k][3], w=W.get(f"{k}|{d}", 0)) for k in on], key=lambda x: -x["w"])
    out["r24"] = round((bars[i]["c"] / bars[i - 144]["c"] - 1) * 100, 2) if i >= 144 else None
    return out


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
