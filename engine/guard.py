"""5분 점검 (모의투자). 10분 판단 사이 5분 시점에:
  - 모든 봇: 보유 포지션의 손절·추적 손절만 다시 확인
  - 단기(10분봉) 봇: 진행 중인 10분봉(잠정, 기준 +10점)으로 진입·청산까지 판단 — 급등 초입을 5분 일찍 잡기 위해

  python -m engine.guard --data docs/data --check   # 보유 포지션도 단기 봇도 없으면 종료 코드 1 (점검 생략)
  python -m engine.guard --data docs/data           # 거래가 없으면 파일을 바꾸지 않음
"""
from __future__ import annotations
import argparse
import os
import sys
from datetime import datetime, timezone

from . import upbit, notify, net, paper, movers
from .run import load, save, write_trade_csvs, MarketData


def held(doc, cfgs):
    out = []
    for cfg in cfgs:
        st = doc["bots"].get(cfg["id"])
        if st and st.get("reset_id") == cfg["reset_id"] and cfg["enabled"]:
            out += list(st.get("positions", {}))
    return sorted(set(out))


def short_step(a, doc, shorts, now):
    all_t = upbit.fetch_all_tickers() or []
    px = {t["market"]: t.get("trade_price") for t in all_t}
    names = {m["market"]: m.get("korean") or m["market"] for m in load(os.path.join(a.data, "markets.json"), [])}
    watch = [c["market"] for c in load(os.path.join(a.data, "watchlist.json"), {"coins": []}).get("coins", [])]
    hits = load(os.path.join(a.data, "movers.json"), {}).get("hits", [])
    md = MarketData(now, doc.setdefault("cache", {}))
    out = []
    for cfg in shorts:
        st = doc["bots"][cfg["id"]]
        try:
            out += paper.step(cfg, st, now, watch, hits, px, names, md, all_t, md.S)
        except Exception as ex:  # noqa
            net.LOG.append(f"5분 점검 단기 봇({cfg['name']}) 오류: {type(ex).__name__}: {ex}")
    return out


def main(argv=None, fetch=None, now=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="docs/data")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--no-notify", action="store_true")
    a = ap.parse_args(argv)
    cfgs = paper.configs(load(os.path.join(a.data, "paper_config.json"), {}))
    p_path = os.path.join(a.data, "paper.json")
    doc = paper.migrate(load(p_path, None))
    ms = held(doc, cfgs)
    shorts = [c for c in cfgs if c["mode"] == "short" and c["enabled"] and doc["bots"].get(c["id"], {}).get("reset_id") == c["reset_id"]]
    if a.check:
        print(f"보유 포지션 {len(ms)}개 · 단기 봇 {len(shorts)}개")
        return 0 if ms or shorts else 1
    if not ms and not shorts:
        return 0
    now = now or datetime.now(timezone.utc)
    trades = []
    if ms:
        prices = (fetch or upbit.fetch_tickers)(ms)
        m1 = None if fetch is not None else (lambda m, n: movers.to_bars(upbit.fetch_minutes(m, 1, n)))
        for cfg in cfgs:
            st = doc["bots"].get(cfg["id"])
            if not st or st.get("reset_id") != cfg["reset_id"]:
                continue
            trades += paper.guard(cfg, st, now, prices, m1)
    if shorts and fetch is None:                    # 단기 봇: 진행 중인 10분봉으로 한 번 더 판단
        trades += short_step(a, doc, shorts, now)
    if not trades:                                 # 거래가 없으면 파일을 저장하지 않음 (불필요한 커밋 방지)
        print("5분 점검: 거래 없음 (청산 없음)")
        return 0
    save(p_path, doc)
    write_trade_csvs(a.data, cfgs, doc["bots"])
    print(f"5분 점검: 거래 {len(trades)}건")
    if not a.no_notify:
        notify.send(f"모의투자 거래 {len(trades)}건 (5분 점검)", "\n".join(paper.trade_text(t) for t in trades), 3)
    if net.LOG:
        print("\n".join(net.LOG))
    return 0


if __name__ == "__main__":
    sys.exit(main())
