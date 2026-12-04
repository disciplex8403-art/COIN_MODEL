"""규칙 검증(백테스트): 지정 기간의 매일 마감 일봉마다 12개 규칙(규칙 1 제외)을 엔진과 똑같이 다시 평가해
신호가 난 뒤 가격이 신호 방향으로 움직였는지(1·3·7·14일 뒤)를 규칙별로 집계한다.

요청: 앱이 docs/data/bt/req_<id>.json 을 커밋 -> .github/workflows/backtest.yml 이 이 모듈을 실행
결과: docs/data/bt/<id>.json (7일 지나면 삭제)
"""
from __future__ import annotations
import argparse
import glob
import json
import os
from datetime import date, datetime, timedelta, timezone

from . import upbit, derivs, net
from . import indicators as ind
from .config import RULE_NAMES
from .rules import Ctx, evaluate

HORIZONS = (1, 3, 7, 14)
MAIN_H = 7          # 신뢰도(적중률) 판단 기준: 신호 7일 뒤
MIN_N = 3           # 이보다 적으면 '표본 적음'
WARMUP = 320        # 지표 계산용 과거 일봉 (150일 EMA·주봉·월봉 여유)
KEEP_DAYS = 7


def _ret(a, b):
    return None if a is None or b is None or not b else (a / b - 1) * 100


def run(market, start, end, name=None, today=None, fetch_daily=None, fetch_dv=None):
    today = today or datetime.now(timezone.utc).date()
    fetch_daily = fetch_daily or upbit.fetch_daily
    fetch_dv = fetch_dv or derivs.fetch
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    e = min(e, today - timedelta(days=1))                       # 마감된 일봉까지만
    if s > e:
        return dict(error="분석 기간이 올바르지 않습니다 (시작일이 종료일보다 늦거나 오늘입니다).")
    candles = upbit.closed_only(fetch_daily(market, min((today - s).days + WARMUP, 2500)), today)
    if len(candles) < 60:
        return dict(error=f"일봉 데이터가 부족합니다 ({len(candles)}개). 상장 후 60일이 지나야 분석할 수 있습니다.")
    dv = fetch_dv(market.split("-")[1])
    name = name or market
    seen, events = {}, []
    for i, c in enumerate(candles):
        d = c["t"]
        if d < s or d > e or i + 1 < 60:
            continue
        prefix = candles[:i + 1]
        nxt = d + timedelta(days=1)
        x = Ctx(prefix, ind.to_weekly(prefix, nxt), ind.to_monthly(prefix, nxt))
        for sg in evaluate(name, x, None, None, _dv_upto(dv, str(d)), True, None, None, include_rule1=False):
            prev = seen.get(sg.key)                             # 실제 알림처럼: 같은 신호는 ttl 안에 한 번만
            if prev and (d - prev).days * 24 < sg.ttl_hours:
                continue
            seen[sg.key] = d
            fwd = {str(h): _round(_ret(candles[i + h]["c"], c["c"]) if i + h < len(candles) else None) for h in HORIZONS}
            events.append(dict(rule_id=sg.rule_id, rule=sg.rule, side=sg.side, date=str(d), price=c["c"], text=sg.text, fwd=fwd))
    period = [c for c in candles if s <= c["t"] <= e]
    if not period:
        return dict(error="선택한 기간에 일봉이 없습니다.")
    return dict(market=market, name=name, start=str(period[0]["t"]), end=str(period[-1]["t"]),
                prices=[[str(c["t"]), c["c"]] for c in period],
                baseline=_round(_ret(period[-1]["c"], period[0]["c"])),
                events=events, stats=stats(events), deriv_source=(dv or {}).get("source"),
                note=f"신뢰도 = 신호가 난 날 종가 대비 {MAIN_H}일 뒤 가격이 신호 방향(매수=상승, 매도=하락)으로 움직인 비율. "
                     f"같은 신호는 실제 알림처럼 일정 기간 한 번만 셉니다. 표본이 {MIN_N}건 미만이면 신뢰하기 어렵습니다.")


def _round(x):
    return None if x is None else round(x, 2)


def _dv_upto(dv, d):
    if not dv:
        return dv
    return dict(dv, funding_daily=[x for x in (dv.get("funding_daily") or []) if x[0] <= d],
                oi_daily=[x for x in (dv.get("oi_daily") or []) if x[0] <= d])


def stats(events):
    """규칙·방향별: 건수, 7일 적중률, 1/3/7/14일 평균 '신호 방향' 수익률. 신뢰도 높은 순 정렬."""
    out = []
    for rid, rname in RULE_NAMES.items():
        if rid == 1:
            continue
        for side in ("BUY", "SELL"):
            ev = [x for x in events if x["rule_id"] == rid and x["side"] == side]
            if not ev:
                continue
            sgn = 1 if side == "BUY" else -1
            avg = {}
            for h in HORIZONS:
                v = [sgn * x["fwd"][str(h)] for x in ev if x["fwd"][str(h)] is not None]
                avg[str(h)] = _round(sum(v) / len(v)) if v else None
            m = [sgn * x["fwd"][str(MAIN_H)] for x in ev if x["fwd"][str(MAIN_H)] is not None]
            hit = _round(100 * sum(1 for v in m if v > 0) / len(m)) if m else None
            out.append(dict(rule_id=rid, rule=rname, side=side, n=len(ev), n_eval=len(m), hit=hit, avg=avg,
                            enough=len(m) >= MIN_N))
    out.sort(key=lambda r: (r["enough"], r["hit"] if r["hit"] is not None else -1, r["avg"][str(MAIN_H)] or -1e9), reverse=True)
    return out


def process(data_dir, today=None, now=None):
    """대기 중인 요청을 모두 처리하고, 오래된 결과를 지운다. 처리한 요청 id 목록을 돌려준다."""
    bt = os.path.join(data_dir, "bt")
    os.makedirs(bt, exist_ok=True)
    now = now or datetime.now(timezone.utc)
    markets = {m["market"]: m for m in _load(os.path.join(data_dir, "markets.json"), [])}
    done = []
    for p in sorted(glob.glob(os.path.join(bt, "req_*.json"))):
        req = _load(p, {})
        rid = os.path.basename(p)[4:-5]
        net.LOG.clear()
        try:
            mk = req["market"]
            res = run(mk, req["start"], req["end"], (markets.get(mk) or {}).get("korean"), today=today)
        except Exception as ex:  # noqa: 요청이 잘못돼도 다른 요청은 계속 처리
            res = dict(error=f"분석 실패: {type(ex).__name__}: {ex}")
        res.update(id=rid, request=req, generated_at=now.astimezone(timezone(timedelta(hours=9))).isoformat(timespec="minutes"))
        if net.LOG and "error" not in res:
            res["warnings"] = [x for x in net.LOG if "bybit" not in x and "binance" not in x][-5:]
        with open(os.path.join(bt, f"{rid}.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, default=str)
        os.remove(p)
        done.append(rid)
    for p in glob.glob(os.path.join(bt, "*.json")):    # id 앞부분 = 요청 시각(ms). 체크아웃 시 파일 시각은 새로 찍히므로 id로 판단
        b = os.path.basename(p)
        ts = b.split("-")[0].split(".")[0]
        if not b.startswith("req_") and ts.isdigit() and now.timestamp() - int(ts) / 1000 > KEEP_DAYS * 86400:
            os.remove(p)
    return done


def _load(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa
        return default


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="docs/data")
    a = ap.parse_args()
    print("처리한 요청:", process(a.data))
