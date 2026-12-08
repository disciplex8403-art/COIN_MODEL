"""모의투자 봇 (사이버머니). 엔진이 10분마다 실행될 때 한 번씩 판단한다. 봇은 여러 개(각자 투자금·모드·기준).

숏(공매도, allow_short): 업비트 현물에는 없지만 모의로만 지원. 매도 신호가 강할 때 '빌려서 팔고' 나중에 되사서 갚는다.
  가격이 내리면 이익. 진입 금액(증거금)만큼 현금을 묶고 레버리지·대여 수수료(펀딩비)는 계산하지 않는다.
  기록: SHORT(숏 진입) / COVER(숏 청산).
모드
  long  (매집·장기투자): 일봉 예측·신호 중심. 아래 설명이 기본.
  short (단기매매): 10분봉 급등·급락 신호 중심. 후보 = 최근 60분 특이 코인 + 즐겨찾기 + 보유.
        점수 = 50 + (10분봉 매수점수 − 10분봉 매도점수) × 0.8 (±45) + 일봉 흐름 보정(±8).
        매수: 최근 20분 안에 10분봉 매수 신호 + 점수 ≥ 기준 + 10분봉 매도점수 < 매수점수
              + '횡보 후 급등 돌파'이거나 10분봉 매수 신호 2개 이상 ('단기 급등 가속' 하나만으로는 안 삼)
              + 일봉 1일 상승 확률 ≥ 45% (일봉 분석은 이 단계까지 온 코인만 계산)
              + 08:50~09:20(일봉 바뀌는 시간)에는 새로 진입하지 않음 (숏 포함).
        매도: 손절 −5% · 익절 +10% · 수익 보호 · 10분봉 매도 신호 · 점수 하락 · 최대 2일 보유.
              진입 후 30분 동안은 반대 신호 하나·점수 변화로는 팔지 않음 (반대 신호 2개 이상이면 청산, 손절은 그대로).
가격 점검(guard): 10분 판단 사이 5분 시점에 보유 코인의 손절·익절·수익 보호만 다시 확인 (engine/guard.py).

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
MODES = {"long": "매집·장기투자", "short": "단기매매(급등·급락)"}
DEFAULTS = dict(enabled=True, allow_short=False, initial_cash=10_000_000, pos_pct=20, max_pos=5, stop_loss=5.0, take_profit=12.0,
                trail=4.0, max_hold_days=14, buy_score=65, sell_score=40, reset_id="init")
MODE_DEFAULTS = {
    "long": dict(DEFAULTS),
    "short": dict(DEFAULTS, pos_pct=10, max_pos=5, stop_loss=5.0, take_profit=10.0, trail=3.0, max_hold_days=2, buy_score=70, sell_score=40),
}
LIMITS = dict(initial_cash=(100_000, 10_000_000_000), pos_pct=(1, 100), max_pos=(1, 20), stop_loss=(0.5, 50), take_profit=(0.5, 200),
              trail=(0.5, 50), max_hold_days=(0.1, 365), buy_score=(50, 100), sell_score=(0, 60))
MAX_BOTS = 10
FEE = 0.0005        # 업비트 수수료 0.05%
SLIP = 0.001        # 체결 미끄러짐 0.1% (시장가 가정)
MIN_ORDER = 5000    # 업비트 최소 주문 금액
COOLDOWN_H = 6      # 판 코인은 6시간 동안 다시 사지 않음
MAX_CAND = 15
HIT_WINDOW_MIN = 60     # 특이 코인 조건은 최근 60분 것만 점수에 반영
CAND_HIT_HOURS = 3
WARN_CODES = ("S_EXHAUST_10M", "S_CRASH")
CACHE_V = 2     # 분석 캐시 형식 (매수·매도 신호표 기준)     # 보유 중 이 10분봉 신호가 나면 바로 매도


def config(raw, mode=None):
    """봇 하나의 설정 (모드별 기본값 + 범위 제한)."""
    raw = raw or {}
    mode = mode or raw.get("mode") or "long"
    mode = mode if mode in MODES else "long"
    c = dict(MODE_DEFAULTS[mode], mode=mode, id=str(raw.get("id") or "bot1"), name=str(raw.get("name") or "봇 1")[:20])
    for k, v in raw.items():
        if k not in DEFAULTS:
            continue
        if k in LIMITS:
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            lo, hi = LIMITS[k]
            v = min(max(v, lo), hi)
            if k in ("initial_cash", "max_pos"):
                v = int(v)
        elif k in ("enabled", "allow_short"):
            v = bool(v)
        else:
            v = str(v)
        c[k] = v
    return c


def configs(raw):
    """paper_config.json → 봇 설정 목록. 예전 형식(봇 하나, 평평한 설정)도 '봇 1'로 읽는다."""
    raw = raw or {}
    bots = raw.get("bots") if isinstance(raw.get("bots"), list) else [dict(raw, id="bot1", name=raw.get("name") or "봇 1")]
    out, seen = [], set()
    for i, b in enumerate(bots):
        c = config(dict(b, id=b.get("id") or f"bot{i + 1}", name=b.get("name") or f"봇 {i + 1}"))
        if c["id"] in seen:
            continue
        seen.add(c["id"])
        out.append(c)
        if len(out) >= MAX_BOTS:
            break
    return out or [config({})]


def migrate(doc):
    """예전 paper.json(봇 하나) → {bots: {bot1: 상태}, cache: {...}}."""
    if not doc:
        return dict(bots={}, cache={})
    if "bots" in doc:
        doc.setdefault("cache", {})
        return doc
    cache = doc.pop("cache", {}) or {}
    return dict(bots={"bot1": doc}, cache=cache)


def fresh_state(cfg, now):
    return dict(reset_id=cfg["reset_id"], started_at=now.astimezone(KST).isoformat(timespec="minutes"), initial_cash=cfg["initial_cash"],
                cash=float(cfg["initial_cash"]), positions={}, trades=[], equity=[], candidates=[], last_sell={})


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


SHORT_FRESH_MIN = 20        # 단기: 이 시간 안에 난 10분봉 신호만 '지금' 신호로 봄
SHORT_CAND_MIN = 60
SHORT_COOLDOWN_H = 2
SHORT_GRACE_MIN = 30        # 단기: 진입 후 이 시간 동안은 반대 신호 하나로 청산하지 않음
SHORT_BLOCK_KST = ((8, 50), (9, 20))   # 단기: 이 시간대(일봉 바뀌는 09:00 전후)에는 새로 진입하지 않음
SHORT_MIN_PUP1 = 45         # 단기 매수: 일봉 1일 상승 확률이 이보다 낮으면 사지 않음
STRONG_BUY_10M = ("B_SQUEEZE",)        # 단기 매수: 이 신호는 혼자서도 진입 가능. 나머지는 2개 이상 겹쳐야


def in_block(now):
    k = now.astimezone(KST)
    hm = (k.hour, k.minute)
    return SHORT_BLOCK_KST[0] <= hm < SHORT_BLOCK_KST[1]


def short_score(an, mhits, now_ms):
    """단기매매 점수: 10분봉 신호 중심 + 일봉 흐름 약간. (점수, 이유, 10분봉 점수, 지금 매수 신호, 지금 매도 신호)"""
    items, fresh_b, fresh_s, codes_b = [], [], [], []
    for h in mhits:
        c = catalog.code_of_hit(h)
        if not c:
            continue
        age = max(0.0, (now_ms - h.get("t", 0)) / 60e3)
        items.append(dict(code=c, stage=h.get("stage", "close"), age_min=age))
        if age <= SHORT_FRESH_MIN:
            (fresh_b if catalog.SIGNALS[c][0] == "BUY" else fresh_s).append(catalog.SIGNALS[c][1])
            if catalog.SIGNALS[c][0] == "BUY":
                codes_b.append(c)
    reg = (an or {}).get("regime", "flat")
    cs = catalog.coin_score(items, reg)
    cs["fresh_buy_codes"] = sorted(set(codes_b))
    fresh_b, fresh_s = list(dict.fromkeys(fresh_b)), list(dict.fromkeys(fresh_s))
    s = 50.0
    d = max(-45.0, min(45.0, (cs["buy"] - cs["sell"]) * 0.8))
    s += d
    why = [f"10분봉 매수점수 {cs['buy']} · 매도점수 {cs['sell']} ({d:+.0f})"]
    why += [f"{'매수' if x['side'] == 'BUY' else '매도'} · {x['name']} {x['score']}점" for x in cs["signals"][:3]]
    if an and not an.get("error") and an.get("hz"):
        h1 = an["hz"].get("1") or {}
        if h1:
            d = max(-5.0, min(5.0, (h1["p_up"] - 50) * 0.25))
            s += d
            why.append(f"일봉 1일 상승 확률 {h1['p_up']:.0f}% ({d:+.0f})")
        d = {"up": 3, "down": -3}.get(reg, 0)
        if d:
            s += d
            why.append(f"일봉 {'상승' if d > 0 else '하락'} 추세 ({d:+d})")
    else:
        why.append("일봉 분석 없음 (10분봉만으로 판단)")
    return max(0.0, min(100.0, s)), why, cs, fresh_b, fresh_s


SHORT_WARN_CODES = ("B_SQUEEZE", "B_CAPITULATION_10M")   # 장기 모드 숏: 이 10분봉 매수 신호가 나면 바로 청산
SIDE_KO = {"BUY": "매수", "SELL": "매도", "SHORT": "숏 진입", "COVER": "숏 청산"}


def pos_value(q, p):
    """포지션 평가액. 롱 = 수량 × 현재가, 숏 = 증거금 + (진입가 − 현재가) × 수량."""
    p = p or q["entry"]
    if q.get("side") == "SHORT":
        return q["collateral"] + (q["entry"] - p) * q["qty"]
    return q["qty"] * p


def _hits_for(hits, market, now_ms, minutes):
    return [h for h in hits if h["market"] == market and now_ms - h.get("t", 0) <= minutes * 60e3]


def step(cfg, st, now, watch, hits, prices, names, analyze, cache=None):
    """봇 하나 한 번 판단. analyze(market) -> backtest.run 결과. cache: 봇끼리 공유하는 코인별 일 1회 분석.
    돌려주는 값: 이번에 생긴 거래 목록."""
    short = cfg.get("mode") == "short"
    today = str(now.date())
    now_ms = now.timestamp() * 1000
    iso = now.astimezone(KST).isoformat(timespec="minutes")
    pos = st["positions"]

    # 후보: 보유 + 즐겨찾기 + 최근 특이 코인 (최근 것부터)
    win_min = SHORT_CAND_MIN if short else CAND_HIT_HOURS * 60
    recent = []
    for h in sorted(hits, key=lambda h: -h.get("t", 0)):
        if now_ms - h.get("t", 0) <= win_min * 60e3 and h["market"] not in recent:
            recent.append(h["market"])
    order = (list(pos) + recent + list(watch)) if short else (list(pos) + list(watch) + recent)   # 단기는 특이 코인 먼저
    cands = list(dict.fromkeys(order))[:max(MAX_CAND, len(pos))]

    # 코인별 일봉 분석: 하루 한 번 (봇끼리 공유). 단기 모드는 있으면 쓰고, 없어도 10분봉만으로 판단
    if cache is None:
        cache = st.setdefault("cache", {})
    def daily(m):
        if cache.get(m, {}).get("date") != today or cache.get(m, {}).get("v") != CACHE_V:   # 형식이 바뀌면 다시 분석
            try:
                cache[m] = dict(summarize(analyze(m)), date=today, v=CACHE_V)
            except Exception as ex:  # noqa: 한 코인 실패가 전체를 막지 않게
                cache[m] = dict(error=f"{type(ex).__name__}: {ex}", date=today, v=CACHE_V)
        return cache[m]

    for m in cands:
        if short and m not in pos and m not in watch:
            continue                     # 단기 모드 특이 코인은 매수 직전 단계까지 온 것만 분석 (아래)
        daily(m)
    rows = []
    for m in cands:
        an, p = cache.get(m) or {}, prices.get(m)
        row = dict(market=m, name=names.get(m, m), price=p, held=m in pos)
        if short:
            if p is None:
                row.update(score=None, why=["현재가 없음"])
            else:
                sc, why, cs, fb, fs = short_score(an, _hits_for(hits, m, now_ms, 180), now_ms)
                row.update(score=round(sc, 1), why=why, buy=cs["buy"], sell=cs["sell"], verdict=cs["verdict"], fresh_buy=fb, fresh_sell=fs,
                           fresh_buy_codes=cs["fresh_buy_codes"])
        elif an.get("error") or p is None:
            row.update(score=None, why=[an.get("error") or "현재가 없음"])
        else:
            sc, why, cs = score(an, _hits_for(hits, m, now_ms, CAND_HIT_HOURS * 60), now_ms)
            row.update(score=round(sc, 1), why=why, p_up3=(an["hz"].get("3") or {}).get("p_up"), buy=cs["buy"], sell=cs["sell"], verdict=cs["verdict"])
        rows.append(row)
    st["candidates"] = sorted(rows, key=lambda r: -(r["score"] if r["score"] is not None else -1))
    by = {r["market"]: r for r in rows}
    trades = []

    def equity():
        return st["cash"] + sum(pos_value(q, prices.get(m)) for m, q in pos.items())

    if cfg["enabled"]:
        # 1) 청산 점검 (롱: 매도 / 숏: 되사서 갚기)
        for m in list(pos):
            q, p = pos[m], prices.get(m)
            if p is None:
                continue
            is_short = q.get("side") == "SHORT"
            why, g = price_exit(cfg, q, p)
            held_d = (now - datetime.fromisoformat(q["t"])).total_seconds() / 86400
            r = by.get(m, {})
            against = "BUY" if is_short else "SELL"          # 포지션과 반대 방향 신호
            if short:
                warn = [h for h in _hits_for(hits, m, now_ms, SHORT_FRESH_MIN) if catalog.SIGNALS.get(catalog.code_of_hit(h), ("",))[0] == against]
            else:
                codes = SHORT_WARN_CODES if is_short else WARN_CODES
                warn = [h for h in _hits_for(hits, m, now_ms, HIT_WINDOW_MIN) if catalog.code_of_hit(h) in codes]
            sc = r.get("score")
            # 단기: 진입 직후 30분은 반대 신호 하나·점수 변화로 털리지 않게 (반대 신호 2개 이상이면 청산, 손절은 그대로)
            grace = short and held_d * 1440 < SHORT_GRACE_MIN and len({catalog.code_of_hit(h) for h in warn}) < 2
            if why or grace:
                pass                                         # 가격 조건이 먼저 / 유예 중이면 신호·점수로는 청산 안 함
            elif warn:
                why = f"{'매수' if is_short else '매도'} 신호: {catalog.SIGNALS[catalog.code_of_hit(warn[0])][1]} 발생 (현재 {g:+.1f}%)"
            elif sc is not None and not is_short and sc <= cfg["sell_score"]:
                why = f"점수 하락: {sc:.0f}점 ≤ {cfg['sell_score']}점 (현재 {g:+.1f}%)"
            elif sc is not None and is_short and sc >= 100 - cfg["sell_score"]:
                why = f"점수 반등: {sc:.0f}점 ≥ {100 - cfg['sell_score']:g}점 (현재 {g:+.1f}%)"
            elif held_d >= cfg["max_hold_days"]:
                why = f"보유 기간 만료: {held_d:.1f}일 (현재 {g:+.1f}%)"
            if why:
                trades.append(close(cfg, st, m, p, now, why, r))
        # 2) 매수
        eq = equity()
        for r in st["candidates"]:
            m = r["market"]
            if len(pos) >= cfg["max_pos"]:
                break
            if r["held"] or m in pos or r["score"] is None or r["score"] < cfg["buy_score"]:
                continue
            if short:
                if not r.get("fresh_buy") or r.get("fresh_sell") or (r.get("sell") or 0) >= (r.get("buy") or 0):
                    continue                                        # 지금(20분 안) 매수 신호가 있고 매도 신호는 없어야
                fc = r.get("fresh_buy_codes") or []
                if not (set(fc) & set(STRONG_BUY_10M)) and len(fc) < 2:
                    continue                                        # '단기 급등 가속' 하나만으로는 사지 않음 (뒤늦은 추격 매수)
                if in_block(now):
                    continue                                        # 08:50~09:20 진입 금지
                h1 = ((daily(m).get("hz") or {}).get("1") or {}).get("p_up")
                if h1 is None or h1 < SHORT_MIN_PUP1:
                    continue                                        # 일봉 1일 상승 확률 45% 미만 (또는 분석 불가)이면 사지 않음
                first = f"점수 {r['score']:.0f}점 ≥ {cfg['buy_score']}점, 10분봉 매수 신호: {', '.join(r['fresh_buy'])}, 일봉 1일 상승 확률 {h1:.0f}%"
            else:
                if (r.get("p_up3") or 0) < 55 or (r.get("sell") or 0) > (r.get("buy") or 0):   # 매도점수가 더 높으면 사지 않음
                    continue
                first = f"점수 {r['score']:.0f}점 ≥ {cfg['buy_score']}점, 3일 상승 확률 {r['p_up3']:.0f}%"
            ls = st.get("last_sell", {}).get(m)
            if ls and now - datetime.fromisoformat(ls) < timedelta(hours=SHORT_COOLDOWN_H if short else COOLDOWN_H):
                continue
            budget = min(st["cash"], eq * cfg["pos_pct"] / 100)
            if budget < MIN_ORDER:
                continue
            px = r["price"] * (1 + SLIP)
            fee = budget * FEE
            qty = (budget - fee) / px
            st["cash"] -= budget
            pos[m] = dict(name=r["name"], qty=qty, entry=px, cost=budget, t=iso, peak=px, score=r["score"], reason=r["why"])
            trades.append(dict(t=iso, bot=cfg.get("name"), mode=cfg.get("mode"), market=m, name=r["name"], side="BUY", price=px, qty=qty,
                               amount=round(budget - fee), fee=round(fee), reason=[first] + r["why"], score=r["score"]))

        # 3) 숏 진입 (허용한 봇만): 점수 낮은 순
        if cfg.get("allow_short"):
            eq = equity()
            for r in sorted(st["candidates"], key=lambda r: r["score"] if r["score"] is not None else 999):
                m = r["market"]
                if len(pos) >= cfg["max_pos"]:
                    break
                if m in pos or r["held"] or r["score"] is None or r["score"] > 100 - cfg["buy_score"]:
                    continue
                if short:
                    if not r.get("fresh_sell") or r.get("fresh_buy") or (r.get("buy") or 0) >= (r.get("sell") or 0):
                        continue                                    # 지금(20분 안) 매도 신호가 있고 매수 신호는 없어야
                    if in_block(now):
                        continue
                    first = f"점수 {r['score']:.0f}점 ≤ {100 - cfg['buy_score']:g}점, 10분봉 매도 신호: {', '.join(r['fresh_sell'])}"
                else:
                    if (r.get("p_up3") or 100) > 45 or (r.get("buy") or 0) >= (r.get("sell") or 0):
                        continue
                    first = f"점수 {r['score']:.0f}점 ≤ {100 - cfg['buy_score']:g}점, 3일 상승 확률 {r['p_up3']:.0f}% (하락 쪽)"
                ls = st.get("last_sell", {}).get(m)
                if ls and now - datetime.fromisoformat(ls) < timedelta(hours=SHORT_COOLDOWN_H if short else COOLDOWN_H):
                    continue
                budget = min(st["cash"], eq * cfg["pos_pct"] / 100)
                if budget < MIN_ORDER:
                    continue
                px = r["price"] * (1 - SLIP)                       # 빌려서 파는 가격
                fee = budget * FEE
                qty = (budget - fee) / px
                st["cash"] -= budget
                pos[m] = dict(side="SHORT", name=r["name"], qty=qty, entry=px, cost=budget, collateral=budget - fee, t=iso, trough=px,
                              score=r["score"], reason=r["why"])
                trades.append(dict(t=iso, bot=cfg.get("name"), mode=cfg.get("mode"), market=m, name=r["name"], side="SHORT", price=px, qty=qty,
                                   amount=round(budget - fee), fee=round(fee), reason=[first] + r["why"], score=r["score"]))

    finish(cfg, st, now, trades, prices)
    st["last_run"] = iso
    return trades


def price_exit(cfg, q, p):
    """가격만 보는 청산 조건 (손절·익절·수익 보호). 최고가/최저가도 갱신. (이유 또는 None, 현재 수익률 %)"""
    if q.get("side") == "SHORT":
        q["trough"] = min(q.get("trough", q["entry"]), p)
        g, pk = (q["entry"] - p) / q["entry"] * 100, (q["entry"] - q["trough"]) / q["entry"] * 100
        back = p >= q["trough"] * (1 + cfg["trail"] / 100)
    else:
        q["peak"] = max(q.get("peak", q["entry"]), p)
        g, pk = (p / q["entry"] - 1) * 100, (q["peak"] / q["entry"] - 1) * 100
        back = p <= q["peak"] * (1 - cfg["trail"] / 100)
    if g <= -cfg["stop_loss"]:
        return f"손절: 진입가 대비 {g:+.1f}% (기준 −{cfg['stop_loss']:g}%)", g
    if g >= cfg["take_profit"]:
        return f"익절: 진입가 대비 {g:+.1f}% (기준 +{cfg['take_profit']:g}%)", g
    if pk >= cfg["take_profit"] / 2 and back:
        return f"수익 보호: 최고 {pk:+.1f}%에서 {cfg['trail']:g}% 넘게 되돌림 (현재 {g:+.1f}%)", g
    return None, g


def close(cfg, st, m, p, now, why, r=None):
    """포지션 청산 (롱: 매도 / 숏: 되사서 갚기). 거래 기록을 돌려준다."""
    q = st["positions"].pop(m)
    iso = now.astimezone(KST).isoformat(timespec="minutes")
    held_d = (now - datetime.fromisoformat(q["t"])).total_seconds() / 86400
    r = r or {}
    if q.get("side") == "SHORT":
        px = p * (1 + SLIP)
        fee = q["qty"] * px * FEE
        back_cash = q["collateral"] + (q["entry"] - px) * q["qty"] - fee
        amt, side = q["qty"] * px, "COVER"
    else:
        px = p * (1 - SLIP)
        amt = q["qty"] * px
        fee = amt * FEE
        back_cash, side = amt - fee, "SELL"
    st["cash"] += back_cash
    pnl = back_cash - q["cost"]
    st.setdefault("last_sell", {})[m] = iso
    return dict(t=iso, bot=cfg.get("name"), mode=cfg.get("mode"), market=m, name=q["name"], side=side, price=px, qty=q["qty"], amount=round(amt), fee=round(fee),
                pnl=round(pnl), pnl_pct=round(pnl / q["cost"] * 100, 2), hold_days=round(held_d, 1),
                reason=[why] + (r.get("why") or [])[:3], score=r.get("score"))


def guard(cfg, st, now, prices):
    """5분 가격 점검: 보유 포지션의 손절·익절·수익 보호만 확인 (신호 판단은 10분마다 step 에서)."""
    trades = []
    if cfg["enabled"]:
        for m in list(st["positions"]):
            p = prices.get(m)
            if p is None:
                continue
            why, _ = price_exit(cfg, st["positions"][m], p)
            if why:
                trades.append(close(cfg, st, m, p, now, why + " · 5분 점검"))
    finish(cfg, st, now, trades, prices)
    st["last_guard"] = now.astimezone(KST).isoformat(timespec="minutes")
    return trades


def finish(cfg, st, now, trades, prices):
    iso = now.astimezone(KST).isoformat(timespec="minutes")
    st["trades"] = (st.get("trades", []) + trades)[-400:]
    eqv = st["cash"] + sum(pos_value(q, prices.get(m)) for m, q in st["positions"].items())
    st["equity"] = thin_equity(st.get("equity", []), iso, round(eqv), now, bool(trades))
    st["enabled"] = cfg["enabled"]
    st["config"] = cfg
    sells = [t for t in st["trades"] if t["side"] in ("SELL", "COVER")]
    st["summary"] = dict(equity=round(eqv), cash=round(st["cash"]), ret_pct=round((eqv / st["initial_cash"] - 1) * 100, 2),
                         n_trades=len(st["trades"]), n_sells=len(sells), win_rate=round(100 * sum(t["pnl"] > 0 for t in sells) / len(sells), 1) if sells else None,
                         realized=round(sum(t["pnl"] for t in sells)))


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
    b = f"[{t['bot']}] " if t.get("bot") else ""
    if t["side"] in ("BUY", "SHORT"):
        return f"{b}{SIDE_KO[t['side']]} {t['name']} {won(t['amount'])} @ {t['price']:,.4g} — {t['reason'][0]}"
    return f"{b}{SIDE_KO[t['side']]} {t['name']} @ {t['price']:,.4g} 손익 {t['pnl']:+,}원 ({t['pnl_pct']:+.2f}%) — {t['reason'][0]}"


# ---------------- 매매기록 내보내기 (CSV·TXT). 앱과 같은 열 구성
CSV_COLS = [("t", "시각"), ("bot", "봇"), ("mode", "모드"), ("side", "구분"), ("name", "코인"), ("market", "마켓"), ("price", "체결가"),
            ("qty", "수량"), ("amount", "금액(원)"), ("fee", "수수료(원)"), ("pnl", "손익(원)"), ("pnl_pct", "손익률(%)"),
            ("hold_days", "보유일"), ("score", "점수"), ("reason", "사유")]


def trades_csv(trades):
    import csv
    import io
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow([h for _, h in CSV_COLS])
    for t in trades:
        row = []
        for k, _ in CSV_COLS:
            v = t.get(k)
            if k == "side":
                v = SIDE_KO.get(v, v)
            elif k == "mode":
                v = MODES.get(v, v or "")
            elif k == "reason":
                v = " / ".join(v or [])
            row.append("" if v is None else v)
        w.writerow(row)
    return "\ufeff" + f.getvalue()          # BOM: 엑셀에서 한글이 깨지지 않게


def trades_txt(trades):
    return "\n".join(f"{t['t']} {trade_text(t)}" for t in trades) + "\n"

