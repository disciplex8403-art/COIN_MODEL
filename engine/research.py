"""전략 검증 연구 (GitHub Actions 에서 실행: python -m engine.research --out research).

1) 조건별 적중률: 장기(일봉·4시간봉, 14일 뒤) / 단기(10분봉, 60분 뒤). 같은 날 전체 코인 평균을 뺀 '초과 수익'도 함께.
2) 점수 방식 비교: (1) 조건 점수 합산  vs  (2) 현재 방식(그룹 안 최댓값+25%, 그룹끼리 확률 결합).
   같은 조건·같은 강도로 앞 65% 기간에서 강도를 정하고, 뒤 35% 기간(본 적 없는 기간)에서 성적을 잰다 (워크포워드).
3) 전략 모의 실행: 장기 분할 매집 / 단기 10분봉 진입(손절·익절·시간 청산).
4) 사례: 2026-12-08~10 큰 장(카타나·인튜이션·제타체인 등)에서 새 점수가 어떻게 나왔는지.
결과: <out>/result.json, <out>/REPORT.md
"""
from __future__ import annotations
import argparse
import json
import os
import statistics as stt
import time
from datetime import date, datetime, timedelta, timezone

from . import upbit, net, features as FT, indicators as ind, strategy as SG

STABLE = {"USDT", "USDC", "USDS", "USD1", "DAI", "TUSD", "PYUSD", "USDE"}
KST = timezone(timedelta(hours=9))
H_LONG = 14
COST = 0.3            # 왕복 수수료+미끄러짐 (%)
W_LONG = 3            # 장기 조건은 최근 3일 안에 났으면 '활성'
W_SHORT = 1
WINS_LONG = (1, 3, 5, 7)    # 장기: 최근 W일 안에 켜진 조건을 점수에 넣음 (1 = 그날만)
WINS_SHORT = (1, 2, 3, 6)   # 단기: 최근 W봉(10분봉) 안에 켜진 조건 (1 = 마지막 봉만)


def fetch_minutes_range(market, unit, total):
    out, to = {}, None
    while len(out) < total:
        p = {"market": market, "count": 200}
        if to:
            p["to"] = to
        page = net.get_json(f"{upbit.BASE}/candles/minutes/{unit}", p)
        if not page:
            break
        for c in page:
            out[c["candle_date_time_utc"]] = c
        to = page[-1]["candle_date_time_utc"]
        if len(page) < 200:
            break
        time.sleep(0.11)
    bars = []
    for k in sorted(out):
        c = out[k]
        t = datetime.fromisoformat(k).replace(tzinfo=timezone.utc)
        bars.append(dict(t=int(t.timestamp()), d=t.date(), o=c["opening_price"], h=c["high_price"], l=c["low_price"], c=c["trade_price"],
                         v=c["candle_acc_trade_volume"], val=c.get("candle_acc_trade_price") or 0))
    return bars


def universe(n=40, n_move=15):
    """거래대금 상위 n + 그 밖에서 오늘 등락 폭 상위 n_move (24시간 거래대금 10억↑) — 봇 후보와 같은 기준."""
    tk = upbit.fetch_all_tickers() or []
    tk = [t for t in tk if t["market"].startswith("KRW-") and t["market"].split("-")[1] not in STABLE]
    tk.sort(key=lambda t: -(t.get("acc_trade_price_24h") or 0))
    mv = sorted([t for t in tk[n:] if (t.get("acc_trade_price_24h") or 0) >= 1e9], key=lambda t: -abs(t.get("signed_change_rate") or 0))
    return [t["market"] for t in tk[:n]] + [t["market"] for t in mv[:n_move]]


def cached(path, fn):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f, object_hook=_dec)
    v = fn()
    with open(path, "w") as f:
        json.dump(v, f, default=str)
    return v


def _dec(o):
    for k in ("t", "d"):
        if k in o and isinstance(o[k], str) and len(o[k]) == 10:
            o[k] = date.fromisoformat(o[k])
    return o


def pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def rate(xs):
    return round(100 * sum(xs) / len(xs), 1) if xs else None


def avg(xs):
    return round(sum(xs) / len(xs), 2) if xs else None


def spearman(x, y):
    n = len(x)
    if n < 30:
        return None

    def rk(a):
        o = sorted(range(n), key=lambda i: a[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and a[o[j + 1]] == a[o[i]]:
                j += 1
            for k in range(i, j + 1):
                r[o[k]] = (i + j) / 2
            i = j + 1
        return r
    rx, ry = rk(x), rk(y)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return round(num / den, 3) if den else None


# ───────────────────────── 장기
def long_rows(data, btc):
    """코인-날짜별 행: 조건 플래그(발생일 기준), 활성(최근 3일) 플래그, 14일·30일 뒤 수익률."""
    rows = []
    for m, (d, h4) in data.items():
        if len(d) < 200:
            continue
        F = FT.daily_flags(d, h4, btc)
        codes = list(F)
        for i in range(130, len(d)):
            on = {k: F[k][i] and not F[k][i - 1] for k in codes}             # 발생(onset)
            act = {k: any(F[k][max(0, i - W_LONG + 1):i + 1]) for k in codes}
            actw = {W: {k: any(F[k][max(0, i - W + 1):i + 1]) for k in codes} for W in WINS_LONG}   # 평가 기간(최근 W일) 실험
            f14 = pct(d[i + H_LONG]["c"], d[i]["c"]) if i + H_LONG < len(d) else None
            f30 = pct(d[i + 30]["c"], d[i]["c"]) if i + 30 < len(d) else None
            rows.append(dict(m=m, i=i, t=d[i]["t"], c=d[i]["c"], on=on, act=act, actw=actw, f14=f14, f30=f30))
    # 같은 날 전체 평균 대비 초과 수익
    by = {}
    for r in rows:
        if r["f14"] is not None:
            by.setdefault(r["t"], []).append(r["f14"])
    mk = {t: sum(v) / len(v) for t, v in by.items()}
    for r in rows:
        r["x14"] = None if r["f14"] is None else r["f14"] - mk[r["t"]]
    return rows


def cond_stats(rows, codes, side, key="on"):
    base = [r for r in rows if r["f14"] is not None]
    bh = rate([r["f14"] > 0 for r in base])
    bx = rate([(r["x14"] > 0) if side == "BUY" else (r["x14"] < 0) for r in base])
    out = {"_base": dict(n=len(base), hit=bh if side == "BUY" else rate([r["f14"] < 0 for r in base]), hit_x=bx)}
    for k in codes:
        ev = [r for r in base if r[key][k]]
        if side == "BUY":
            hit = rate([r["f14"] > 0 for r in ev])
            xh = rate([r["x14"] > 0 for r in ev])
        else:
            hit = rate([r["f14"] < 0 for r in ev])
            xh = rate([r["x14"] < 0 for r in ev])
        out[k] = dict(n=len(ev), hit=hit, hit_x=xh, avg=avg([r["f14"] for r in ev]), avg_x=avg([r["x14"] for r in ev]),
                      f30=avg([r["f30"] for r in ev if r["f30"] is not None]))
    return out, bh


def edge(st, side):
    """조건 강도(0~100): 초과수익 기준 적중률이 50%보다 얼마나 높은가 + 평균 초과수익. 표본이 적으면 0 쪽으로 줄임."""
    s = {}
    bx = st["_base"]["hit_x"]
    for k, x in st.items():
        if k == "_base":
            continue
        if not x["n"] or x["hit_x"] is None:
            s[k] = 0.0
            continue
        e = (x["hit_x"] - bx) + 2 * (x["avg_x"] if side == "BUY" else -x["avg_x"])
        s[k] = round(max(0.0, e) * min(1.0, x["n"] / 40), 1)
    return s


def score_eval(rows, train_rows, fn, label):
    sc_tr = [fn(r) for r in train_rows]
    pos = sorted(x for x in sc_tr if x > 0)
    res = dict(method=label, spearman=spearman([fn(r) for r in rows if r["x14"] is not None], [r["x14"] for r in rows if r["x14"] is not None]))
    for q in (0.8, 0.9, 0.95):
        if not pos:
            break
        th = pos[int(q * (len(pos) - 1))]
        sel = [r for r in rows if r["f14"] is not None and fn(r) >= th]
        res[f"top{int(round((1 - q) * 100))}"] = dict(th=round(th, 1), n=len(sel), hit=rate([r["f14"] > 0 for r in sel]),
                                                      hit_x=rate([r["x14"] > 0 for r in sel]), avg=avg([r["f14"] for r in sel]), avg_x=avg([r["x14"] for r in sel]))
    return res


def long_sim(rows_by_coin, bscore, sscore, tb, ts, stop=20.0, max_days=120, tranche_gap=3, dip=5.0, trail=None, mkt=None):
    """분할 매집: 매수점수 ≥ tb 이고 매수 ≥ 매도면 1/3씩(최대 3번, 3일 간격 + 직전 매수가보다 5%↓ 이거나 새 매수 신호).
    청산: 매도점수 ≥ ts 이고 매도 ≥ 매수 / 평균가 대비 −stop% / max_days. 거래별 수익률(%, 비용 포함)."""
    trades = []
    for m, rs in rows_by_coin.items():
        pos = None
        for r in rs:
            b, s, p = bscore(r), sscore(r), r["c"]
            if pos:
                avgp = pos["cost"] / pos["qty"]
                g = pct(p, avgp)
                held = (r["t"] - pos["t0"]).days
                pos["pk"] = max(pos.get("pk", p), p)
                tr_hit = trail is not None and g > 0 and p <= pos["pk"] * (1 - trail / 100)
                if (ts is not None and s >= ts and s >= b) or g <= -stop or held >= max_days or tr_hit:
                    trades.append(dict(m=m, t0=str(pos["t0"]), t1=str(r["t"]), ret=round(g - COST, 2), n=pos["n"], why="sell" if not tr_hit and g > -stop else "stop" if g <= -stop else "trail"))
                    pos = None
                    continue
                if pos["n"] < 3 and b >= tb and b >= s and (r["t"] - pos["tl"]).days >= tranche_gap and (p <= pos["pl"] * (1 - dip / 100) or b >= tb + 10):
                    pos.update(qty=pos["qty"] + 1 / p, cost=pos["cost"] + 1, n=pos["n"] + 1, tl=r["t"], pl=p)
            elif b >= tb and b >= s and (mkt is None or mkt.get(r["t"], False)):
                pos = dict(qty=1 / p, cost=1.0, n=1, t0=r["t"], tl=r["t"], pl=p, pk=p)
    rets = [t["ret"] for t in trades]
    return dict(n=len(trades), win=rate([x > 0 for x in rets]), avg=avg(rets), med=round(stt.median(rets), 2) if rets else None,
                total=round(sum(rets), 1), avg_win=avg([x for x in rets if x > 0]), avg_loss=avg([x for x in rets if x <= 0]))


# ───────────────────────── 단기 (10분봉)
def short_rows(data10, dscore=None, dsell=None, bar_min=10, since=None):
    """dscore: {market: {date: 전날까지 마감된 일봉 기준 장기 매수점수}} — 10분봉 신호를 일봉 추세로 거르는 실험용.
    bar_min: 봉 길이(10 또는 5). 수익 기간은 분 단위로 같게(30분·60분·2시간·4시간). since: 이 시각(epoch) 이후 봉만."""
    k = 10 // bar_min
    day = 144 * k
    rows = []
    bb = data10.get("KRW-BTC") or []                 # BTC 24시간 등락 (시장 국면 필터 검증용)
    btc24 = {bb[j]["t"]: pct(bb[j]["c"], bb[j - day]["c"]) for j in range(day, len(bb))}
    be20 = ind.ema([x["c"] for x in bb], 20) if bb else []
    btcup = {bb[j]["t"]: be20[j] > be20[j - 1] for j in range(1, len(bb)) if be20[j] is not None and be20[j - 1] is not None}
    be60 = ind.ema([x["c"] for x in bb], 60) if bb else []
    btctr = {bb[j]["t"]: (1 if be20[j] > be60[j] else -1) for j in range(len(bb)) if be60[j] is not None}
    btc1h = {bb[j]["t"]: pct(bb[j]["c"], bb[j - 6 * k]["c"]) for j in range(6 * k, len(bb))}
    for m, b in data10.items():
        if len(b) < 300:
            continue
        ds = (dscore or {}).get(m, {})
        dss = (dsell or {}).get(m, {})
        F = FT.m10_flags(b, day_bars=day, bar_min=bar_min)
        LK = FT.short_lock(b)
        AT = ind.atr([x["h"] for x in b], [x["l"] for x in b], [x["c"] for x in b])
        codes = list(F)
        n = len(b)
        for i in range(day + 6, n - 24 * k):
            if b[i]["val"] < 5e6 / k or (since and b[i]["t"] < since):   # 10분 거래대금 500만 원 미만 제외
                continue
            r24h = pct(b[i]["c"], b[i - day]["c"])
            lo24 = min(x["l"] for x in b[i - day:i + 1])
            v24 = (max(x["h"] for x in b[i - day:i + 1]) / lo24 - 1) * 100 if lo24 else 0       # 24시간 변동폭(%)
            hot = 1 if r24h >= 8 else -1 if r24h <= -8 else 0      # 24시간 ±8% = 방향성 큰 장
            fl = {d: sum(1 << j for j, k in enumerate(codes) if F[k][d][i]) for d in (1, -1)}
            fw = {w: {d: sum(1 << j for j, k in enumerate(codes) if any(F[k][d][i - w + 1:i + 1])) for d in (1, -1)} for w in WINS_SHORT}
            on = {d: sum(1 << j for j, k in enumerate(codes) if F[k][d][i] and not F[k][d][i - 1]) for d in (1, -1)}
            rows.append(dict(m=m, i=i, t=b[i]["t"], c=b[i]["c"], fl=fl, fw=fw, on=on, r3=pct(b[i + 3 * k]["c"], b[i]["c"]), r6=pct(b[i + 6 * k]["c"], b[i]["c"]),
                             r12=pct(b[i + 12 * k]["c"], b[i]["c"]), r24=pct(b[i + 24 * k]["c"], b[i]["c"]), hot=hot, split=i / n, v24=v24,
                             dl=ds.get(b[i]["d"] - timedelta(days=1), 0), dsl=dss.get(b[i]["d"] - timedelta(days=1), 0),
                             lk=LK[i], btc=btc24.get(b[i]["t"]), bup=btcup.get(b[i]["t"]), btr=btctr.get(b[i]["t"]), b1h=btc1h.get(b[i]["t"]),
                             r2h=pct(b[i]["c"], b[i - 12 * k]["c"]), atr=(AT[i] / b[i]["c"] * 100) if AT[i] and b[i]["c"] else None))
    return rows


MCODES = [k for k, x in FT.COND.items() if x[0] == "short"]


def bits(mask):
    return {k: bool(mask >> j & 1) for j, k in enumerate(MCODES)}


def short_cond_stats(rows, codes, regime=None):
    """regime: None=전체, 'with'=24시간 같은 방향 ±8% 장, 'calm'=그 외"""
    out = {}
    for d in (1, -1):
        rs = rows if regime is None else [r for r in rows if (r["hot"] == d) == (regime == "with")]
        base = rate([d * r["r6"] > COST for r in rs])
        for k in codes:
            j = codes.index(k)
            ev = [r for r in rs if r["on"][d] >> j & 1]
            out[f"{k}|{d}"] = dict(n=len(ev), hit=rate([d * r["r6"] > COST for r in ev]), dir=rate([d * r["r6"] > 0 for r in ev]),
                                   avg=avg([d * r["r6"] for r in ev]), r3=avg([d * r["r3"] for r in ev]), r12=avg([d * r["r12"] for r in ev]),
                                   r24=avg([d * r["r24"] for r in ev]), base=base, base_avg=avg([d * r["r6"] for r in rs]))
    return out


def short_eval(rows, train, fn, label):
    """fn(r) -> (up, down). 신호 방향 = 큰 쪽, 세기 = 큰 쪽 점수."""
    def sig(r):
        u, dn = fn(r)
        return (u, 1) if u >= dn else (dn, -1)
    pos = sorted(s for s, _ in map(sig, train) if s > 0)
    res = dict(method=label)
    for q in (0.9, 0.95, 0.98):
        if not pos:
            break
        th = pos[int(q * (len(pos) - 1))]
        sel = [(r, d) for r in rows for s, d in [sig(r)] if s >= th]
        res[f"top{int(round((1 - q) * 100))}"] = dict(th=round(th, 1), n=len(sel), dir=rate([d * r["r6"] > 0 for r, d in sel]),
                                                      hit=rate([d * r["r6"] > COST for r, d in sel]), avg=avg([d * r["r6"] for r, d in sel]))
    return res


def short_sim(rows, fn, th, gap, tp=3.0, sl=2.0, bars=6, allow_short=True, cooldown=6, hot_only=False, trail=None, bars_data=None, dl_min=None, long_only=False, short_only=False, ds_min=None, be=None,
              be_lock=None, trail_at=None, early=None, early_min=None, sl_atr=None):
    """다음 봉부터 고가·저가로 익절/손절(·추적) 확인, 아니면 bars 봉 뒤 종가 청산. 같은 코인은 cooldown 봉 동안 재진입 안 함.
    hot_only: 24시간 같은 방향 ±8% 장에서만 진입."""
    trades, last = [], {}
    for r in rows:
        u, dn = fn(r)
        d = 1 if u >= dn else -1
        s, o = (u, dn) if d > 0 else (dn, u)
        if s < th or s - o < gap or (d < 0 and not allow_short) or (hot_only and r["hot"] != d):
            continue
        if ds_min is not None and d < 0 and r["dsl"] < ds_min:
            continue
        if (short_only and d > 0) or (long_only and d < 0) or (dl_min is not None and d > 0 and r["dl"] < dl_min):
            continue
        if r["i"] - last.get(r["m"], -999) < cooldown:
            continue
        last[r["m"]] = r["i"]
        e = r["c"]
        ret, best = None, 0.0
        bl = BE_LOCK if be_lock is None else be_lock
        if sl_atr:                                             # ATR 기준 손절: 진입 때 10분봉 ATR% × 배수, 범위 제한
            sl = min(max(sl_atr[0] * (r.get("atr") or 0), sl_atr[1]), sl_atr[2])
        for kb, x in enumerate(bars_data[r["m"]][r["i"] + 1:r["i"] + 1 + bars], 1):
            hh, ll, cc = x["h"], x["l"], x["c"]
            fav, adv = (pct(hh, e), pct(ll, e)) if d > 0 else (-pct(ll, e), -pct(hh, e))
            if adv <= -sl:
                ret = -sl
                break
            if be and best >= be and adv <= bl:                   # 본전 방어: 앞선 봉에서 +be% 닿았으면 손절선 = 진입가 +be_lock%
                ret = bl
                break
            if tp and fav >= tp:
                ret = tp
                break
            best = max(best, fav)
            ret = d * pct(cc, e)
            if trail and best >= (trail_at or trail) and ret <= best - trail:
                break
            if early and kb == early and best < early_min:          # 조기 정리: early 봉 안에 최고 수익이 early_min% 못 감
                break
        trades.append(ret - COST)
    return dict(n=len(trades), win=rate([x > 0 for x in trades]), avg=avg(trades), total=round(sum(trades), 1) if trades else 0)


def short_sim_x(rows, fn, bars_data, ema20, sl=2.0, tp1=3.0, trail=1.5, max_bars=72, dl_min=None, long_only=False, short_only=False, cooldown=4):
    """엑셀 v2 청산: 손절 −2% · +3% 에서 절반 익절 · 그 뒤 최고점 대비 −1.5% 잔량 청산 · 10분봉 종가가 EMA20 이탈 시 청산 · 청산 후 40분 재진입 금지."""
    trades, last = [], {}
    for r in rows:
        u, dn = fn(r)
        d = 1 if u >= dn else -1
        s_ = u if d > 0 else dn
        if s_ <= 0 or (long_only and d < 0) or (short_only and d > 0):
            continue
        if dl_min is not None and d > 0 and r["dl"] < dl_min:
            continue
        if r["i"] < last.get(r["m"], -999):
            continue
        e, bars, em = r["c"], bars_data[r["m"]], ema20[r["m"]]
        half, best, ret, j = 0.0, 0.0, None, r["i"]
        for j in range(r["i"] + 1, min(len(bars), r["i"] + 1 + max_bars)):
            x = bars[j]
            fav, adv = (pct(x["h"], e), pct(x["l"], e)) if d > 0 else (-pct(x["l"], e), -pct(x["h"], e))
            if adv <= -sl:
                ret = (half + (1 - (0.5 if half else 0)) * -sl) if not half else 0.5 * tp1 + 0.5 * -sl
                break
            if not half and fav >= tp1:
                half = 0.5 * tp1
            best = max(best, fav)
            cl = d * pct(x["c"], e)
            if half and cl <= best - trail:
                ret = 0.5 * tp1 + 0.5 * max(cl, best - trail)
                break
            if em[j] is not None and d * (x["c"] - em[j]) < 0:
                ret = (0.5 * tp1 + 0.5 * cl) if half else cl
                break
        if ret is None:
            cl = d * pct(bars[j]["c"], e)
            ret = (0.5 * tp1 + 0.5 * cl) if half else cl
        trades.append(ret - COST)
        last[r["m"]] = j + cooldown
    return dict(n=len(trades), win=rate([x > 0 for x in trades]), avg=avg(trades), total=round(sum(trades), 1) if trades else 0)


def short_sim_mr(rows, fn, bars_data, ema20, sl=3.0, max_bars=12, tp=None, dl_min=None, v24_min=None, cooldown=3):
    """되돌림 청산: 가격이 EMA20(평균선)으로 돌아오면 청산 · 손절 sl% · 최대 max_bars 봉 · (tp% 도달 시 익절)."""
    trades, last, days = [], {}, set()
    for r in rows:
        u, dn = fn(r)
        if u <= 0 and dn <= 0:
            continue
        d = 1 if u >= dn else -1
        if dl_min is not None and d > 0 and r["dl"] < dl_min:
            continue
        if v24_min is not None and r["v24"] < v24_min:
            continue
        if r["i"] < last.get(r["m"], -999):
            continue
        e, bars, em = r["c"], bars_data[r["m"]], ema20[r["m"]]
        ret, j = None, r["i"]
        for j in range(r["i"] + 1, min(len(bars), r["i"] + 1 + max_bars)):
            x = bars[j]
            fav, adv = (pct(x["h"], e), pct(x["l"], e)) if d > 0 else (-pct(x["l"], e), -pct(x["h"], e))
            if adv <= -sl:
                ret = -sl
                break
            if tp and fav >= tp:
                ret = tp
                break
            if em[j] is not None and d * (x["c"] - em[j]) >= 0:
                ret = d * pct(x["c"], e)
                break
        if ret is None:
            ret = d * pct(bars[j]["c"], e)
        trades.append(ret - COST)
        days.add(r["t"] // 86400)
        last[r["m"]] = j + cooldown
    return dict(n=len(trades), win=rate([x > 0 for x in trades]), avg=avg(trades), total=round(sum(trades), 1) if trades else 0)


# 단기 셋업 필터 (strategy.FLT 와 이름이 같아야 봇이 씀). lock = 숏 차단 필터, btc = BTC 24시간 등락이 같은 방향, trend = 10분봉 정배열(역배열)+거래대금 100억↑
SETUP_FILTERS = (("전체", {}), ("24h 변동폭 10%↑", {"v24_min": 10}), ("일봉 15↑", {"dl_min": 15}),
                 ("숏 차단 필터", {"lock": True}), ("BTC 같은 방향", {"btc": True}), ("정배열·유동성", {"trend": True}),
                 ("숏 차단+BTC", {"lock": True, "btc": True}), ("일봉 15↑+BTC", {"dl_min": 15, "btc": True}),
                 ("BTC 레짐", {"regime": True}), ("정배열·유동성+BTC 레짐", {"trend": True, "regime": True}))
BE_LOCK = 0.2                                   # 본전 방어 손절선 (진입가 대비 +0.2%, 수수료 본전)
REGIME = dict(long_min=-2.0, short_max=2.0)     # BTC 레짐: 롱 = BTC 24h −2%↑ 또는 EMA20 상승 / 숏 = BTC 24h +2%↓
SL_ATR = (3.0, 3.0, 10.0)                       # ATR 기준 손절: (10분봉 ATR% 배수, 최소 %, 최대 %) — strategy.EXITS["trend_atr"] 와 같음
BTC_1H = 1.5                                    # 공통: BTC 1시간 등락이 진입 반대 방향으로 1.5% 넘으면 보류
VOL_BAND = (10.0, 70.0)                         # 공통: 24시간 변동폭 이 범위 밖은 진입 안 함


def regime_ok(d, b24, bup):
    """BTC 레짐 필터 (paper 와 같은 규칙)."""
    if b24 is None:
        return False
    return (b24 >= REGIME["long_min"] or bool(bup)) if d > 0 else b24 <= REGIME["short_max"]


def setup_keep(r, d, kw):
    """셋업 필터 통과 여부 (paper.setup_row 의 실시간 판정과 같은 규칙)."""
    if kw.get("v24_min") and r["v24"] < kw["v24_min"]:
        return False
    if kw.get("lock") and d < 0 and r.get("lk"):
        return False
    if d < 0 and (r.get("btc") or 0) > REGIME["short_max"] and r.get("bup"):     # 공통: BTC 강세(24h +2% 초과 + EMA20 상승) 중 새 숏 금지
        return False
    if r.get("b1h") is not None and d * r["b1h"] < -BTC_1H:                       # 공통: BTC 1시간 ±1.5% 넘게 반대로 급변 중이면 보류
        return False
    if not (VOL_BAND[0] <= r["v24"] <= VOL_BAND[1]):                               # 공통: 24시간 변동폭 10~70% 코인만 (로직표 12-16 비중표 0% 구간)
        return False
    if kw.get("dl_max") is not None and (r.get("dl") or 0) > kw["dl_max"]:              # 일봉 매수점수 상한 (강세 코인 숏 금지)
        return False
    if kw.get("v24_max") and r["v24"] > kw["v24_max"]:
        return False
    if kw.get("r2h_max") is not None and (r.get("r2h") or 0) > kw["r2h_max"]:
        return False
    if kw.get("b24_min") is not None and (r.get("btc") is None or r["btc"] < kw["b24_min"]):
        return False
    if kw.get("b24_max") is not None and (r.get("btc") is None or r["btc"] > kw["b24_max"]):
        return False
    if kw.get("btr") and r.get("btr") != kw["btr"]:
        return False
    if kw.get("btc") and (r.get("btc") is None or d * r["btc"] < 0):
        return False
    if kw.get("regime") and not regime_ok(d, r.get("btc"), r.get("bup")):
        return False
    if kw.get("trend") and not (r["fl"][d] >> MCODES.index("X_TREND") & 1):
        return False
    return True


# ───────────────────────── 실행
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="research")
    ap.add_argument("--cache", default="/tmp/rcache")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--days", type=int, default=1100)
    ap.add_argument("--n10", type=int, default=30)
    ap.add_argument("--days10", type=int, default=60)
    ap.add_argument("--tf5", type=int, default=1)
    ap.add_argument("--n5", type=int, default=30)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    os.makedirs(a.cache, exist_ok=True)
    t0 = time.time()
    uni = cached(f"{a.cache}/uni.json", lambda: universe(a.n))
    for m in ("KRW-KAT", "KRW-TRUST", "KRW-ZETA", "KRW-AXIS", "KRW-IOTX", "KRW-MPLX"):
        if m not in uni:
            uni.append(m)
    today = datetime.now(timezone.utc).date()
    data = {}
    for m in uni:
        d = cached(f"{a.cache}/d_{m}.json", lambda: upbit.closed_only(upbit.fetch_daily(m, a.days), today))
        h4 = cached(f"{a.cache}/h4_{m}.json", lambda: fetch_minutes_range(m, 240, a.days * 6))
        data[m] = (d, h4)
    btc = data["KRW-BTC"][0] if "KRW-BTC" in data else upbit.closed_only(upbit.fetch_daily("KRW-BTC", a.days), today)
    data10 = {}
    for m in list(dict.fromkeys(["KRW-BTC"] + uni[:a.n10] + uni[a.n:] + ["KRW-KAT", "KRW-TRUST", "KRW-ZETA", "KRW-AXIS", "KRW-MPLX"])):
        data10[m] = cached(f"{a.cache}/m10_{a.days10}_{m}.json", lambda: fetch_minutes_range(m, 10, a.days10 * 144))
    fetch_s = round(time.time() - t0)

    # ── 장기
    rows = long_rows(data, btc)
    dates = sorted({r["t"] for r in rows})
    cut = dates[int(0.65 * len(dates))]
    tr, te = [r for r in rows if r["t"] < cut], [r for r in rows if r["t"] >= cut]
    bcodes = [k for k, x in FT.COND.items() if x[0] == "long" and x[1] == "BUY"]
    scodes = [k for k, x in FT.COND.items() if x[0] == "long" and x[1] == "SELL"]
    groups = {k: x[2] for k, x in FT.COND.items()}
    xw = {k: x[5] for k, x in FT.COND.items()}
    st_b_tr, base_tr = cond_stats(tr, bcodes, "BUY")
    st_s_tr, _ = cond_stats(tr, scodes, "SELL")
    st_b_all, base_all = cond_stats(rows, bcodes, "BUY")
    st_s_all, _ = cond_stats(rows, scodes, "SELL")
    st_b_te, base_te = cond_stats(te, bcodes, "BUY")
    st_s_te, _ = cond_stats(te, scodes, "SELL")
    eb, es = edge(st_b_tr, "BUY"), edge(st_s_tr, "SELL")
    mx = max(list(eb.values()) + [1])
    emp_b = {k: round(v / mx * 20, 1) for k, v in eb.items()}            # 합산용 배점 (최대 20점)
    mxs = max(list(es.values()) + [1])
    emp_s = {k: round(v / mxs * 20, 1) for k, v in es.items()}

    def S(w, codes, how):
        if how == "add":
            return lambda r: FT.additive({k: r["act"][k] for k in codes}, w)
        return lambda r: FT.prob_or({k: r["act"][k] for k in codes}, w, groups)
    methods = {
        "합산·경험배점": (S(emp_b, bcodes, "add"), S(emp_s, scodes, "add")),
        "현재방식·경험배점": (S(emp_b, bcodes, "or"), S(emp_s, scodes, "or")),
        "합산·엑셀배점": (S(xw, bcodes, "add"), S(xw, scodes, "add")),
        "현재방식·엑셀배점": (S(xw, bcodes, "or"), S(xw, scodes, "or")),
    }
    cmp_long = {}
    for k, (fb, fs) in methods.items():
        cmp_long[k] = dict(buy=score_eval(te, tr, fb, k), sell=score_eval(te, tr, lambda r, fs=fs: fs(r), k),
                           net=score_eval(te, tr, lambda r, fb=fb, fs=fs: fb(r) - fs(r), k))
    by_coin = {}
    for r in te:
        by_coin.setdefault(r["m"], []).append(r)
    sims = {}
    for k, (fb, fs) in methods.items():
        for tb in (10, 20, 30):
            for ts in (20, 30, None):
                for trail in (None, 15, 25):
                    if ts is None and trail is None:
                        continue
                    sims[f"{k}|매수{tb}|매도{ts or '-'}|추적{trail or '-'}"] = long_sim(by_coin, fb, fs, tb, ts, trail=trail)
    bh = avg([pct(rs[-1]["c"], rs[0]["c"]) for rs in by_coin.values() if rs])
    # ── 평가 기간 비교 (장기): 그날만(1일) vs 최근 3·5·7일 안에 켜진 조건
    win_long = {}
    for W in WINS_LONG:
        fb = (lambda W: lambda r: FT.additive({k: r["actw"][W][k] for k in bcodes}, emp_b))(W)
        fs = (lambda W: lambda r: FT.additive({k: r["actw"][W][k] for k in scodes}, emp_s))(W)
        for tb in (20, 30, 40):
            for ts in (20, 30):
                win_long[f"{W}|{tb}|{ts}"] = long_sim(by_coin, fb, fs, tb, ts, trail=15)
    from . import indicators as ind
    bcl = [x["c"] for x in btc]
    be = ind.ema(bcl, 50)
    mkt = {x["t"]: (be[j] is not None and x["c"] > be[j]) for j, x in enumerate(btc)}     # BTC 가 50일 EMA 위
    for k in ("합산·경험배점", "현재방식·경험배점"):
        fb, fs = methods[k]
        for tb in (20, 30):
            for trail in (None, 15):
                sims[f"{k}|매수{tb}|매도20|추적{trail or '-'}|BTC 50일선 위에서만"] = long_sim(by_coin, fb, fs, tb, 20, trail=trail, mkt=mkt)

    # ── 단기
    dscore, dsell = {}, {}
    for m in data10:
        if m in data:
            d, h4 = data[m]
            F = FT.daily_flags(d, h4, btc)
            dscore[m] = {d[i]["t"]: FT.additive({k: any(F[k][max(0, i - W_LONG + 1):i + 1]) for k in bcodes}, emp_b) for i in range(len(d))}
            dsell[m] = {d[i]["t"]: FT.additive({k: any(F[k][max(0, i - W_LONG + 1):i + 1]) for k in scodes}, emp_s) for i in range(len(d))}
    srows = short_rows(data10, dscore, dsell)
    scut = 0.6
    s_tr, s_te = [r for r in srows if r["split"] < scut], [r for r in srows if r["split"] >= scut]
    mcodes = MCODES
    sst_tr = short_cond_stats(s_tr, mcodes)
    sst_all = short_cond_stats(srows, mcodes)
    sst_te = short_cond_stats(s_te, mcodes)
    sst_hot = short_cond_stats(srows, mcodes, "with")
    sst_calm = short_cond_stats(srows, mcodes, "calm")
    em = {}
    for d in (1, -1):
        for k in mcodes:
            x = sst_tr[f"{k}|{d}"]
            e = 0.0 if not x["n"] or x["hit"] is None else max(0.0, (x["hit"] - x["base"]) + 5 * ((x["avg"] or 0) - (x["base_avg"] or 0)))
            em[(k, d)] = e * min(1.0, x["n"] / 60)
    mxm = max(list(em.values()) + [1])
    emp_m = {d: {k: round(em[(k, d)] / mxm * 20, 1) for k in mcodes} for d in (1, -1)}
    xm = {k: FT.COND[k][5] for k in mcodes}
    sgroups = {k: FT.COND[k][2] for k in mcodes}

    def M(w, how):
        ww = (lambda d: w[d]) if 1 in w else (lambda d: w)
        if how == "add":
            return lambda fl: tuple(FT.additive(bits(fl[d]), ww(d)) for d in (1, -1))
        return lambda fl: tuple(FT.prob_or(bits(fl[d]), ww(d), sgroups) for d in (1, -1))
    raw = {"합산·경험배점": M(emp_m, "add"), "현재방식·경험배점": M(emp_m, "or"), "합산·엑셀배점": M(xm, "add"), "현재방식·엑셀배점": M(xm, "or")}
    for r in srows:
        r["sc"] = {k: f(r["fl"]) for k, f in raw.items()}
    smethods = {k: (lambda r, k=k: r["sc"][k]) for k in raw}
    cmp_short = {k: short_eval(s_te, s_tr, fn, k) for k, fn in smethods.items()}
    # 일봉 추세 필터 실험: 전날 장기 매수점수 ≥ T 인 코인의 10분봉 상방 조건
    dfilter = {}
    for T in (0, 8, 15, 25):
        sub = [r for r in srows if r["dl"] >= T] if T else srows
        st = short_cond_stats(sub, mcodes)
        dfilter[str(T)] = {k: v for k, v in st.items() if k.endswith("|1")}
        dfilter[str(T)]["_n"] = len(sub)
    lsims = {}
    for T in (8, 15, 25):
        for k in ("합산·엑셀배점",):
            fn = smethods[k]
            for th in (40, 55, 65):
                for tp, sl, bars, trail in ((None, 3, 24, 3), (None, 4, 36, 4), (None, 5, 72, 5)):
                    lsims[f"일봉점수≥{T}|{k} {th}점↑|손절{sl}/추적{trail}/{bars * 10}분"] = short_sim(s_te, fn, th, 0, tp, sl, bars, trail=trail, bars_data=data10, dl_min=T, long_only=True)
    jp = MCODES.index("M_PULLBACK")
    xm_fn = raw["합산·엑셀배점"]
    for T in (10, 15, 20):
        for nm_, f in (("눌림목", lambda r: (100 if r["fl"][1] >> jp & 1 else 0, 0)),
                       ("눌림목 또는 엑셀≥55", lambda r: (100 if (r["fl"][1] >> jp & 1) or r["sc"]["합산·엑셀배점"][0] >= 55 else 0, 0))):
            for sl, trail, bars in ((4, 4, 36), (5, 5, 72), (5, 5, 144)):
                lsims[f"[채택후보] 일봉점수≥{T} & {nm_}|손절{sl}/추적{trail}/{bars * 10}분"] = short_sim(s_te, f, 50, 0, None, sl, bars, trail=trail, bars_data=data10, dl_min=T, long_only=True)
    for th in (9, 17.6):
        for sl, trail, bars in ((3, 3, 24), (4, 4, 36), (5, 5, 72)):
            lsims[f"[숏] 경험배점 하방 ≥{th}|손절{sl}/추적{trail}/{bars * 10}분"] = short_sim(s_te, smethods["합산·경험배점"], th, 0, None, sl, bars, trail=trail, bars_data=data10, short_only=True)
    dfs = {}
    for T in (0, 10, 20, 30, 40):
        sub = [r for r in srows if r["dsl"] >= T] if T else srows
        st = short_cond_stats(sub, mcodes)
        dfs[str(T)] = {k: v for k, v in st.items() if k.endswith("|-1")}
        dfs[str(T)]["_n"] = len(sub)
    for T in (10, 20, 30):
        for nm_, f in (("하방 눌림목", lambda r: (0, 100 if r["fl"][-1] >> jp & 1 else 0)),
                       ("하방 눌림목 또는 엑셀하방≥55", lambda r: (0, 100 if (r["fl"][-1] >> jp & 1) or r["sc"]["합산·엑셀배점"][1] >= 55 else 0)),
                       ("엑셀하방≥55", lambda r: (0, 100 if r["sc"]["합산·엑셀배점"][1] >= 55 else 0))):
            for sl, trail, bars in ((4, 4, 36), (5, 5, 72)):
                lsims[f"[숏후보] 일봉매도≥{T} & {nm_}|손절{sl}/추적{trail}/{bars * 10}분"] = short_sim(s_te, f, 50, 0, None, sl, bars, trail=trail, bars_data=data10, short_only=True, ds_min=T)
    for T in (8, 15, 25):
        lsims[f"일봉점수≥{T}|10분 조건 없이 매 6시간 진입 비교|손절5/추적5/720분"] = short_sim(s_te, lambda r: (100, 0), 0, 0, None, 5, 72, trail=5, bars_data=data10, dl_min=T, long_only=True, cooldown=36)
    ssims = {}
    for k, fn in smethods.items():
        sc_tr = sorted(max(fn(r)) for r in s_tr)
        for q in (0.95, 0.98, 0.99):
            th = sc_tr[int(q * (len(sc_tr) - 1))] if sc_tr else 999
            for hot in (False, True):
                for tp, sl, bars, trail in ((3, 2, 6, None), (5, 3, 12, None), (None, 3, 24, 3), (None, 4, 36, 4)):
                    ssims[f"{k}|상위{round((1 - q) * 100)}%({th:.0f}점)|{'큰장만' if hot else '전체'}|익절{tp or '-'}/손절{sl}/추적{trail or '-'}/{bars * 10}분"] = \
                        short_sim(s_te, fn, th, 0, tp, sl, bars, hot_only=hot, trail=trail, bars_data=data10)

    # ── 평가 기간 비교 (단기): 마지막 봉만 vs 최근 2·3·6봉(20·30·60분) 안에 켜진 조건
    win_short = {}
    em_dn = emp_m[-1]
    for w in WINS_SHORT:
        fu = (lambda w: lambda r: (100 if r["fw"][w][1] >> jp & 1 else 0, 0))(w)
        fd = (lambda w: lambda r: (0, FT.additive(bits(r["fw"][w][-1]), em_dn)))(w)
        for T in (15, 25):
            win_short[f"롱|{w}|{T}"] = short_sim(s_te, fu, 50, 0, None, 5, 72, trail=5, bars_data=data10, dl_min=T, long_only=True)
        win_short[f"숏|{w}"] = short_sim(s_te, fd, 9, 0, None, 5, 72, trail=5, bars_data=data10, short_only=True)

    # ── 엑셀 로직표 v2 융합 실험: 6개 조건 패키지(80점↑) / 현재 전략 / 둘 중 하나, 청산 방식 2가지
    from . import indicators as ind
    ema20 = {m: ind.ema([x["c"] for x in b], 20) for m, b in data10.items()}
    XC = [k for k in MCODES if k.startswith("X_")]
    xw_ = {k: FT.COND[k][5] for k in XC}
    pkg = lambda r, d: FT.additive({k: v for k, v in bits(r["fl"][d]).items() if k in XC}, xw_)  # noqa: E731
    pb = lambda r: bool(r["fw"][3][1] >> jp & 1)  # noqa: E731
    dn_cur = lambda r: FT.additive(bits(r["fw"][6][-1]), emp_m[-1])  # noqa: E731
    entries_up = {"엑셀 패키지 80↑": lambda r: (100 if pkg(r, 1) >= 80 else 0, 0),
                  "현재(눌림 뒤 재출발)": lambda r: (100 if pb(r) else 0, 0),
                  "둘 중 하나": lambda r: (100 if pkg(r, 1) >= 80 or pb(r) else 0, 0),
                  "엑셀 패키지 80↑ + 눌림목 아님(돌파형만)": lambda r: (100 if pkg(r, 1) >= 80 and not pb(r) else 0, 0)}
    entries_dn = {"엑셀 패키지 80↑(하방)": lambda r: (0, 100 if pkg(r, -1) >= 80 else 0),
                  "현재(과열 반전 등)": lambda r: (0, 100 if dn_cur(r) >= 9 else 0),
                  "둘 중 하나": lambda r: (0, 100 if pkg(r, -1) >= 80 or dn_cur(r) >= 9 else 0)}
    xlsx_cmp = {}
    for nm_, f in entries_up.items():
        for T in (None, 15, 25):
            tag = f"롱|{nm_}|일봉≥{T if T is not None else '없음'}"
            xlsx_cmp[tag + "|현재 청산"] = short_sim(s_te, f, 50, 0, None, 5, 72, trail=5, bars_data=data10, dl_min=T, long_only=True)
            xlsx_cmp[tag + "|엑셀 청산"] = short_sim_x(s_te, f, data10, ema20, dl_min=T, long_only=True)
    for nm_, f in entries_dn.items():
        xlsx_cmp[f"숏|{nm_}|-|현재 청산"] = short_sim(s_te, f, 50, 0, None, 5, 72, trail=5, bars_data=data10, short_only=True)
        xlsx_cmp[f"숏|{nm_}|-|엑셀 청산"] = short_sim_x(s_te, f, data10, ema20, short_only=True)
    # 눌림 뒤 재출발 + 로직표 v2 필터 조합 (필터는 진입 봉 기준)
    xb = lambda r, d, k: bool(r["fl"][d] >> MCODES.index(k) & 1)  # noqa: E731
    combos_up = {"눌림목": [], "눌림목+꼬리 짧음": ["X_WICK"], "눌림목+이격 4.5%↓": ["X_NOTFAR"], "눌림목+정배열·유동성": ["X_TREND"],
                 "눌림목+거래량 2.5배": ["X_VOLSPIKE"], "눌림목+꼬리+이격": ["X_WICK", "X_NOTFAR"], "눌림목+꼬리+정배열": ["X_WICK", "X_TREND"]}
    combo_cmp = {}
    for nm_, fl_ in combos_up.items():
        f = (lambda fl_: lambda r: (100 if pb(r) and all(xb(r, 1, k) for k in fl_) else 0, 0))(fl_)
        for T in (15, 25):
            combo_cmp[f"롱|{nm_}|{T}"] = short_sim(s_te, f, 50, 0, None, 5, 72, trail=5, bars_data=data10, dl_min=T, long_only=True)
    for nm_, fl_ in {"현재": [], "현재+꼬리 짧음": ["X_WICK"], "현재+역배열·유동성": ["X_TREND"], "현재+이격 4.5%↓": ["X_NOTFAR"]}.items():
        f = (lambda fl_: lambda r: (0, 100 if dn_cur(r) >= 9 and all(xb(r, -1, k) for k in fl_) else 0))(fl_)
        combo_cmp[f"숏|{nm_}|-"] = short_sim(s_te, f, 50, 0, None, 5, 72, trail=5, bars_data=data10, short_only=True)
    # ── 단기 활발 매매 후보: 셋업별 (방향 · 변동성 필터 · 청산 방식)
    te_days = max(1, (max(r["t"] for r in s_te) - min(r["t"] for r in s_te)) / 86400) if s_te else 1
    setups = ["V_BB_REVERT", "V_RSI_EXT", "V_STRETCH", "V_RETEST", "M_PULLBACK", "M_SQZ_BRK", "M_EXHAUST", "M_HOT_RSI", "M_PANIC", "M_BRKVOL",
              "M_TURN", "M_PB5", "M_SQZ2", "V_RSI30", "M_ADXPB"] + [k + "_C" for k in FT.CONF_BASE]
    act_cmp = {}
    for k in setups:
        j_ = MCODES.index(k)
        for d in (1, -1):
            f = (lambda j_, d: lambda r: ((100, 0) if d > 0 else (0, 100)) if r["fl"][d] >> j_ & 1 else (0, 0))(j_, d)
            tf = [(nm_, tb_[(k, d)]) for nm_, tb_ in ((SG.TABLE_FLT, SG.TABLE_F), (SG.TABLE_FLT2, SG.TABLE_F2)) if (k, d) in tb_]
            for flt, kw in list(SETUP_FILTERS) + tf:
                if (kw.get("lock") and d > 0) or (kw.get("dl_min") and d < 0):
                    continue
                side = "롱" if d > 0 else "숏"
                rs = [r for r in s_te if setup_keep(r, d, kw)]
                tr = short_sim(rs, f, 50, 0, None, 5, 72, trail=5, bars_data=data10, dl_min=kw.get("dl_min"), long_only=d > 0, short_only=d < 0)
                mr = short_sim_mr(rs, f, data10, ema20, dl_min=kw.get("dl_min"))
                q = short_sim(rs, f, 50, 0, 2.0, 2.0, 12, bars_data=data10, dl_min=kw.get("dl_min"), long_only=d > 0, short_only=d < 0)
                tb = short_sim(rs, f, 50, 0, None, 5, 72, trail=5, bars_data=data10, dl_min=kw.get("dl_min"), long_only=d > 0, short_only=d < 0, be=4.0)
                kw_ = dict(bars_data=data10, dl_min=kw.get("dl_min"), long_only=d > 0, short_only=d < 0)
                t7 = short_sim(rs, f, 50, 0, None, 7, 72, trail=5, **kw_)
                t10 = short_sim(rs, f, 50, 0, None, 10, 72, trail=5, **kw_)
                ta = short_sim(rs, f, 50, 0, None, 5, 72, trail=5, sl_atr=SL_ATR, **kw_)
                exs = [("추세(손절5·추적5·12h)", tr), ("추세+본전(+4%→본전·손절5·추적5·12h)", tb), ("되돌림(평균선 복귀·손절3·2h)", mr), ("빠른(익절2·손절2·2h)", q),
                       ("손절7 추세(추적5·12h)", t7), ("손절10 추세(추적5·12h)", t10), ("ATR손절 추세(ATR×3·3~10%·추적5·12h)", ta)]
                for exn_, et_ in ((SG.TABLE_EX, SG.EXIT_T), (SG.TABLE_EX2, SG.EXIT_T2)):
                    if (k, d) not in et_:
                        continue
                    e_ = et_[(k, d)]
                    exs.append((exn_, short_sim(rs, f, 50, 0, e_["take_profit"], e_["stop_loss"], int(e_["max_h"] * 6), trail=e_["trail"], bars_data=data10,
                                                     dl_min=kw.get("dl_min"), long_only=d > 0, short_only=d < 0, be=e_.get("be"), be_lock=e_.get("be_lock"),
                                                     trail_at=e_["trail_at"], early=int(e_["early_h"] * 6) if e_.get("early_h") else None, early_min=e_.get("early_min"))))
                for ex, x in exs:
                    act_cmp[f"{side}|{k}|{flt}|{ex}"] = dict(x, per_day=round(x["n"] / te_days, 1))
    pk_stats = {}
    for d in (1, -1):
        for lo_, hi_ in ((80, 101), (60, 80), (40, 60)):
            ev = [r for r in srows if lo_ <= pkg(r, d) < hi_]
            pk_stats[f"{d}|{lo_}"] = dict(n=len(ev), hit=rate([d * r["r6"] > COST for r in ev]), avg=avg([d * r["r6"] for r in ev]), r24=avg([d * r["r24"] for r in ev]),
                                          n_f=len([r for r in ev if r["dl"] >= 15]), avg_f=avg([d * r["r6"] for r in ev if r["dl"] >= 15]), r24_f=avg([d * r["r24"] for r in ev if r["dl"] >= 15]))

    # ── 단기 상방 배점 다시 매기기: '일봉 매수점수 15↑(연구 배점)' 코인 안에서 학습 기간 기준 대비 성과로
    sub_tr = [r for r in s_tr if r["dl"] >= 15]
    st_f = short_cond_stats(sub_tr, mcodes)
    emp_uf = {}
    for k in mcodes:
        x = st_f[f"{k}|1"]
        e = 0.0 if not x["n"] or x["hit"] is None or k in ("M_EXHAUST", "M_PANIC", "M_HOT_RSI", "M_TURN", "M_PB5", "M_SQZ2", "V_RSI30", "M_ADXPB") or k.endswith("_C") else \
            max(0.0, (x["hit"] - x["base"]) + 5 * ((x["avg"] or 0) - (x["base_avg"] or 0)))
        emp_uf[k] = e * min(1.0, x["n"] / 30)
    tot = sum(emp_uf.values()) or 1
    emp_uf = {k: round(v / tot * 100, 1) for k, v in emp_uf.items()}            # 합계 100점
    upf_sims = {}
    for T in (15, 25):
        for U in (15, 25, 35, 50):
            f = (lambda U: lambda r: (100 if FT.additive(bits(r["fl"][1]), emp_uf) >= U else 0, 0))(U)
            upf_sims[f"{T}|{U}"] = short_sim(s_te, f, 50, 0, None, 5, 72, trail=5, bars_data=data10, dl_min=T, long_only=True)
    # ── 5분봉 vs 10분봉 (같은 최근 30일·같은 코인·같은 조건·같은 배점)
    tf_cmp = {}
    if a.tf5:
        since = time.time() - 30 * 86400
        data5 = {}
        for m in list(data10)[:a.n5]:
            data5[m] = cached(f"{a.cache}/m5_{m}.json", lambda: fetch_minutes_range(m, 5, 30 * 288))
        for bm, dd in ((10, {m: data10[m] for m in data5}), (5, data5)):
            kk = 10 // bm
            rows_ = short_rows(dd, dscore, dsell, bar_min=bm, since=since)
            for r in rows_:
                r["sc"] = {"합산·엑셀배점": raw["합산·엑셀배점"](r["fl"]), "합산·경험배점": raw["합산·경험배점"](r["fl"])}
            cs = short_cond_stats(rows_, mcodes)
            out_ = dict(n=len(rows_), cond={kx: dict(n=v["n"], hit=v["hit"], base=v["base"], avg=v["avg"], r24=v["r24"]) for kx, v in cs.items()})
            sims_ = {}
            for T in (15, 25):
                f = lambda r: (100 if (r["fl"][1] >> jp & 1) or r["sc"]["합산·엑셀배점"][0] >= 55 else 0, 0)  # noqa: E731
                sims_[f"롱: 일봉≥{T} & (눌림목 또는 상방≥55)"] = short_sim(rows_, f, 50, 0, None, 5, 72 * kk, trail=5, bars_data=dd, dl_min=T, long_only=True, cooldown=6 * kk)
                f2 = (lambda U: lambda r: (100 if FT.additive(bits(r["fl"][1]), emp_uf) >= U else 0, 0))(25)
                sims_[f"롱: 일봉≥{T} & 재산정 상방≥25"] = short_sim(rows_, f2, 50, 0, None, 5, 72 * kk, trail=5, bars_data=dd, dl_min=T, long_only=True, cooldown=6 * kk)
            sims_["숏: 하방(경험배점) 기준↑"] = short_sim(rows_, smethods["합산·경험배점"], 9, 0, None, 5, 72 * kk, trail=5, bars_data=dd, short_only=True, cooldown=6 * kk)
            out_["sims"] = sims_
            tf_cmp[str(bm)] = out_

    # ── 사례: 12-08~12-10
    case = {}
    best_long = methods["합산·경험배점"]
    for m in ("KRW-KAT", "KRW-TRUST", "KRW-ZETA", "KRW-AXIS", "KRW-BTC", "KRW-IOTX"):
        if m in data:
            d, h4 = data[m]
            F = FT.daily_flags(d, h4, btc)
            out = []
            for i in range(max(130, len(d) - 8), len(d)):
                act = {k: any(F[k][max(0, i - W_LONG + 1):i + 1]) for k in F}
                r = dict(act=act)
                out.append(dict(t=str(d[i]["t"]), c=d[i]["c"], buy=best_long[0](r), sell=best_long[1](r),
                                on=[FT.COND[k][3] for k in F if F[k][i]]))
            case[m] = dict(daily=out)
        if m in data10:
            b = data10[m]
            F = FT.m10_flags(b)
            fn = raw["합산·경험배점"]
            tl = []
            for i in range(max(60, len(b) - 144 * 3), len(b)):
                fl = {d: sum(1 << j for j, k in enumerate(MCODES) if F[k][d][i]) for d in (1, -1)}
                u, dn = fn(fl)
                if max(u, dn) >= 30:
                    tl.append(dict(t=datetime.fromtimestamp(b[i]["t"], KST).strftime("%m-%d %H:%M"), c=b[i]["c"], up=u, down=dn,
                                   r6=round(pct(b[i + 6]["c"], b[i]["c"]), 2) if i + 6 < len(b) else None))
            case.setdefault(m, {})["m10"] = tl[-60:]

    res = dict(generated=datetime.now(KST).isoformat(timespec="minutes"), fetch_sec=fetch_s, universe=uni,
               long=dict(cut=str(cut), n_rows=len(rows), n_train=len(tr), n_test=len(te), base_hit_train=base_tr, base_hit_all=base_all, base_hit_test=base_te,
                         buy=dict(train=st_b_tr, test=st_b_te, all=st_b_all), sell=dict(train=st_s_tr, test=st_s_te, all=st_s_all),
                         emp_buy=emp_b, emp_sell=emp_s, compare=cmp_long, sims=sims, buy_hold_test=bh, win_long=win_long),
               short=dict(n_rows=len(srows), n_train=len(s_tr), n_test=len(s_te), cond_train=sst_tr, cond_test=sst_te, cond_all=sst_all, cond_hot=sst_hot, cond_calm=sst_calm, dfilter=dfilter, dfilter_sell=dfs, lsims=lsims, emp_up_f=emp_uf, upf_sims=upf_sims, tf_cmp=tf_cmp, win_short=win_short, xlsx_cmp=xlsx_cmp, pk_stats=pk_stats, combo_cmp=combo_cmp, act_cmp=act_cmp,
                          emp=emp_m, compare=cmp_short, sims=ssims),
               case=case, not_testable=FT.NOT_TESTABLE, log=net.LOG[-20:])
    with open(f"{a.out}/result.json", "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    with open(f"{a.out}/REPORT.md", "w") as f:
        f.write(report(res))
    print(f"done in {round(time.time() - t0)}s, rows long={len(rows)} short={len(srows)}")


def report(R):
    L, S = R["long"], R["short"]
    nm = {k: x[3] for k, x in FT.COND.items()}
    out = [f"# 전략 검증 결과 ({R['generated']})", "", f"코인 {len(R['universe'])}개 · 장기 행 {L['n_rows']} (학습 {L['n_train']} / 검증 {L['n_test']}, 검증 시작 {L['cut']}) · 단기 10분봉 행 {S['n_rows']}", ""]
    out += ["## 장기 매수 조건 (발생일 기준, 14일 뒤)", f"기준 상승 비율: 전체 {L['base_hit_all']}% / 검증기간 {L['base_hit_test']}%", "",
            "| 조건 | n(전체) | 상승% | 초과수익>0 % | 평균% | 평균 초과% | 검증 n | 검증 초과>0 % | 검증 평균 초과% | 배점 |", "|---|---|---|---|---|---|---|---|---|---|"]
    out.append(f"(기준: 전체 초과수익>0 비율 {L['buy']['all']['_base']['hit_x']}%)")
    for k in sorted([k for k in L["buy"]["all"] if k != "_base"], key=lambda k: -(L["emp_buy"].get(k) or 0)):
        a, t = L["buy"]["all"][k], L["buy"]["test"][k]
        out.append(f"| {nm[k]} | {a['n']} | {a['hit']} | {a['hit_x']} | {a['avg']} | {a['avg_x']} | {t['n']} | {t['hit_x']} | {t['avg_x']} | {L['emp_buy'][k]} |")
    out += ["", "## 장기 매도 조건 (14일 뒤 하락 = 적중)", "| 조건 | n | 하락% | 초과<0 % | 평균% | 평균 초과% | 검증 n | 검증 초과<0 % | 검증 평균 초과% | 배점 |", "|---|---|---|---|---|---|---|---|---|---|"]
    out.append(f"(기준: 전체 하락 {L['sell']['all']['_base']['hit']}% / 초과<0 {L['sell']['all']['_base']['hit_x']}%)")
    for k in sorted([k for k in L["sell"]["all"] if k != "_base"], key=lambda k: -(L["emp_sell"].get(k) or 0)):
        a, t = L["sell"]["all"][k], L["sell"]["test"][k]
        out.append(f"| {nm[k]} | {a['n']} | {a['hit']} | {a['hit_x']} | {a['avg']} | {a['avg_x']} | {t['n']} | {t['hit_x']} | {t['avg_x']} | {L['emp_sell'][k]} |")
    out += ["", "## 장기 점수 방식 비교 (검증기간)", "| 방식 | 매수 순위상관 | 매수 상위10% n | 상승% | 평균% | 평균 초과% | 순점수 상위10% 상승% | 평균 초과% |", "|---|---|---|---|---|---|---|---|"]
    for k, c in L["compare"].items():
        b, nt = c["buy"].get("top10", {}), c["net"].get("top10", {})
        out.append(f"| {k} | {c['buy']['spearman']} | {b.get('n')} | {b.get('hit')} | {b.get('avg')} | {b.get('avg_x')} | {nt.get('hit')} | {nt.get('avg_x')} |")
    out += ["", f"## 장기 분할 매집 모의 (검증기간, 같은 기간 단순 보유 평균 {L['buy_hold_test']}%)", "| 설정 | 거래 | 승률 | 평균% | 중앙% | 평균 이익 | 평균 손실 |", "|---|---|---|---|---|---|---|"]
    for k, s in sorted(L["sims"].items(), key=lambda kv: -(kv[1]["avg"] or -99)):
        out.append(f"| {k} | {s['n']} | {s['win']} | {s['avg']} | {s['med']} | {s['avg_win']} | {s['avg_loss']} |")
    out += ["", "## 단기 조건 (10분봉, 발생 봉 기준 60분 뒤, 비용 0.3% 넘으면 적중)", "| 조건 | 방향 | n | 적중% | 기준% | 방향 맞음% | 평균% | 30분 평균% | 검증 n | 검증 적중% | 배점 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for key, a in sorted(S["cond_all"].items(), key=lambda kv: -(S["emp"][int(kv[0].split('|')[1])][kv[0].split('|')[0]])):
        k, d = key.split("|")
        t = S["cond_test"][key]
        out.append(f"| {nm[k]} | {'상방' if d == '1' else '하방'} | {a['n']} | {a['hit']} | {a['base']} | {a['dir']} | {a['avg']} | {a['r3']} | {t['n']} | {t['hit']} | {S['emp'][int(d)][k]} |")
    for title, key in (("방향성 큰 장(24시간 같은 방향 ±8%↑)", "cond_hot"), ("그 외 장", "cond_calm")):
        out += ["", f"## 단기 조건 — {title}", "| 조건 | 방향 | n | 60분 적중% | 기준% | 30분% | 60분% | 2시간% | 4시간% | 기준 60분% |", "|---|---|---|---|---|---|---|---|---|---|"]
        for kk, a in sorted(S[key].items(), key=lambda kv: -((kv[1]["r12"] or -9) if kv[1]["n"] >= 10 else -99)):
            k, d = kk.split("|")
            out.append(f"| {nm[k]} | {'상방' if d == '1' else '하방'} | {a['n']} | {a['hit']} | {a['base']} | {a['r3']} | {a['avg']} | {a['r12']} | {a['r24']} | {a['base_avg']} |")
    out += ["", "## 10분봉 상방 조건 × 일봉 장기 매수점수 필터 (60분/2시간/4시간 평균%)", "| 조건 | " + " | ".join(f"일봉≥{T} n · 60분 · 4시간" for T in S["dfilter"]) + " |", "|---" * (len(S["dfilter"]) + 1) + "|"]
    for k in [k for k in S["dfilter"]["0"] if k != "_n"]:
        out.append(f"| {nm[k.split('|')[0]]} | " + " | ".join(f"{S['dfilter'][T][k]['n']} · {S['dfilter'][T][k]['avg']} · {S['dfilter'][T][k]['r24']}" for T in S["dfilter"]) + " |")
    out.append("| (전체 행) | " + " | ".join(f"{S['dfilter'][T]['_n']} · 기준 {S['dfilter'][T][next(iter(S['dfilter'][T]))]['base_avg']}" for T in S["dfilter"]) + " |")
    D = S["dfilter_sell"]
    out += ["", "## 10분봉 하방 조건 × 일봉 매도점수 필터 (하락 쪽 평균%: 60분 · 4시간)", "| 조건 | " + " | ".join(f"일봉매도≥{T} n · 60분 · 4시간" for T in D) + " |", "|---" * (len(D) + 1) + "|"]
    for k in [k for k in D["0"] if k != "_n"]:
        out.append(f"| {nm[k.split('|')[0]]} | " + " | ".join(f"{D[T][k]['n']} · {D[T][k]['avg']} · {D[T][k]['r24']}" for T in D) + " |")
    out.append("| (전체 행) | " + " | ".join(f"{D[T]['_n']} · 기준 {D[T][next(iter(D[T]))]['base_avg']}" for T in D) + " |")
    out += ["", "## 10분봉 진입 모의: 롱(일봉 필터) / 숏 (검증기간)", "| 설정 | 거래 | 승률 | 평균% | 합계% |", "|---|---|---|---|---|"]
    for k, x in sorted(S["lsims"].items(), key=lambda kv: -(kv[1]["avg"] or -99)):
        out.append(f"| {k} | {x['n']} | {x['win']} | {x['avg']} | {x['total']} |")
    out += ["", "## 평가 기간 비교 — 장기 (최근 W일 안에 켜진 조건을 점수에, 추적 손절 15%, 검증기간)", "| W일 | 매수≥ | 매도≥ | 거래 | 승률 | 평균% |", "|---|---|---|---|---|---|"]
    for k, x in L["win_long"].items():
        W, tb, ts = k.split("|")
        out.append(f"| {W} | {tb} | {ts} | {x['n']} | {x['win']} | {x['avg']} |")
    out += ["", "## 평가 기간 비교 — 단기 (최근 W봉 안에 켜진 조건, 손절5/추적5/12시간, 검증기간)", "| 전략 | W봉 | 일봉≥ | 거래 | 승률 | 평균% |", "|---|---|---|---|---|---|"]
    for k, x in S["win_short"].items():
        p_ = k.split("|")
        out.append(f"| {p_[0]} | {p_[1]} | {p_[2] if len(p_) > 2 else '-'} | {x['n']} | {x['win']} | {x['avg']} |")
    out += ["", "## 엑셀 로직표 v2 패키지 점수 구간별 (60분·4시간 평균, 같은 방향 기준)", "| 방향 | 점수 | n | 60분 적중 | 60분% | 4시간% | 일봉15↑ n | 일봉15↑ 60분% | 일봉15↑ 4시간% |", "|---|---|---|---|---|---|---|---|---|"]
    for k, x in S["pk_stats"].items():
        d, lo_ = k.split("|")
        out.append(f"| {'상방' if d == '1' else '하방'} | {lo_}~ | {x['n']} | {x['hit']} | {x['avg']} | {x['r24']} | {x['n_f']} | {x['avg_f']} | {x['r24_f']} |")
    out += ["", "## 엑셀 로직표 v2 융합 모의 (검증기간, 비용 포함)", "| 전략 | 진입 | 일봉 필터 | 청산 | 거래 | 승률 | 평균% |", "|---|---|---|---|---|---|---|"]
    for k, x in S["xlsx_cmp"].items():
        a_, b_, c_, d_ = k.split("|")
        out.append(f"| {a_} | {b_} | {c_} | {d_} | {x['n']} | {x['win']} | {x['avg']} |")
    out += ["", "## 눌림 뒤 재출발 + 로직표 v2 필터 조합 (현재 청산, 검증기간)", "| 전략 | 조합 | 일봉≥ | 거래 | 승률 | 평균% |", "|---|---|---|---|---|---|"]
    for k, x in S["combo_cmp"].items():
        a_, b_, c_ = k.split("|")
        out.append(f"| {a_} | {b_} | {c_} | {x['n']} | {x['win']} | {x['avg']} |")
    out += ["", "## 단기 활발 매매 후보 — 셋업별 (검증기간, 비용 포함, 승률 순)", "| 방향 | 셋업 | 필터 | 청산 | 거래 | 하루 | 승률 | 평균% |", "|---|---|---|---|---|---|---|---|"]
    for k, x in sorted(S["act_cmp"].items(), key=lambda kv: -((kv[1]["win"] or 0) if kv[1]["n"] >= 20 else -1)):
        a_, b_, c_, d_ = k.split("|")
        out.append(f"| {a_} | {nm[b_]} | {c_} | {d_} | {x['n']} | {x['per_day']} | {x['win']} | {x['avg']} |")
    out += ["", "## 단기 상방 재산정 배점 (일봉 매수점수 15↑ 코인 안에서, 합계 100)", ", ".join(f"{nm[k]} {v}" for k, v in sorted(S["emp_up_f"].items(), key=lambda kv: -kv[1]) if v > 0)]
    out += ["", "| 일봉≥ | 상방≥ | 거래 | 승률 | 평균% |", "|---|---|---|---|---|"]
    for k, x in S["upf_sims"].items():
        T, U = k.split("|")
        out.append(f"| {T} | {U} | {x['n']} | {x['win']} | {x['avg']} |")
    if S.get("tf_cmp"):
        out += ["", "## 5분봉 vs 10분봉 (최근 30일, 같은 코인·조건·배점, 손절5/추적5/12시간)", "| 전략 | 10분봉 거래·승률·평균 | 5분봉 거래·승률·평균 |", "|---|---|---|"]
        for k in S["tf_cmp"]["10"]["sims"]:
            a10, a5 = S["tf_cmp"]["10"]["sims"][k], S["tf_cmp"]["5"]["sims"][k]
            out.append(f"| {k} | {a10['n']} · {a10['win']}% · {a10['avg']}% | {a5['n']} · {a5['win']}% · {a5['avg']}% |")
        out += ["", "| 조건 | 방향 | 10분봉 n · 60분 적중(기준) · 60분 평균 | 5분봉 n · 60분 적중(기준) · 60분 평균 |", "|---|---|---|---|"]
        for kk, x in S["tf_cmp"]["10"]["cond"].items():
            y = S["tf_cmp"]["5"]["cond"][kk]
            k, d = kk.split("|")
            out.append(f"| {nm[k]} | {'상방' if d == '1' else '하방'} | {x['n']} · {x['hit']}({x['base']}) · {x['avg']} | {y['n']} · {y['hit']}({y['base']}) · {y['avg']} |")
    out += ["", "## 단기 점수 방식 비교 (검증기간)", "| 방식 | 상위5% n | 방향 맞음% | 비용 넘는 적중% | 평균% | 상위2% n | 방향% | 적중% | 평균% |", "|---|---|---|---|---|---|---|---|---|"]
    for k, c in S["compare"].items():
        a, b = c.get("top5", {}), c.get("top2", {})
        out.append(f"| {k} | {a.get('n')} | {a.get('dir')} | {a.get('hit')} | {a.get('avg')} | {b.get('n')} | {b.get('dir')} | {b.get('hit')} | {b.get('avg')} |")
    out += ["", "## 단기 진입 모의 (검증기간, 비용 포함)", "| 설정 | 거래 | 승률 | 평균% | 합계% |", "|---|---|---|---|---|"]
    for k, s in sorted(S["sims"].items(), key=lambda kv: -(kv[1]["avg"] or -99))[:30]:
        out.append(f"| {k} | {s['n']} | {s['win']} | {s['avg']} | {s['total']} |")
    out += ["", "## 사례 (최근 일봉 매수·매도 점수, 합산·경험배점)"]
    for m, c in R["case"].items():
        out.append(f"### {m}")
        for x in c.get("daily", []):
            out.append(f"- {x['t']} 종가 {x['c']} · 매수 {x['buy']} · 매도 {x['sell']} · {', '.join(x['on'])}")
        for x in c.get("m10", [])[-25:]:
            out.append(f"  - {x['t']} {x['c']} 상방 {x['up']} / 하방 {x['down']} → 60분 뒤 {x['r6']}%")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main()
