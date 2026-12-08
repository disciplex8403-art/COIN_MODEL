"""5분 가격 점검 (모의투자). 10분 판단 사이에 보유 포지션의 손절·익절·수익 보호만 다시 확인한다.

  python -m engine.guard --data docs/data --check   # 보유 포지션이 없으면 종료 코드 1 (점검 생략)
  python -m engine.guard --data docs/data           # 현재가 확인 → 조건이 맞으면 청산. 거래가 없으면 파일을 바꾸지 않음
신호 판단·신규 매수는 하지 않는다 (10분봉이 아직 안 끝난 중간 시점이라 신호는 노이즈가 많음).
"""
from __future__ import annotations
import argparse
import os
import sys
from datetime import datetime, timezone

from . import upbit, notify, net, paper
from .run import load, save, write_trade_csvs


def held(doc, cfgs):
    out = []
    for cfg in cfgs:
        st = doc["bots"].get(cfg["id"])
        if st and st.get("reset_id") == cfg["reset_id"] and cfg["enabled"]:
            out += list(st.get("positions", {}))
    return sorted(set(out))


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
    if a.check:
        print(f"보유 포지션 {len(ms)}개")
        return 0 if ms else 1
    if not ms:
        return 0
    prices = (fetch or upbit.fetch_tickers)(ms)
    now = now or datetime.now(timezone.utc)
    trades = []
    for cfg in cfgs:
        st = doc["bots"].get(cfg["id"])
        if not st or st.get("reset_id") != cfg["reset_id"]:
            continue
        trades += paper.guard(cfg, st, now, prices)
    if not trades:                                 # 거래가 없으면 파일을 저장하지 않음 (불필요한 커밋 방지)
        print("5분 점검: 청산 없음")
        return 0
    save(p_path, doc)
    write_trade_csvs(a.data, cfgs, doc["bots"])
    print(f"5분 점검: 청산 {len(trades)}건")
    if not a.no_notify:
        notify.send(f"모의투자 거래 {len(trades)}건 (5분 점검)", "\n".join(paper.trade_text(t) for t in trades), 3)
    if net.LOG:
        print("\n".join(net.LOG))
    return 0


if __name__ == "__main__":
    sys.exit(main())
