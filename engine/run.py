"""실행 진입점:  python -m engine.run  [--no-notify] [--data docs/data]"""
from __future__ import annotations
import argparse
import json
import os
import time
from datetime import date, datetime, timedelta, timezone

from . import upbit, derivs, macro, targets, notify, net, movers, paper, backtest
from .rules import Ctx, evaluate, status, fmt
from . import catalog
from . import strategy
from . import indicators as ind

KST = timezone(timedelta(hours=9))


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa
        return default


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)


def dv_upto(dv, d):
    """파생 데이터를 날짜 d(YYYY-MM-DD)까지로 자른다 (과거 시점 재평가용)."""
    if not dv:
        return dv
    return dict(dv, funding_daily=[x for x in (dv.get("funding_daily") or []) if x[0] <= d],
                oi_daily=[x for x in (dv.get("oi_daily") or []) if x[0] <= d])


RECENT_DAYS = 3


def recent_events(name, closed, live_sigs, price_sigs, entry, dv, stop_on, today_utc, days=RECENT_DAYS):
    """최근 days 개 마감봉(+오늘 장중)에서 '실제로 발생한' 신호를 모아 신호(코드)별 가장 최근 것만 남긴다."""
    events = []
    n = len(closed)
    for k in range(days):
        prefix = closed[:n - k]
        if len(prefix) < 60:
            break
        d = prefix[-1]["t"]
        nxt = d + timedelta(days=1)
        xk = Ctx(prefix, ind.to_weekly(prefix, nxt), ind.to_monthly(prefix, nxt))
        for sg in evaluate(name, xk, None, entry.get("buy_price"), dv_upto(dv, str(d)), stop_on,
                           entry.get("stop_pct"), entry.get("tp_pct"), include_rule1=False):
            events.append(dict(code=sg.code, side=sg.side, date=str(d), stage="close", text=sg.text))
    for sg in live_sigs:
        events.append(dict(code=sg.code, side=sg.side, date=str(today_utc), stage="live", text=sg.text))
    for sg in price_sigs:
        events.append(dict(code=sg.code, side=sg.side, date=str(today_utc), stage="price", text=sg.text))
    latest = {}
    for e in sorted(events, key=lambda e: (e["date"], e["stage"] == "close"), reverse=True):
        if e["code"]:
            latest.setdefault(e["code"], e)         # 신호마다 가장 최근 것만
    out = []
    for e in latest.values():
        e = dict(e, name=catalog.SIGNALS[e["code"]][1], base=catalog.base_score(e["code"])[0],
                 age_days=(today_utc - timedelta(days=1) - date.fromisoformat(e["date"])).days if e["stage"] == "close" else 0)
        out.append(e)
    return sorted(out, key=lambda e: (e["date"], e["base"]), reverse=True)


def score_items(recent, hits, market, now_ms, hours=3):
    """매수·매도 점수 계산 입력: 최근 일봉 신호 + 이 코인의 최근 10분봉 신호."""
    items = [dict(code=e["code"], stage=e["stage"], age_days=e.get("age_days", 0)) for e in recent]
    for h in hits or []:
        if h.get("market") == market and now_ms - h.get("t", 0) <= hours * 3600e3:
            c = catalog.code_of_hit(h)
            if c:
                items.append(dict(code=c, stage=h.get("stage", "close"), age_min=(now_ms - h["t"]) / 60e3))
    return items


def analyze_coin(entry, markets_by_id, candles, price, dv, macro_info, today_utc, cached_target=None):
    mk = entry["market"]
    info = markets_by_id.get(mk, {})
    name = info.get("korean") or mk
    closed = upbit.closed_only(candles, today_utc)
    forming = [c for c in candles if c["t"] >= today_utc]
    if len(closed) < 60:
        return dict(market=mk, name=name, error=f"일봉 데이터 부족({len(closed)}개)")
    weekly, monthly = ind.to_weekly(closed, today_utc), ind.to_monthly(closed, today_utc)
    x = Ctx(closed, weekly, monthly)
    is_btc = mk == "KRW-BTC"
    stop_on = entry.get("stop_enabled", not is_btc)   # BTC 는 모으는 코인이라 기본 손절 없음
    args = (entry.get("buy_price"), dv, stop_on, entry.get("stop_pct"), entry.get("tp_pct"))
    # 1) 마감 확정 신호 (규칙 2~12, 마감된 일봉)
    sigs = evaluate(name, x, price, *args, include_rule1=False)
    for sg in sigs:
        sg.stage = "close"
    # 2) 장중 신호: 진행 중인 오늘 봉(현재가 반영)까지 포함해 규칙 2~12를 평가 (미확정)
    if forming:
        xl = Ctx(closed + forming[-1:], weekly, monthly)
        live = evaluate(name, xl, price, *args, include_rule1=False)
        for sg in live:
            sg.stage = "live"
            sg.key = "i|" + sg.key
            sg.text += " [장중 현재가 기준·마감 시 달라질 수 있음]"
        sigs += live
    # 3) 규칙 1: 현재가 기준
    r1 = evaluate(name, x, price, *args, include_rule1=True)
    for sg in r1:
        if sg.rule_id == 1:
            sg.stage = "price"
            sigs.append(sg)
    live_sigs = [sg for sg in sigs if sg.stage == "live"]
    price_sigs = [sg for sg in sigs if sg.stage == "price"]
    rules_state = recent_events(name, closed, live_sigs, price_sigs, entry, dv, stop_on, today_utc)
    # 목표가·지지·저항: 09:00 마감 기준으로 하루 한 번 고정
    tgt = cached_target or targets.compute(x, x.close, dv, macro_info)
    return dict(market=mk, name=name, ticker=info.get("ticker"), buy_price=entry.get("buy_price"),
                price=price, status=status(x), signals=[s.to_dict() for s in sigs],
                target=tgt, recent=rules_state, deriv_source=(dv or {}).get("source"), _sigs=sigs)


class MarketData:
    """봇·즐겨찾기 점수용 시세 (한 번 실행 안에서는 코인별로 한 번만 받음). cache: 날짜별 '전날까지 일봉 매수점수' 저장소."""

    def __init__(self, now, cache=None, S=None, fetch_daily=None, fetch_minutes=None):
        self.now, self.cache, self.S = now, cache if cache is not None else {}, S or strategy.load()
        self._fd = fetch_daily or (lambda m: upbit.fetch_daily(m, 200))
        self._fm = fetch_minutes or upbit.fetch_minutes
        self._d, self._h4, self._m10 = {}, {}, {}

    def daily(self, m):
        if m not in self._d:
            time.sleep(0.1)                     # 업비트 시세 요청 한도 여유
            self._d[m] = self._fd(m) or []
        return self._d[m]

    def btc(self):
        return self.daily("KRW-BTC")

    def h4(self, m):
        if m not in self._h4:
            bars = movers.to_bars(self._fm(m, 240, 200))
            for b in bars:
                b["d"] = datetime.fromtimestamp(b["t"], timezone.utc).date()
            self._h4[m] = bars
        return self._h4[m]

    def _raw10(self, m):
        if m not in self._m10:
            self._m10[m] = movers.to_bars(self._fm(m, 10, 200))
        return self._m10[m]

    def m10(self, m):
        """마감된 10분봉만."""
        ts = self.now.timestamp()
        return [b for b in self._raw10(m) if b["t"] + 600 <= ts]

    def m10_live(self, m, min_elapsed=4):
        """마감된 봉 + 진행 중인 봉(거래량은 10분 기준으로 환산). 진행 4분 미만이면 None."""
        ts = self.now.timestamp()
        raw = self._raw10(m)
        cur = [b for b in raw if b["t"] <= ts < b["t"] + 600]
        if not cur:
            return None
        el = (ts - cur[-1]["t"]) / 60
        if el < min_elapsed:
            return None
        k = 10 / el
        live = dict(cur[-1], v=cur[-1]["v"] * k, val=cur[-1].get("val", 0) * k)
        return [b for b in raw if b["t"] + 600 <= ts] + [live]

    def m1(self, m, n=30):
        """1분봉 (손절가 도달 확인용, 시간순)."""
        return movers.to_bars(self._fm(m, 1, n))

    def closed_daily(self, m):
        return upbit.closed_only(self.daily(m), self.now.date())

    def closed_h4(self, m):
        ts = self.now.timestamp()
        return [b for b in self.h4(m) if b["t"] + 4 * 3600 <= ts]

    def daily_closed_score(self, m):
        """어제까지 마감된 일봉 기준 장기 매수점수 (단기 봇의 추세 필터). 전략표가 바뀌면 다시 계산."""
        today = str(self.now.date())
        ver = f"4|{self.S.get('research', '')}"
        c = self.cache.get(m)
        if c and c.get("date") == today and c.get("v") == ver:
            return c["buy"]
        d = self.closed_daily(m)
        h4 = [b for b in self.h4(m) if b["d"] < self.now.date()]
        e = strategy.long_eval(d, h4, upbit.closed_only(self.btc(), self.now.date()), self.S)
        self.cache[m] = dict(date=today, v=ver, buy=e["buy"], sell=e["sell"])
        return e["buy"]


def v2_judge(v, th):
    L, S = v["long"], v["short"]
    out = []
    if L["buy"] >= th["long"]["buy_th"] and L["buy"] > L["sell"]:
        out.append(("LBUY", 24, f"장기 매수 구간: 매수점수 {L['buy']:g} (매도 {L['sell']:g})", L["buy_on"]))
    if L["sell"] >= th["long"]["sell_th"] and L["sell"] >= L["buy"]:
        out.append(("LSELL", 24, f"장기 매도 구간: 매도점수 {L['sell']:g} (매수 {L['buy']:g})", L["sell_on"]))
    if v.get("setup") is not None:                 # 단기: 셋업 방식 (점수표 대신)
        for x in v["setup"]["fired"]:
            if x.get("block") or (x.get("dl_min") and v.get("daily_closed", 0) < x["dl_min"]):
                continue
            side = "롱" if x["dir"] > 0 else "숏"
            out.append((f"SET{x['dir']}", 2, f"단기 {side} 셋업: {x['name']} (검증 승률 {x['win']}%, 평균 {x['avg']:+g}%)", []))
        return out
    if S["up"] >= th["short"]["up_th"] and S["up"] > S["down"] and v.get("daily_closed", 0) >= th["long"]["short_daily_min"]:
        out.append(("SUP", 2, f"단기 상방 진입 조건: 10분봉 상방 {S['up']:g} · 일봉 매수점수 {v['daily_closed']:g}", S["up_on"]))
    if S["down"] >= th["short"]["down_th"] and S["down"] > S["up"]:
        out.append(("SDN", 2, f"단기 하방: 10분봉 하방 {S['down']:g}", S["down_on"]))
    return out


def v2_alerts(results, sent, now, a):
    """즐겨찾기 코인이 새 전략표 기준(장기 매수·매도 / 단기 상방·하방)에 들어오면 알림 (장기 하루 1번, 단기 2시간 1번)."""
    msgs = []
    for r in results:
        v = r.get("v2")
        if not v:
            continue
        for lv, ttl, text, on in v2_judge(v, v["th"]):
            k = f"V2|{r['market']}|{lv}"
            t = sent.get(k)
            if t and now - datetime.fromisoformat(t) < timedelta(hours=ttl):
                continue
            sent[k] = now.isoformat()
            names = ", ".join(f"{x['name']}({x['w']:g})" for x in on if x["w"] > 0)
            msgs.append(f"{r['name']} — {text}" + (f"\n  {names}" if names else ""))
    if msgs and not a.no_notify:
        notify.send(f"즐겨찾기 전략 신호 {len(msgs)}건", "\n\n".join(msgs), 3)
    return msgs


def run_paper(a, now, coins, hits, all_t, prices, by_id, md=None):
    """모든 모의투자 봇 실행. paper.json = {bots: {id: 상태}, cache: 공유 일봉 점수, order: [...]}"""
    cfgs = paper.configs(load(os.path.join(a.data, "paper_config.json"), {}))
    p_path = os.path.join(a.data, "paper.json")
    doc = paper.migrate(load(p_path, None))
    px = {t["market"]: t.get("trade_price") for t in (all_t or [])}
    for m, v in (prices or {}).items():
        if px.get(m) is None and isinstance(v, (int, float)):
            px[m] = v
    names = {m: (i.get("korean") or m) for m, i in by_id.items()}
    cache = {m: v for m, v in doc.get("cache", {}).items() if v.get("date") == str(now.date())}   # 오늘 것만 유지
    md = md or MarketData(now, cache)
    md.cache = cache if md.cache is None else md.cache
    watch = [c["market"] for c in coins]
    bots, all_trades = {}, []
    for cfg in cfgs:
        st = doc["bots"].get(cfg["id"])
        if not st or st.get("reset_id") != cfg["reset_id"]:
            st = paper.fresh_state(cfg, now)
        st.pop("cache", None)
        try:
            all_trades += paper.step(cfg, st, now, watch, hits, px, names, md, all_t, md.S)
        except Exception as ex:  # noqa: 봇 하나가 실패해도 다른 봇은 계속
            net.LOG.append(f"모의투자 봇({cfg['name']}) 오류: {type(ex).__name__}: {ex}")
        bots[cfg["id"]] = st
    doc = dict(bots=bots, order=[c["id"] for c in cfgs], cache=md.cache, last_run=now.astimezone(KST).isoformat(timespec="minutes"))
    save(p_path, doc)
    write_trade_csvs(a.data, cfgs, bots)
    if all_trades and not a.no_notify:
        notify.send(f"모의투자 거래 {len(all_trades)}건", "\n".join(paper.trade_text(t) for t in all_trades), 3)
    return all_trades


def write_trade_csvs(data, cfgs, bots):
    """매매기록 파일 (GitHub 에서도 바로 열람·다운로드 가능): 봇별 CSV. 삭제된 봇의 파일은 지움."""
    keep = {f"paper_trades_{c['id']}.csv" for c in cfgs}
    for fn in os.listdir(data):
        if fn.startswith("paper_trades_") and fn.endswith(".csv") and fn not in keep and fn != "paper_trades.csv":
            os.remove(os.path.join(data, fn))
    for cfg in cfgs:
        if cfg["id"] not in bots:
            continue
        path = os.path.join(data, f"paper_trades_{cfg['id']}.csv")
        text = paper.trades_csv(bots[cfg["id"]].get("trades", []))
        if load_text(path) != text:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)


def load_text(path):
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()
    except OSError:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="docs/data")
    ap.add_argument("--no-notify", action="store_true")
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    today_utc = now.date()
    wl = load(os.path.join(a.data, "watchlist.json"), {"coins": []})
    coins = wl.get("coins", [])
    state = load(os.path.join(a.data, "state.json"), {"sent": {}})
    mk_path = os.path.join(a.data, "markets.json")
    markets = upbit.fetch_markets() if (not os.path.exists(mk_path) or now.hour == 0) else None
    if markets:
        save(mk_path, markets)
    markets = markets or load(mk_path, [])
    by_id = {m["market"]: m for m in markets}

    need = [c["market"] for c in coins] + ["KRW-BTC", "USDT-BTC", "KRW-USDT"]
    prices = upbit.fetch_tickers(sorted(set(need)))
    macro_info = macro.collect(prices, os.path.join(a.data, "macro_manual.json"))

    hist_path = os.path.join(a.data, "target_history.json")
    hist = load(hist_path, {})
    results, notes = [], []
    for e in coins:
        mk = e["market"]
        candles = upbit.fetch_daily(mk, 400)
        ticker = mk.split("-")[1]
        dv = derivs.fetch(ticker)
        closed_dates = [c["t"] for c in upbit.closed_only(candles, today_utc)]
        base = str(closed_dates[-1]) if closed_dates else None
        cached = hist.get(mk, {}).get(base, {}).get("full") if base else None
        r = analyze_coin(e, by_id, candles, prices.get(mk), dv, macro_info, today_utc, cached)
        results.append(r)

    # 알림 (중복 방지)
    sent = state.setdefault("sent", {})
    for r in results:
        sigs = r.pop("_sigs", [])
        fresh = []
        for s in sigs:
            k = f"{r['market']}|{s.key}"
            t = sent.get(k)
            if t and now - datetime.fromisoformat(t) < timedelta(hours=s.ttl_hours):
                continue
            fresh.append(s)
            sent[k] = now.isoformat()
        r["new_signals"] = [s.to_dict() for s in fresh]
        if fresh and not a.no_notify:
            title = f"{r['name']} ({r['market'].split('-')[1]}) 신호 {len(fresh)}건"
            r["notified_via"] = notify.send(title, notify.build_message(r["name"], fresh), 4 if any(s.side == "SELL" and (s.rule_id == 1 or s.stage == "close") for s in fresh) else 3)
    # 특이 코인: 거래대금 상위 N개 10분봉 스캔 (점수표 80점↑ / 4구간) + 상장 예정
    mv_path = os.path.join(a.data, "movers.json")
    prev_mv = load(mv_path, {})
    ts = now.timestamp()
    all_t = upbit.fetch_all_tickers([m["market"] for m in markets])
    p_doc = paper.migrate(load(os.path.join(a.data, "paper.json"), None))
    md = MarketData(now, {m: v for m, v in p_doc.get("cache", {}).items() if v.get("date") == str(now.date())})
    hits = movers.scan(all_t, by_id, md, md.S, ts)
    for h in hits:                                  # 특이 코인에 일봉 매수점수(어제까지)도 표시 — 단기 봇의 매수 조건
        try:
            h["daily"] = md.daily_closed_score(h["market"])
        except Exception:  # noqa
            pass
    new_hits = []
    for h in hits:
        k = "SCAN|" + movers.hit_key(h)
        if k not in sent:
            sent[k] = now.isoformat()
            new_hits.append(h)
    keep = {movers.hit_key(h): h for h in (prev_mv.get("hits") or []) if h.get("kind") == "strat" and ts * 1000 - h.get("t", 0) < movers.KEEP_HOURS * 3600e3}
    for h in hits:
        k = movers.hit_key(h)
        old = keep.get(k)
        if old:                             # 이미 잡힌 것: 처음 감지 시각 유지, 점수·단계가 그대로면 기존 기록 유지 (매 실행 커밋 방지)
            if old.get("score") == h.get("score") and old.get("stage") == h.get("stage"):
                continue
            h["t"] = old["t"]
        keep[k] = h
    if new_hits and not a.no_notify:
        notify.send(f"특이 코인 {len(new_hits)}건", "\n\n".join(movers.alert_text(h) for h in new_hits), 4)
    listings = movers.fetch_listings(net.get_json, ts) if movers.LISTINGS_ON_SERVER else []
    if listings is None:
        listings = prev_mv.get("listings") or []
    new_ls = [x for x in listings if f"LIST|{x['id']}" not in sent and (not x["start"] or x["start"]["t"] > ts * 1000)]
    for x in new_ls:
        sent[f"LIST|{x['id']}"] = now.isoformat()
    if new_ls and not a.no_notify:
        notify.send(f"상장 예정 {len(new_ls)}건", "\n\n".join(movers.listing_text(x) for x in new_ls), 4)
    mv = dict(updated_at=now.astimezone(KST).isoformat(timespec="minutes"), bar_min=movers.BAR_MIN, top_n=movers.TOP_N, kind="strat",
              th=dict(up=md.S["short"]["up_th"], down=md.S["short"]["down_th"], live_extra=movers.LIVE_EXTRA),
              hits=sorted(keep.values(), key=lambda h: h["t"], reverse=True), new=[movers.hit_key(h) for h in new_hits],
              listings=listings)
    save(mv_path, mv)
    # 즐겨찾기 코인: 새 전략표 점수 (장기 매수·매도 + 10분봉 상방·하방)
    for r in results:
        if r.get("error"):
            continue
        try:
            m = r["market"]
            r["v2"] = dict(long=strategy.long_eval(md.daily(m), md.h4(m), md.btc(), md.S), short=strategy.m10_eval(md.m10(m), md.S),
                           daily_closed=md.daily_closed_score(m), th=dict(long=md.S["long"], short=md.S["short"]))
            if md.S["short"].get("setups"):
                b10 = md.m10(m)
                se = strategy.setup_eval(b10, md.S)
                se["r2h"] = (b10[-1]["c"] / b10[-13]["c"] - 1) * 100 if b10 and len(b10) > 13 else None
                ds, b24, bup = r["v2"]["daily_closed"], paper.btc_r24(md), paper.btc_up(md)
                btr, b1h = paper.btc_more(md)
                r["v2"]["setup"] = dict(fired=[dict(name=x["name"], dir=x["dir"], win=x["win"], avg=x["avg"], dl_min=(x.get("filter") or {}).get("dl_min"),
                                                    filter=x.get("filter_label"), block=paper.setup_block(dict(allow_short=True), x, x.get("filter") or {}, ds, se, b24, bup, btr, b1h))
                                               for x in se["fired"]], v24=se["v24"])
        except Exception as ex:  # noqa
            net.LOG.append(f"전략 점수 계산 실패({r['market']}): {type(ex).__name__}")
    v2_alerts(results, sent, now, a)
    # 모의투자 봇 (실패해도 신호 저장은 계속)
    try:
        run_paper(a, now, coins, mv["hits"], all_t, prices, by_id, md)
    except Exception as ex:  # noqa
        net.LOG.append(f"모의투자 봇 오류: {type(ex).__name__}: {ex}")
    # 오래된 키 정리
    state["sent"] = {k: v for k, v in sent.items()
                     if now - datetime.fromisoformat(v) < (timedelta(days=2) if k.startswith("SCAN|") else timedelta(days=370))}

    out = dict(updated_at=now.astimezone(KST).isoformat(timespec="minutes"), close_basis="매일 09:00 KST 마감 일봉",
               macro={k: {n: dict(score=round(v[0], 2), note=v[1]) for n, v in d.items()} for k, d in macro_info.items()},
               errors=net.LOG[-20:], coins=results)
    # 코인별 매수점수·매도점수 (일봉 신호 + 이 코인의 최근 10분봉 신호, 추세 국면 반영)
    for r in results:
        if not r.get("error"):
            r["score"] = catalog.coin_score(score_items(r.get("recent", []), mv["hits"], r["market"], ts * 1000), catalog.regime(r.get("status")))
    save(os.path.join(a.data, "signals.json"), out)
    save(os.path.join(a.data, "state.json"), state)
    # 일별 목표가 이력 (하루 한 번 덮어씀)
    for r in results:
        t = r.get("target")
        if t:
            slot = hist.setdefault(r["market"], {}).setdefault(t["base_date"], {})
            if "full" not in slot:      # 그날 처음 계산한 값을 고정
                slot.update({k: t[k] for k in ("close", "target_mid", "target_high", "target_low", "score", "stance")})
                slot["full"] = t
    save(hist_path, hist)
    print(f"완료: {len(results)}개 코인, 새 신호 {sum(len(r.get('new_signals', [])) for r in results)}건, 오류 {len(net.LOG)}건")
    return out


if __name__ == "__main__":
    main()
