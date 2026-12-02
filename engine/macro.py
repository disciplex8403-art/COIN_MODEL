"""거시·심리 지표 수집 -> -1(약세)~+1(강세) 점수.
자동 수집: 달러지수(DXY), 미 10년물, 나스닥 선물, VIX (Yahoo), 공포탐욕지수, 김치프리미엄(업비트 자체 데이터).
수동 입력(선택): docs/data/macro_manual.json {"fed_cut_prob": 0~100, "etf_net_flow_musd": 숫자} — 무료 API가 없어 직접 입력."""
from __future__ import annotations
import json
import os
from . import net


def _clip(x, lim=1.0):
    return max(-lim, min(lim, x))


def _yahoo_change(symbol, days=5):
    r = net.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}", {"range": "1mo", "interval": "1d"})
    try:
        closes = [x for x in r["chart"]["result"][0]["indicators"]["quote"][0]["close"] if x is not None]
        return (closes[-1] / closes[-1 - days] - 1) * 100, closes[-1]
    except Exception:  # noqa
        return None, None


def kimchi_premium(prices):
    """KRW-BTC / (USDT-BTC × KRW-USDT) - 1. 모두 업비트 데이터. prices: dict market->price"""
    try:
        return (prices["KRW-BTC"] / (prices["USDT-BTC"] * prices["KRW-USDT"]) - 1) * 100
    except Exception:  # noqa
        return None


def fear_greed():
    r = net.get_json("https://api.alternative.me/fng/", {"limit": 2})
    try:
        return int(r["data"][0]["value"])
    except Exception:  # noqa
        return None


def score_components(dxy, us10y, nq, vix, fng, kimchi, manual):
    """각 항목을 [-1, 1] 로. None 이면 제외."""
    comp = {}
    if dxy is not None:
        comp["달러지수(5일)"] = (_clip(-dxy / 1.0), f"{dxy:+.2f}%")
    if us10y is not None:
        comp["미국10년물(5일)"] = (_clip(-us10y / 5.0), f"{us10y:+.2f}%")
    if nq is not None:
        comp["나스닥선물(5일)"] = (_clip(nq / 3.0), f"{nq:+.2f}%")
    if vix is not None:
        comp["VIX(5일)"] = (_clip(-vix / 20.0), f"{vix:+.1f}%")
    if manual.get("fed_cut_prob") is not None:
        p = manual["fed_cut_prob"]
        comp["금리인하 확률(수동)"] = (0.3 if p >= 70 else -0.3 if p <= 30 else 0.0, f"{p:g}%")
    if manual.get("etf_net_flow_musd") is not None:
        f = manual["etf_net_flow_musd"]
        comp["ETF 순유입(수동)"] = (0.5 if f >= 200 else -0.5 if f <= -200 else 0.0, f"{f:+,.0f}M$")
    macro = {k: v for k, v in comp.items()}
    sent = {}
    if fng is not None:       # 역추세: 극단적 공포=기회, 극단적 탐욕=위험
        sent["공포탐욕지수"] = (0.5 if fng <= 20 else 0.2 if fng <= 35 else -0.5 if fng >= 80 else -0.2 if fng >= 65 else 0.0, str(fng))
    if kimchi is not None:
        sent["김치프리미엄"] = (-0.4 if kimchi > 5 else -0.15 if kimchi > 3 else 0.2 if kimchi < -1 else 0.0, f"{kimchi:+.2f}%")
    return macro, sent


def collect(prices, manual_path=None):
    manual = {}
    if manual_path and os.path.exists(manual_path):
        try:
            manual = json.load(open(manual_path, encoding="utf-8"))
        except Exception:  # noqa
            manual = {}
    dxy, _ = _yahoo_change("DX-Y.NYB")
    tny, _ = _yahoo_change("^TNX")
    nq, _ = _yahoo_change("NQ=F")
    vix, _ = _yahoo_change("^VIX")
    macro, sent = score_components(dxy, tny, nq, vix, fear_greed(), kimchi_premium(prices), manual)
    return dict(macro=macro, sentiment=sent)


def avg(d):
    return None if not d else sum(v for v, _ in d.values()) / len(d)
