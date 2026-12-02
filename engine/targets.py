"""일 단위 목표가. 차트(추세·모멘텀·거래량) + 파생 + 거시 + 심리 점수를 합쳐
'다음 09:00 KST 마감 시점의 예상 중심가 / 상·하단 범위'를 계산한다. 예측이 아니라 시나리오 추정이다."""
from __future__ import annotations
from . import indicators as ind
from . import macro as macro_mod
from .rules import Ctx

WEIGHTS = dict(trend=0.35, momentum=0.15, volume=0.10, deriv=0.10, macro=0.20, sentiment=0.10)


def trend_score(x: Ctx):
    s, parts = 0.0, []
    for label, ok, w in (("종가>50일선", x.sma50[-1] is not None and x.close > x.sma50[-1], 0.4),
                         ("종가>150일EMA", x.ema150[-1] is not None and x.close > x.ema150[-1], 0.3),
                         ("20일선>100일선", None not in (x.sma20[-1], x.sma100[-1]) and x.sma20[-1] > x.sma100[-1], 0.3)):
        s += w if ok else -w
        parts.append(f"{label}:{'O' if ok else 'X'}")
    return s, " ".join(parts)


def momentum_score(x: Ctx):
    r = x.rsi[-1]
    if r is None:
        return None, ""
    if r >= 70:
        v = -0.5
    elif r >= 55:
        v = 0.3
    elif r >= 45:
        v = 0.0
    elif r >= 30:
        v = -0.3
    else:
        v = 0.5
    return v, f"RSI {r:.0f}"


def volume_score(x: Ctx):
    if len(x.c) < 25:
        return None, ""
    ret5 = x.c[-1] / x.c[-6] - 1
    v5 = sum(x.v[-5:]) / 5
    v20 = sum(x.v[-25:-5]) / 20
    strong = v5 > v20
    v = (1 if ret5 > 0 else -1) * (0.6 if strong else 0.2)
    return v, f"5일 {ret5:+.1%}, 거래량 {'증가' if strong else '감소'}"


def deriv_score(dv, cfg_hot=0.0003):
    f = (dv or {}).get("funding_daily") or []
    if not f:
        return None, ""
    r = f[-1][1]
    v = -0.5 if r >= cfg_hot else 0.5 if r <= -0.0001 else 0.0
    return v, f"펀딩비 {r*100:.4f}%"


def compute(x: Ctx, price, dv, macro_info):
    a = x.atr[-1]
    if a is None:
        return None
    comp = {}
    t, tn = trend_score(x)
    comp["trend"] = (t, tn)
    comp["momentum"] = momentum_score(x)
    comp["volume"] = volume_score(x)
    comp["deriv"] = deriv_score(dv)
    comp["macro"] = (macro_mod.avg(macro_info.get("macro", {})), ", ".join(f"{k} {d}" for k, (_, d) in macro_info.get("macro", {}).items()))
    comp["sentiment"] = (macro_mod.avg(macro_info.get("sentiment", {})), ", ".join(f"{k} {d}" for k, (_, d) in macro_info.get("sentiment", {}).items()))
    used = {k: v for k, v in comp.items() if v[0] is not None}
    wsum = sum(WEIGHTS[k] for k in used)
    score = sum(WEIGHTS[k] * v[0] for k, v in used.items()) / wsum if wsum else 0.0
    mid = x.close + score * 0.5 * a
    levels = x.levels()
    above = sorted(p for p, _ in levels if p > price * 1.0)
    below = sorted((p for p, _ in levels if p < price), reverse=True)
    res = next(((p, lb) for p, lb in sorted(levels) if p > price + a), None)
    sup = next(((p, lb) for p, lb in sorted(levels, reverse=True) if p < price - 0.0), None)
    stance = "상승 우위" if score >= 0.25 else "하락 우위" if score <= -0.25 else "중립"
    return dict(
        base_date=x.date, close=x.close, price=price, atr=a, score=round(score, 3), stance=stance,
        target_mid=mid, target_high=mid + 0.8 * a, target_low=mid - 0.8 * a,
        next_resistance=None if not res else dict(price=res[0], label=res[1]),
        next_support=None if not sup else dict(price=sup[0], label=sup[1]),
        factors={k: dict(score=None if v[0] is None else round(v[0], 2), note=v[1], weight=WEIGHTS[k]) for k, v in comp.items()},
        note="다음 09:00(KST) 마감 기준 시나리오 추정치이며 투자 조언이 아닙니다.",
    )
