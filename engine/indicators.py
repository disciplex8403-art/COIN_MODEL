"""표준 라이브러리만 사용하는 지표 계산."""
from __future__ import annotations
from datetime import date, timedelta


def sma(v, n):
    out = [None] * len(v)
    s = 0.0
    for i, x in enumerate(v):
        s += x
        if i >= n:
            s -= v[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(v, n):
    out = [None] * len(v)
    if len(v) < n:
        return out
    out[n - 1] = sum(v[:n]) / n
    k = 2 / (n + 1)
    for i in range(n, len(v)):
        out[i] = v[i] * k + out[i - 1] * (1 - k)
    return out


def rsi(c, n=14):
    out = [None] * len(c)
    if len(c) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n

    def val(ag, al):
        if al == 0:
            return 100.0 if ag > 0 else 50.0
        return 100 - 100 / (1 + ag / al)

    out[n] = val(ag, al)
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = val(ag, al)
    return out


def atr(h, l, c, n=14):
    out = [None] * len(c)
    if len(c) <= n:
        return out
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    a = sum(tr[1:n + 1]) / n
    out[n] = a
    for i in range(n + 1, len(c)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def crossed_up(a, b, i=-1):
    """a 가 b 를 아래에서 위로 돌파 (i 번째 봉에서)."""
    try:
        p, q, r, s = a[i - 1], b[i - 1], a[i], b[i]
    except IndexError:
        return False
    if None in (p, q, r, s):
        return False
    return p <= q and r > s


def crossed_down(a, b, i=-1):
    try:
        p, q, r, s = a[i - 1], b[i - 1], a[i], b[i]
    except IndexError:
        return False
    if None in (p, q, r, s):
        return False
    return p >= q and r < s


def pivots(candles, k):
    """프랙탈 피벗. 좌우 k봉보다 낮은 저점 / 높은 고점. [(index, price)]"""
    lows, highs = [], []
    n = len(candles)
    for i in range(k, n - k):
        lo = candles[i]["l"]
        hi = candles[i]["h"]
        if all(lo < candles[j]["l"] for j in range(i - k, i)) and all(lo <= candles[j]["l"] for j in range(i + 1, i + k + 1)):
            lows.append((i, lo))
        if all(hi > candles[j]["h"] for j in range(i - k, i)) and all(hi >= candles[j]["h"] for j in range(i + 1, i + k + 1)):
            highs.append((i, hi))
    return lows, highs


def lower_wick_ratio(c):
    rng = c["h"] - c["l"]
    return 0.0 if rng <= 0 else (min(c["o"], c["c"]) - c["l"]) / rng


def upper_wick_ratio(c):
    rng = c["h"] - c["l"]
    return 0.0 if rng <= 0 else (c["h"] - max(c["o"], c["c"])) / rng


def atr_trailing_flips(closes, atrs, mult=2.5):
    """규칙 7 해석: 샹들리에/슈퍼트렌드식 상태 머신.
    롱 상태: 최고 종가 - mult*ATR 아래로 종가 마감 -> SELL 전환
    숏(관망) 상태: 최저 종가 + mult*ATR 위로 종가 마감 -> BUY 전환
    return (flips[(idx, 'BUY'|'SELL')], state, ref)"""
    first = next((i for i, a in enumerate(atrs) if a is not None), None)
    if first is None:
        return [], None, None
    state, ref = "long", closes[first]
    flips = []
    for i in range(first + 1, len(closes)):
        c, a = closes[i], atrs[i]
        if state == "long":
            ref = max(ref, c)
            if c < ref - mult * a:
                state, ref = "flat", c
                flips.append((i, "SELL"))
        else:
            ref = min(ref, c)
            if c > ref + mult * a:
                state, ref = "long", c
                flips.append((i, "BUY"))
    return flips, state, ref


# ---------- 일봉 -> 주봉/월봉 (업비트 주/월 경계와 동일: 월요일·1일 09:00 KST = 00:00 UTC) ----------

def _agg(group):
    return dict(t=group[0]["t"], o=group[0]["o"], h=max(x["h"] for x in group),
                l=min(x["l"] for x in group), c=group[-1]["c"], v=sum(x["v"] for x in group))


def to_weekly(daily, today):
    """완결된 주봉만. daily: 오래된 것부터, 'closed' 일봉."""
    groups, order = {}, []
    for c in daily:
        k = c["t"] - timedelta(days=c["t"].weekday())
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(c)
    out = []
    for idx, k in enumerate(order):
        if k + timedelta(days=7) > today:       # 진행 중인 주
            continue
        if idx == 0 and groups[k][0]["t"] != k:  # 데이터가 주중에 시작 -> 불완전
            continue
        out.append(_agg(groups[k]))
    return out


def to_monthly(daily, today):
    groups, order = {}, []
    for c in daily:
        k = c["t"].replace(day=1)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(c)
    out = []
    for idx, k in enumerate(order):
        nxt = date(k.year + (k.month == 12), k.month % 12 + 1, 1)
        if nxt > today:
            continue
        if idx == 0 and groups[k][0]["t"] != k:
            continue
        out.append(_agg(groups[k]))
    return out
