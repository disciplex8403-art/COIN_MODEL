"""엑셀 '매매 전략 요약' 12개 규칙의 구현. 모든 판단은 마감된 일봉(09:00 KST) 기준.
각 신호는 어떤 규칙에 따랐는지 문장(text)으로 설명한다."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from . import indicators as ind
from .config import P, RULE_NAMES


def fmt(p):
    if p is None:
        return "-"
    if p >= 1000:
        return f"{p:,.0f}"
    if p >= 100:
        return f"{p:,.1f}"
    if p >= 1:
        return f"{p:,.2f}"
    return f"{p:.4f}"


@dataclass
class Signal:
    rule_id: int
    side: str           # BUY / SELL
    text: str
    key: str            # 중복 알림 방지 키
    ttl_hours: int = 24 * 30
    stage: str = "close"   # close=마감 확정 / live=장중(미확정) / price=현재가 기준

    @property
    def rule(self):
        return RULE_NAMES[self.rule_id]

    @property
    def code(self):
        """매수·매도 신호표(catalog) 코드."""
        from .catalog import code_of_signal
        k = self.key[2:] if self.key.startswith("i|") else self.key
        return code_of_signal(self.rule_id, k)

    @property
    def name(self):
        from .catalog import SIGNALS
        return SIGNALS[self.code][1] if self.code else self.rule

    @property
    def base(self):
        from .catalog import base_score
        return base_score(self.code)[0] if self.code else None

    def to_dict(self):
        d = asdict(self)
        d.update(rule=self.rule, code=self.code, name=self.name, base=self.base)
        return d


class Ctx:
    """마감 일봉에서 지표를 한 번만 계산해 둔다."""

    def __init__(self, daily, weekly=None, monthly=None, cfg=P):
        self.cfg = cfg
        self.d = daily
        self.w = weekly if weekly is not None else []
        self.m = monthly if monthly is not None else []
        self.o = [x["o"] for x in daily]
        self.h = [x["h"] for x in daily]
        self.l = [x["l"] for x in daily]
        self.c = [x["c"] for x in daily]
        self.v = [x["v"] for x in daily]
        self.sma20 = ind.sma(self.c, cfg["sma_fast"])
        self.sma50 = ind.sma(self.c, cfg["sma_mid"])
        self.sma100 = ind.sma(self.c, cfg["sma_slow"])
        self.ema150 = ind.ema(self.c, cfg["ema_long"])
        self.rsi = ind.rsi(self.c, cfg["rsi_n"])
        self.atr = ind.atr(self.h, self.l, self.c, cfg["atr_n"])
        self.date = str(daily[-1]["t"])
        self.last = daily[-1]
        self.close = self.c[-1]

    def vol_avg(self, idx):
        """idx 봉 직전 20일 평균 거래량."""
        n = self.cfg["vol_avg_n"]
        if idx < n:
            return None
        return sum(self.v[idx - n:idx]) / n

    def last_pivot_low(self):
        lows, _ = ind.pivots(self.d, self.cfg["pivot_k"])
        return lows[-1] if lows else None

    def levels(self):
        """지지/저항 후보: 주봉(2-2)·월봉(1-1) 피벗 고저점 + 최근 30일 박스 상·하단."""
        out = []
        for name, series, k in (("주봉", self.w, 2), ("월봉", self.m, 1)):
            lows, highs = ind.pivots(series, k)
            out += [(p, f"{name} 저점") for _, p in lows]
            out += [(p, f"{name} 고점") for _, p in highs]
        n = self.cfg["box_days"]
        if len(self.d) >= n + 1:
            # 박스권은 마지막 봉 직전 n일 기준 (마지막 봉 자신이 기준선이 되지 않도록)
            out.append((min(self.l[-n - 1:-1]), f"{n}일 박스권 하단"))
            out.append((max(self.h[-n - 1:-1]), f"{n}일 박스권 상단"))
        return out


# ------------------------------------------------------------------ 규칙들

def rule1(name, price, buy, stop_on, stop_pct, tp_pct):
    s = []
    if not buy or not price:
        return s
    pct = (price / buy - 1) * 100
    if stop_on and pct <= -stop_pct + 1e-9:
        s.append(Signal(1, "SELL", f"{name}이(가) 지정가(매수가 {fmt(buy)}) 대비 {pct:+.1f}% — 손절 기준 -{stop_pct:g}% 도달 (현재가 {fmt(price)})",
                        f"1|stop|{buy}", 24 * 365))
    if pct >= tp_pct - 1e-9:
        s.append(Signal(1, "SELL", f"{name}이(가) 지정가(매수가 {fmt(buy)}) 대비 {pct:+.1f}% — 익절 기준 +{tp_pct:g}% 도달 (현재가 {fmt(price)})",
                        f"1|tp|{buy}", 24 * 365))
    return s


def rule2(name, x: Ctx, holding):
    s, c = [], x.cfg
    r = x.rsi
    if len(r) > 1 and r[-1] is not None and r[-2] is not None:
        if r[-2] < c["rsi_low"] <= r[-1]:
            s.append(Signal(2, "BUY", f"{name}의 RSI가 {c['rsi_low']} 아래에서 위로 복귀했습니다 (RSI {r[-2]:.1f} → {r[-1]:.1f})", f"2|buy|{x.date}"))
        if holding:
            if r[-2] < c["rsi_exit"] <= r[-1]:
                s.append(Signal(2, "SELL", f"{name}의 RSI가 {c['rsi_exit']}에 도달했습니다 (RSI {r[-1]:.1f}) — 평균회귀 목표 달성", f"2|sell50|{x.date}"))
            if ind.crossed_down(x.c, x.sma20):
                s.append(Signal(2, "SELL", f"{name}이(가) 20일선({fmt(x.sma20[-1])}) 아래로 내려가 마감했습니다", f"2|sell20|{x.date}"))
            pl = x.last_pivot_low()
            if pl and len(x.c) > 1 and x.c[-2] >= pl[1] > x.c[-1]:
                s.append(Signal(2, "SELL", f"{name}이(가) 직전 저점({fmt(pl[1])}) 아래로 내려가 마감했습니다", f"2|sellpl|{x.date}"))
    return s


def rule3(name, x: Ctx, holding, buy):
    s, c = [], x.cfg
    a = x.atr[-1]
    if a is None or len(x.c) < 2:
        return s
    tol = c["tol_atr"] * a
    brk = c["break_atr"] * a
    last, prev_close = x.last, x.c[-2]
    levels = x.levels()
    # 매수: 지지 구간을 건드리고 아랫꼬리를 남긴 채, 지지선 위에서 마감
    best = None
    for p, label in levels:
        if p - tol <= last["l"] <= p + tol and last["c"] >= p:
            dist = abs(last["l"] - p)
            if best is None or dist < best[0]:
                best = (dist, p, label)
    if best and ind.lower_wick_ratio(last) >= c["wick_ratio"]:
        _, p, label = best
        s.append(Signal(3, "BUY", f"{name}이(가) {label} {fmt(p)} 부근에서 아랫꼬리(비율 {ind.lower_wick_ratio(last):.0%})를 남기고 지지선 위에서 마감했습니다", f"3|buy|{x.date}|{p:.6g}"))
    # 매도: 지지선 종가 이탈(손절) / 저항 터치(익절)
    sup = [(p, lb) for p, lb in levels if p <= prev_close]
    if sup:
        p, lb = max(sup)
        if last["c"] < p - brk:
            s.append(Signal(3, "SELL", f"{name}이(가) {lb} {fmt(p)} 아래로 이탈해 마감했습니다 — 지지선 이탈 손절", f"3|stop|{x.date}|{p:.6g}"))
    res = [(p, lb) for p, lb in levels if p > prev_close]
    if res:
        p, lb = min(res)
        if last["h"] >= p - brk and last["c"] < p and (not holding or not buy or p > buy):
            s.append(Signal(3, "SELL", f"{name}이(가) {lb} {fmt(p)}에 도달했다가 돌파하지 못했습니다 — 상단 저항 익절 구간", f"3|tp|{x.date}|{p:.6g}"))
    return s


def _breakout_level(x: Ctx, idx):
    n = x.cfg["breakout_days"]
    if idx < n:
        return None
    prev_high = max(x.h[idx - n:idx])
    va = x.vol_avg(idx)
    if va and x.c[idx] > prev_high and x.v[idx] >= x.cfg["breakout_vol_mult"] * va:
        return prev_high
    return None


def rule4(name, x: Ctx):
    s, c = [], x.cfg
    i = len(x.c) - 1
    lvl = _breakout_level(x, i)
    if lvl:
        va = x.vol_avg(i)
        s.append(Signal(4, "BUY", f"{name}이(가) {c['breakout_days']}일 고점({fmt(lvl)})을 거래량 평균의 {x.v[i]/va:.1f}배(기준 {c['breakout_vol_mult']}배)로 돌파했습니다", f"4|buy|{x.date}"))
    # 최근 breakout_lookback일 내 돌파가 있었고, 돌파선 아래로 이탈해 마감
    for j in range(i - 1, max(i - c["breakout_lookback"], 0) - 1, -1):
        lv = _breakout_level(x, j)
        if lv:
            if x.c[-2] >= lv > x.c[-1]:
                s.append(Signal(4, "SELL", f"{name}이(가) 거래량 동반 돌파선({fmt(lv)}) 아래로 이탈해 마감했습니다", f"4|sell|{x.date}"))
            break
    return s


def rule5(name, x: Ctx):
    s, c = [], x.cfg
    i = len(x.c) - 1
    for lb in range(1, c["spike_lookback"] + 1):
        j = i - lb
        va = x.vol_avg(j)
        if not va or x.v[j] < c["spike_vol_mult"] * va:
            continue
        faded = x.v[i] < c["fade_ratio"] * x.v[j]
        down = x.c[j] < x.o[j]
        if faded and down and x.c[j] < (x.sma20[j] or x.c[j] + 1) and ind.lower_wick_ratio(x.last) >= c["wick_ratio"]:
            s.append(Signal(5, "BUY", f"{name}: 하락 중 거래량 폭발({x.v[j]/va:.1f}배, {lb}일 전) 후 거래량 감소({x.v[i]/x.v[j]:.0%})와 아랫꼬리 — 투매 종료 신호", f"5|buy|{x.date}"))
            break
        if faded and (not down) and x.c[j] > x.o[j] and ind.upper_wick_ratio(x.last) >= c["wick_ratio"]:
            s.append(Signal(5, "SELL", f"{name}: 상승 중 거래량 폭발({x.v[j]/va:.1f}배, {lb}일 전) 후 거래량 감소({x.v[i]/x.v[j]:.0%})와 윗꼬리 — 과열 종료 신호", f"5|sell|{x.date}"))
            break
    return s


def rule6(name, x: Ctx, dv):
    if not dv:
        return []
    s, c = [], x.cfg
    fund = dv.get("funding_daily") or []
    oi = dv.get("oi_daily") or []
    src = dv.get("source", "")
    # 매수 1) 숏 과밀 + 아랫꼬리
    k = c["funding_short_days"]
    if len(fund) >= k and all(f < 0 for _, f in fund[-k:]) and ind.lower_wick_ratio(x.last) >= c["wick_ratio"]:
        s.append(Signal(6, "BUY", f"{name}: 숏 과밀(일평균 펀딩비 {k}일 연속 음수, 최근 {fund[-1][1]*100:.4f}%, {src}) + 아랫꼬리", f"6|short|{x.date}"))
    # 매수 2) 대량 청산(OI 급감 + 거래량 폭발) 후 거래량 감소
    oi_map = dict(oi)
    dates = [str(d["t"]) for d in x.d]
    i = len(x.c) - 1
    for lb in range(1, 4):
        j = i - lb
        va = x.vol_avg(j)
        if not va or j < 1:
            continue
        o_now, o_prev = oi_map.get(dates[j]), oi_map.get(dates[j - 1])
        if o_now and o_prev and (o_now / o_prev - 1) * 100 <= -c["liq_oi_drop_pct"] and x.v[j] >= c["spike_vol_mult"] * va and x.v[i] < c["fade_ratio"] * x.v[j]:
            s.append(Signal(6, "BUY", f"{name}: 대량 청산 추정({lb}일 전 미결제약정 {((o_now/o_prev)-1)*100:.1f}%, 거래량 {x.v[j]/va:.1f}배) 후 거래량 감소", f"6|liq|{x.date}"))
            break
    # 매도: 직전 저점 이탈 / 롱 과열
    pl = x.last_pivot_low()
    if pl and len(x.c) > 1 and x.c[-2] >= pl[1] > x.c[-1]:
        s.append(Signal(6, "SELL", f"{name}이(가) 직전 저점({fmt(pl[1])}) 아래로 이탈해 마감했습니다", f"6|sellpl|{x.date}"))
    if fund and fund[-1][1] >= c["funding_hot"]:
        s.append(Signal(6, "SELL", f"{name}: 롱 과열(일평균 펀딩비 {fund[-1][1]*100:.4f}% ≥ {c['funding_hot']*100:.3f}%, {src})", "6|hot", 24 * 3))
    return s


def rule7(name, x: Ctx):
    flips, state, ref = ind.atr_trailing_flips(x.c, x.atr, x.cfg["atr_mult"])
    if not flips or flips[-1][0] != len(x.c) - 1:
        return []
    side = flips[-1][1]
    a = x.atr[-1]
    m = x.cfg["atr_mult"]
    if side == "SELL":
        return [Signal(7, "SELL", f"{name}이(가) 최고점 대비 ATR({fmt(a)})의 {m}배 아래로 내려가 마감했습니다 (추적 손절선 이탈)", f"7|sell|{x.date}")]
    return [Signal(7, "BUY", f"{name}이(가) 저점 대비 ATR({fmt(a)})의 {m}배 위로 올라가 마감했습니다 (추세 재진입)", f"7|buy|{x.date}")]


def _line_rule(rid, name, x, line, label, key):
    if ind.crossed_up(x.c, line):
        return [Signal(rid, "BUY", f"{name}이(가) {label}({fmt(line[-1])}) 위로 올라갔습니다 (종가 {fmt(x.close)})", f"{key}|buy|{x.date}")]
    if ind.crossed_down(x.c, line):
        return [Signal(rid, "SELL", f"{name}이(가) {label}({fmt(line[-1])}) 아래로 내려갔습니다 (종가 {fmt(x.close)})", f"{key}|sell|{x.date}")]
    return []


def rule8(name, x):
    return _line_rule(8, name, x, x.sma50, "50일선", "8")


def rule9(name, x):
    return _line_rule(9, name, x, x.ema150, "150일 지수이동평균", "9")


def rule10(name, x):
    if ind.crossed_up(x.sma20, x.sma100):
        return [Signal(10, "BUY", f"{name}: 20일선({fmt(x.sma20[-1])})이 100일선({fmt(x.sma100[-1])}) 위로 올라왔습니다 (골든크로스)", f"10|buy|{x.date}")]
    if ind.crossed_down(x.sma20, x.sma100):
        return [Signal(10, "SELL", f"{name}: 20일선({fmt(x.sma20[-1])})이 100일선({fmt(x.sma100[-1])}) 아래로 내려갔습니다 (데드크로스)", f"10|sell|{x.date}")]
    return []


def rule11(name, x, holding):
    r = x.rsi
    if holding or len(r) < 2 or r[-1] is None or r[-2] is None:
        return []
    lo = x.cfg["rsi_low"]
    if r[-2] > lo >= r[-1]:
        return [Signal(11, "BUY", f"{name}의 RSI가 {lo} 이하로 내려갔습니다 (RSI {r[-1]:.1f}, 미보유 상태 역추세 매수 후보)", f"11|buy|{x.date}")]
    return []


def rule12(name, x, dv):
    if not dv:
        return []
    c = x.cfg
    fund, oi = dv.get("funding_daily") or [], dv.get("oi_daily") or []
    n = c["funding_streak_days"]
    if len(fund) < n or len(oi) < 8:
        return []
    last_n = [f for _, f in fund[-n:]]
    oi_chg = (oi[-1][1] / oi[-8][1] - 1) * 100 if oi[-8][1] else 0
    src = dv.get("source", "")
    if all(f < 0 for f in last_n) and oi_chg >= c["oi_up_pct"]:
        return [Signal(12, "BUY", f"{name}: 일평균 펀딩비가 {n}일 연속 음수이고 미결제약정이 7일간 {oi_chg:+.1f}% 증가 ({src})", f"12|buy|{x.date}")]
    if all(f > 0 for f in last_n) and oi_chg >= c["oi_up_pct"]:
        return [Signal(12, "SELL", f"{name}: 일평균 펀딩비가 {n}일 연속 양수이고 미결제약정이 7일간 {oi_chg:+.1f}% 증가 ({src})", f"12|sell|{x.date}")]
    return []


# ------------------------------------------------------------------ 종합

def evaluate(name, x: Ctx, price, buy=None, dv=None, stop_on=True, stop_pct=None, tp_pct=None, include_rule1=True):
    """buy 가 있으면 '보유 중'으로 본다. 규칙 1·2의 매도는 보유 중일 때만, 규칙 11은 미보유일 때만."""
    holding = bool(buy)
    stop_pct = stop_pct if stop_pct is not None else P["default_stop_pct"]
    tp_pct = tp_pct if tp_pct is not None else P["default_tp_pct"]
    sigs = []
    if include_rule1:
        sigs += rule1(name, price, buy, stop_on, stop_pct, tp_pct)
    sigs += rule2(name, x, holding)
    sigs += rule3(name, x, holding, buy)
    sigs += rule4(name, x)
    sigs += rule5(name, x)
    sigs += rule6(name, x, dv)
    sigs += rule7(name, x)
    sigs += rule8(name, x)
    sigs += rule9(name, x)
    sigs += rule10(name, x)
    sigs += rule11(name, x, holding)
    sigs += rule12(name, x, dv)
    sigs.sort(key=lambda s: s.rule_id)   # 표의 우선순위 순
    return sigs


def status(x: Ctx):
    """신호가 없을 때도 보여줄 현재 상태 요약."""
    def pos(line):
        return None if line[-1] is None else ("위" if x.close > line[-1] else "아래")
    return dict(
        close=x.close, date=x.date,
        rsi=None if x.rsi[-1] is None else round(x.rsi[-1], 1),
        atr=None if x.atr[-1] is None else x.atr[-1],
        sma20=x.sma20[-1], sma50=x.sma50[-1], sma100=x.sma100[-1], ema150=x.ema150[-1],
        vs_sma50=pos(x.sma50), vs_ema150=pos(x.ema150),
        cross_20_100=None if x.sma100[-1] is None else ("20일선>100일선" if x.sma20[-1] > x.sma100[-1] else "20일선<100일선"),
    )
