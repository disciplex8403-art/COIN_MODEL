"""모의투자 봇 (사이버머니). 엔진이 10분마다 실행될 때 한 번씩 판단한다.

후보 = 즐겨찾기 + 최근 3시간 특이 코인 + 보유 코인
점수(0~100) = 50 + 앞으로 예측(3일 상승 확률·중앙값) + (매수점수 − 매도점수)/4  — 매수·매도 점수는 catalog.coin_score
매수: 점수 ≥ buy_score, 3일 상승 확률 ≥ 55%, 매도점수 ≤ 매수점수  /  매도: 손절·익절·수익 보호·점수 하락·특이 코인 경고·보유 기간 만료
코인별 분석(1년 규칙 검증 + 예측)은 하루 한 번만 계산해 저장해 둔다.
설정: docs/data/paper_config.json (앱에서 저장)  /  상태·기록: docs/data/paper.json
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone

from . import catalog

KST = timezone(timedelta(hours=9))
DEFAULTS = dict(enabled=True, initial_cash=10_000_000, pos_pct=20, max_pos=5, stop_loss=5.0, take_profit=12.0,
                trail=4.0, max_hold_days=14, buy_score=65, sell_score=40, reset_id="init")
LIMITS = dict(initial_cash=(100_000, 10_000_000_000), pos_pct=(1, 100), max_pos=(1, 20), stop_loss=(0.5, 50), take_profit=(0.5, 200),
              trail=(0.5, 50), max_hold_days=(1, 365), buy_score=(50, 100), sell_score=(0, 60))
FEE = 0.0005        # 업비트 수수료 0.05%
SLIP = 0.001        # 체결 미끄러짐 0.1% (시장가 가정)
MIN_ORDER = 5000    # 업비트 최소 주문 금액
COOLDOWN_H = 6      # 판 코인은 6시간 동안 다시 사지 않음
MAX_CAND = 15
HIT_WINDOW_MIN = 60     # 특이 코인 조건은 최근 60분 것만 점수에 반영
CAND_HIT_HOURS = 3
WARN_CODES = ("S_EXHAUST_10M", "S_CRASH")
CACHE_V = 2     # 분석 캐시 형식 (매수·매도 신호표 기준)     # 보유 중 이 10분봉 신호가 나면 바로 매도


def config(raw):
    c = dict(DEFAULTS)
    for k, v in (raw or {}).items():
        if k not in DEFAULTS:
            continue
        if k in LIMITS:
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            lo, hi = LIMITS[k]
            v = min(max(v, lo), hi)
            if k in ("initial_cash", "max_pos", "max_hold_days"):
                v = int(v)
        elif k == "enabled":
            v = bool(v)
        else:
            v = str(v)
        c[k] = v
    return c


def fresh_state(cfg, now):
    return dict(reset_id=cfg["reset_id"], started_at=now.astimezone(KST).isoformat(timespec="minutes"), initial_cash=cfg["initial_cash"],
                cash=float(cfg["initial_cash"]), positions={}, trades=[], equity=[], cache={}, candidates=[], last_sell={})


def summarize(res):
    """backtest.run 결과에서 봇이 쓰는 부분만 (저장 크기 줄이기)."""
    if not res or res.get("error"):
        return dict(error=(res or {}).get("error", "분석 실패"))
    f = res.get("forecast") or {}
    hz = {str(h["h"]): dict(p_up=h["p_up"], p50=h["ret"]["p50"], n_sig=h["n_sig"]) for h in f.get("horizons", [])}
    act = [dict(code=a["code"], age_days=a.get("age_days", 0)) for a in f.get("active_all", f.get("active", []))]
    return dict(hz=hz, active=act, regime=res.get("regime", "flat"))


def score(an, mhits, now_ms=None):
    """(점수 0~100, 이유 목록, 매수·매도 점수)."""
    s, why = 50.0, []
    h3, h1 = an["hz"].get("3"), an["hz"].get("1")
    if h3:
        d = (h3["p_up"] - 50) * 0.6
        s += d
        why.append(f"3일 상승 확률 {h3['p_up']:.0f}% ({d:+.0f})")
        d = max(-10.0, min(10.0, h3["p50"] * 3))
        s += d
        why.append(f"3일 예상 중앙값 {h3['p50']:+.1f}% ({d:+.0f})")
    if h1:
        why.append(f"1일 상승 확률 {h1['p_up']:.0f}%")
    items = [dict(code=a["code"], stage="close", age_days=a.get("age_days", 0)) for a in an.get("active", []) if a.get("code")]
    for h in mhits:
        c = catalog.code_of_hit(h)
        if c:
            age = ((now_ms or h.get("t", 0)) - h.get("t", 0)) / 60e3
            items.append(dict(code=c, stage=h.get("stage", "close"), age_min=max(0.0, age)))
    cs = catalog.coin_score(items, an.get("regime", "flat"))
    d = max(-20.0, min(20.0, (cs["buy"] - cs["sell"]) / 4))
    s += d
    reg = {"up": "상승 추세", "down": "하락 추세", "flat": "횡보"}[cs["regime"]]
    why.append(f"매수점수 {cs['buy']} · 매도점수 {cs['sell']} → {cs['verdict']} ({reg}) ({d:+.0f})")
    why += [f"{'매수' if x['side'] == 'BUY' else '매도'} · {x['name']} {x['score']}점" for x in cs["signals"][:4]]
    return max(0.0, min(100.0, s)), why, cs


def _hits_for(hits, market, now_ms, minutes):
    return [h for h in hits if h["market"] == market and now_ms - h.get("t", 0) <= minutes * 60e3]


def step(cfg, st, now, watch, hits, prices, names, analyze):
    """한 번 판단. analyze(market) -> backtest.run 결과. 돌려주는 값: 이번에 생긴 거래 목록."""
    today = str(now.date())
    now_ms = now.timestamp() * 1000
    iso = now.astimezone(KST).isoformat(timespec="minutes")
    pos = st["positions"]

    # 후보: 보유 + 즐겨찾기 + 최근 특이 코인 (최근 것부터)
    recent = []
    for h in sorted(hits, key=lambda h: -h.get("t", 0)):
        if now_ms - h.get("t", 0) <= CAND_HIT_HOURS * 3600e3 and h["market"] not in recent:
            recent.append(h["market"])
    cands = list(dict.fromkeys(list(pos) + list(watch) + recent))[:max(MAX_CAND, len(pos))]

    # 코인별 분석: 하루 한 번
    cache = st.setdefault("cache", {})
    for m in cands:
        if cache.get(m, {}).get("date") != today or cache.get(m, {}).get("v") != CACHE_V:   # 형식이 바뀌면 다시 분석
            try:
                cache[m] = dict(summarize(analyze(m)), date=today, v=CACHE_V)
            except Exception as ex:  # noqa: 한 코인 실패가 전체를 막지 않게
                cache[m] = dict(error=f"{type(ex).__name__}: {ex}", date=today, v=CACHE_V)
    for m in list(cache):
        if m not in cands:
            del cache[m]

    rows = []
    for m in cands:
        an, p = cache.get(m) or {}, prices.get(m)
        row = dict(market=m, name=names.get(m, m), price=p, held=m in pos)
        if an.get("error") or p is None:
            row.update(score=None, why=[an.get("error") or "현재가 없음"])
        else:
            sc, why, cs = score(an, _hits_for(hits, m, now_ms, CAND_HIT_HOURS * 60), now_ms)
            row.update(score=round(sc, 1), why=why, p_up3=(an["hz"].get("3") or {}).get("p_up"), buy=cs["buy"], sell=cs["sell"], verdict=cs["verdict"])
        rows.append(row)
    st["candidates"] = sorted(rows, key=lambda r: -(r["score"] if r["score"] is not None else -1))
    by = {r["market"]: r for r in rows}
    trades = []

    def equity():
        return st["cash"] + sum(q["qty"] * (prices.get(m) or q["entry"]) for m, q in pos.items())

    if cfg["enabled"]:
        # 1) 매도 점검
        for m in list(pos):
            q, p = pos[m], prices.get(m)
            if p is None:
                continue
            q["peak"] = max(q.get("peak", q["entry"]), p)
            g, pk = (p / q["entry"] - 1) * 100, (q["peak"] / q["entry"] - 1) * 100
            held_d = (now - datetime.fromisoformat(q["t"])).total_seconds() / 86400
            r, why = by.get(m, {}), None
            warn = [h for h in _hits_for(hits, m, now_ms, HIT_WINDOW_MIN) if catalog.code_of_hit(h) in WARN_CODES]
            if g <= -cfg["stop_loss"]:
                why = f"손절: 매수가 대비 {g:+.1f}% (기준 −{cfg['stop_loss']:g}%)"
            elif g >= cfg["take_profit"]:
                why = f"익절: 매수가 대비 {g:+.1f}% (기준 +{cfg['take_profit']:g}%)"
            elif pk >= cfg["take_profit"] / 2 and p <= q["peak"] * (1 - cfg["trail"] / 100):
                why = f"수익 보호: 최고 {pk:+.1f}%에서 {cfg['trail']:g}% 넘게 되밀림 (현재 {g:+.1f}%)"
            elif warn:
                why = f"매도 신호: {catalog.SIGNALS[catalog.code_of_hit(warn[0])][1]} 발생 (현재 {g:+.1f}%)"
            elif r.get("score") is not None and r["score"] <= cfg["sell_score"]:
                why = f"점수 하락: {r['score']:.0f}점 ≤ {cfg['sell_score']}점 (현재 {g:+.1f}%)"
            elif held_d >= cfg["max_hold_days"]:
                why = f"보유 기간 만료: {held_d:.0f}일 (현재 {g:+.1f}%)"
            if why:
                px = p * (1 - SLIP)
                amt = q["qty"] * px
                fee = amt * FEE
                st["cash"] += amt - fee
                pnl = amt - fee - q["cost"]
                trades.append(dict(t=iso, market=m, name=q["name"], side="SELL", price=px, qty=q["qty"], amount=round(amt), fee=round(fee),
                                   pnl=round(pnl), pnl_pct=round(pnl / q["cost"] * 100, 2), hold_days=round(held_d, 1),
                                   reason=[why] + (r.get("why") or [])[:3], score=r.get("score")))
                st.setdefault("last_sell", {})[m] = iso
                del pos[m]
        # 2) 매수
        eq = equity()
        for r in st["candidates"]:
            m = r["market"]
            if len(pos) >= cfg["max_pos"]:
                break
            if r["held"] or m in pos or r["score"] is None or r["score"] < cfg["buy_score"] or (r.get("p_up3") or 0) < 55:
                continue
            if (r.get("sell") or 0) > (r.get("buy") or 0):     # 매도점수가 더 높으면 사지 않음
                continue
            ls = st.get("last_sell", {}).get(m)
            if ls and now - datetime.fromisoformat(ls) < timedelta(hours=COOLDOWN_H):
                continue
            budget = min(st["cash"], eq * cfg["pos_pct"] / 100)
            if budget < MIN_ORDER:
                continue
            px = r["price"] * (1 + SLIP)
            fee = budget * FEE
            qty = (budget - fee) / px
            st["cash"] -= budget
            pos[m] = dict(name=r["name"], qty=qty, entry=px, cost=budget, t=iso, peak=px, score=r["score"], reason=r["why"])
            trades.append(dict(t=iso, market=m, name=r["name"], side="BUY", price=px, qty=qty, amount=round(budget - fee), fee=round(fee),
                               reason=[f"점수 {r['score']:.0f}점 ≥ {cfg['buy_score']}점, 3일 상승 확률 {r['p_up3']:.0f}%"] + r["why"], score=r["score"]))

    st["trades"] = (st.get("trades", []) + trades)[-400:]
    eqv = equity()
    st["equity"] = thin_equity(st.get("equity", []), iso, round(eqv), now, bool(trades))
    st["last_run"] = iso
    st["enabled"] = cfg["enabled"]
    st["config"] = cfg
    sells = [t for t in st["trades"] if t["side"] == "SELL"]
    st["summary"] = dict(equity=round(eqv), cash=round(st["cash"]), ret_pct=round((eqv / st["initial_cash"] - 1) * 100, 2),
                         n_trades=len(st["trades"]), n_sells=len(sells), win_rate=round(100 * sum(t["pnl"] > 0 for t in sells) / len(sells), 1) if sells else None,
                         realized=round(sum(t["pnl"] for t in sells)))
    return trades


EQ_EVERY_MIN = 30      # 자산 기록 간격 (거래가 나면 바로 기록)
EQ_FULL_HOURS = 48     # 최근 48시간은 30분 간격, 그 이전은 6시간 간격으로 줄여 보관


def thin_equity(eq, iso, value, now, traded):
    eq = list(eq)
    if not eq or traded or (now - datetime.fromisoformat(eq[-1][0])).total_seconds() >= EQ_EVERY_MIN * 60:
        eq.append([iso, value])
    else:
        eq[-1] = [eq[-1][0], eq[-1][1]]          # 기록 간격 안: 그대로 (커밋 줄이기)
    cut, out, last_kept = now - timedelta(hours=EQ_FULL_HOURS), [], None
    for p in eq:
        t = datetime.fromisoformat(p[0])
        if t >= cut or last_kept is None or (t - last_kept).total_seconds() >= 6 * 3600:
            out.append(p)
            if t < cut:
                last_kept = t
    return out[-2000:]


def trade_text(t):
    won = lambda v: f"{v / 1e4:,.0f}만원" if v >= 1e4 else f"{v:,.0f}원"  # noqa: E731
    if t["side"] == "BUY":
        return f"매수 {t['name']} {won(t['amount'])} @ {t['price']:,.4g} — {t['reason'][0]}"
    return f"매도 {t['name']} @ {t['price']:,.4g} 손익 {t['pnl']:+,}원 ({t['pnl_pct']:+.2f}%) — {t['reason'][0]}"
