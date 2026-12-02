"""실행 진입점:  python -m engine.run  [--no-notify] [--data docs/data]"""
from __future__ import annotations
import argparse
import json
import os
from datetime import datetime, timedelta, timezone

from . import upbit, derivs, macro, targets, notify, net
from .rules import Ctx, evaluate, status, fmt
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


def analyze_coin(entry, markets_by_id, candles, price, dv, macro_info, today_utc):
    mk = entry["market"]
    info = markets_by_id.get(mk, {})
    name = info.get("korean") or mk
    closed = upbit.closed_only(candles, today_utc)
    if len(closed) < 60:
        return dict(market=mk, name=name, error=f"일봉 데이터 부족({len(closed)}개)")
    weekly, monthly = ind.to_weekly(closed, today_utc), ind.to_monthly(closed, today_utc)
    x = Ctx(closed, weekly, monthly)
    is_btc = mk == "KRW-BTC"
    stop_on = entry.get("stop_enabled", not is_btc)   # BTC 는 모으는 코인이라 기본 손절 없음
    sigs = evaluate(name, x, price, entry.get("buy_price"), dv, stop_on, entry.get("stop_pct"), entry.get("tp_pct"))
    tgt = targets.compute(x, price or x.close, dv, macro_info)
    return dict(market=mk, name=name, ticker=info.get("ticker"), buy_price=entry.get("buy_price"),
                price=price, status=status(x), signals=[s.to_dict() for s in sigs],
                target=tgt, deriv_source=(dv or {}).get("source"), _sigs=sigs)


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

    results, notes = [], []
    for e in coins:
        mk = e["market"]
        candles = upbit.fetch_daily(mk, 400)
        ticker = mk.split("-")[1]
        dv = derivs.fetch(ticker)
        r = analyze_coin(e, by_id, candles, prices.get(mk), dv, macro_info, today_utc)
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
            r["notified_via"] = notify.send(title, notify.build_message(r["name"], fresh), 4 if any(s.side == "SELL" and s.rule_id in (1, 3) for s in fresh) else 3)
    # 오래된 키 정리
    state["sent"] = {k: v for k, v in sent.items() if now - datetime.fromisoformat(v) < timedelta(days=370)}

    out = dict(updated_at=now.astimezone(KST).isoformat(timespec="minutes"), close_basis="매일 09:00 KST 마감 일봉",
               macro={k: {n: dict(score=round(v[0], 2), note=v[1]) for n, v in d.items()} for k, d in macro_info.items()},
               errors=net.LOG[-20:], coins=results)
    save(os.path.join(a.data, "signals.json"), out)
    save(os.path.join(a.data, "state.json"), state)
    # 일별 목표가 이력 (하루 한 번 덮어씀)
    hist_path = os.path.join(a.data, "target_history.json")
    hist = load(hist_path, {})
    for r in results:
        t = r.get("target")
        if t:
            hist.setdefault(r["market"], {})[t["base_date"]] = {k: t[k] for k in ("close", "target_mid", "target_high", "target_low", "score", "stance")}
    save(hist_path, hist)
    print(f"완료: {len(results)}개 코인, 새 신호 {sum(len(r.get('new_signals', [])) for r in results)}건, 오류 {len(net.LOG)}건")
    return out


if __name__ == "__main__":
    main()
