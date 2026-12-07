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
from . import catalog
from .rules import Ctx, evaluate, status

HORIZONS = (1, 3, 7, 14)
MAIN_H = 7          # 신뢰도(적중률) 판단 기준: 신호 7일 뒤
MIN_N = 3           # 이보다 적으면 '표본 적음'
WARMUP = 320        # 지표 계산용 과거 일봉 (150일 EMA·주봉·월봉 여유)
KEEP_DAYS = 7
MAX_DAYS = 5 * 366  # 분석 기간 상한 (5년)


def _ret(a, b):
    return None if a is None or b is None or not b else (a / b - 1) * 100


def run(market, start, end, name=None, today=None, fetch_daily=None, fetch_dv=None):
    today = today or datetime.now(timezone.utc).date()
    fetch_daily = fetch_daily or upbit.fetch_daily
    fetch_dv = fetch_dv or derivs.fetch
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    e = min(e, today - timedelta(days=1))                       # 마감된 일봉까지만
    s = max(s, e - timedelta(days=MAX_DAYS))                    # 최대 5년
    if s > e:
        return dict(error="분석 기간이 올바르지 않습니다 (시작일이 종료일보다 늦거나 오늘입니다).")
    candles = upbit.closed_only(fetch_daily(market, min((today - s).days + WARMUP, MAX_DAYS + WARMUP + 10)), today)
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
            code = catalog.code_of_signal(sg.rule_id, sg.key)
            if not code:
                continue
            events.append(dict(code=code, name=catalog.SIGNALS[code][1], side=sg.side, rule_id=sg.rule_id, date=str(d), price=c["c"], text=sg.text, fwd=fwd))
    period = [c for c in candles if s <= c["t"] <= e]
    if not period:
        return dict(error="선택한 기간에 일봉이 없습니다.")
    st = stats(events)
    active = _active(candles, name, dv)
    nxt = candles[-1]["t"] + timedelta(days=1)
    reg = catalog.regime(status(Ctx(candles, ind.to_weekly(candles, nxt), ind.to_monthly(candles, nxt))))
    return dict(market=market, name=name, start=str(period[0]["t"]), end=str(period[-1]["t"]),
                forecast=forecast(candles, events, active, st), regime=reg,
                prices=[[str(c["t"]), c["c"]] for c in period],
                baseline=_round(_ret(period[-1]["c"], period[0]["c"])),
                events=events, stats=st, deriv_source=(dv or {}).get("source"),
                note=f"신뢰도 = 신호가 난 날 종가 대비 {MAIN_H}일 뒤 가격이 신호 방향(매수=상승, 매도=하락)으로 움직인 비율. "
                     f"같은 신호는 실제 알림처럼 일정 기간 한 번만 셉니다. 표본이 {MIN_N}건 미만이면 신뢰하기 어렵습니다.")


FC_H = (1, 3, 7)        # 예측 기간(일)
FC_BASE_DAYS = 365      # 기본 분포: 최근 1년 일봉
FC_K = 5                # 신호 표본이 이 정도면 기본 분포와 반반 반영 (표본이 적을수록 기본 분포 쪽으로)
FC_RECENT = 3           # 최근 3일 안에 난 신호를 '현재 활성 신호'로 봄


def _active(candles, name, dv):
    """가장 최근 마감 일봉 기준 최근 FC_RECENT 일 동안 난 신호 (규칙, 방향) 목록."""
    out = {}
    for i in range(max(60, len(candles) - FC_RECENT), len(candles)):
        prefix, d = candles[:i + 1], candles[i]["t"]
        nxt = d + timedelta(days=1)
        x = Ctx(prefix, ind.to_weekly(prefix, nxt), ind.to_monthly(prefix, nxt))
        for sg in evaluate(name, x, None, None, _dv_upto(dv, str(d)), True, None, None, include_rule1=False):
            code = catalog.code_of_signal(sg.rule_id, sg.key)
            if code:
                out[code] = dict(code=code, name=catalog.SIGNALS[code][1], side=sg.side, date=str(d), text=sg.text,
                                 age_days=(candles[-1]["t"] - d).days)
    return list(out.values())


def _q(v, p):
    v = sorted(v)
    if not v:
        return None
    k = (len(v) - 1) * p
    f = int(k)
    return v[f] + (v[min(f + 1, len(v) - 1)] - v[f]) * (k - f)


def forecast(candles, events, active, st):
    """앞으로 1·3·7일 뒤 가격의 확률 범위.
    기본 = 최근 1년 h일 수익률 분포. 현재 활성 신호가 있으면, 그 규칙이 분석 기간에 신호 뒤 보인 h일 수익률을
    표본 수 n 에 따라 w = n/(n+K) 만큼 반영 (상승 확률은 가중 평균, 가격 범위는 평균 차이만큼 이동)."""
    last = candles[-1]
    closes = [c["c"] for c in candles[-(FC_BASE_DAYS + max(FC_H)):]]
    sig_ok = {r["code"]: r for r in st}
    used = [a for a in active if a["code"] in sig_ok]
    out = []
    for h in FC_H:
        base = [(closes[i + h] / closes[i] - 1) * 100 for i in range(len(closes) - h)]
        if len(base) < 20:
            continue
        cond = [e["fwd"][str(h)] for e in events for a in used
                if e.get("code") == a["code"] and e["fwd"][str(h)] is not None]
        n = len(cond)
        w = n / (n + FC_K) if n else 0.0
        pb = sum(1 for v in base if v > 0) / len(base)
        pc = sum(1 for v in cond if v > 0) / n if n else pb
        shift = w * (sum(cond) / n - sum(base) / len(base)) if n else 0.0
        q = {k: _q(base, p) + shift for k, p in (("p10", .1), ("p25", .25), ("p50", .5), ("p75", .75), ("p90", .9))}
        out.append(dict(h=h, p_up=_round(100 * ((1 - w) * pb + w * pc)), p_up_base=_round(100 * pb),
                        n_base=len(base), n_sig=n, weight=_round(w),
                        ret={k: _round(v) for k, v in q.items()},
                        price={k: last["c"] * (1 + v / 100) for k, v in q.items()}))
    return dict(base_date=str(last["t"]), price=last["c"], horizons=out,
                active=[dict(a, hit=sig_ok[a["code"]]["hit"], n=sig_ok[a["code"]]["n_eval"]) for a in used],
                active_unrated=[a for a in active if a["code"] not in sig_ok],
                active_all=active,
                note="과거 가격 움직임 분포와 현재 신호의 과거 성과로 낸 '확률 범위'이며 가격을 맞히는 예측이 아닙니다. "
                     "80% 범위 = 과거라면 10번 중 8번 정도 이 안에 있었을 범위.")


def _round(x):
    return None if x is None else round(x, 2)


def _dv_upto(dv, d):
    if not dv:
        return dv
    return dict(dv, funding_daily=[x for x in (dv.get("funding_daily") or []) if x[0] <= d],
                oi_daily=[x for x in (dv.get("oi_daily") or []) if x[0] <= d])


def stats(events):
    """신호별(매수·매도 신호표 코드): 건수, 7일 적중률, 1/3/7/14일 평균 '신호 방향' 수익률. 신뢰도 높은 순 정렬."""
    out = []
    for code in catalog.SIGNALS:
        ev = [x for x in events if x.get("code") == code]
        if not ev:
            continue
        side = catalog.SIGNALS[code][0]
        sgn = 1 if side == "BUY" else -1
        avg = {}
        for h in HORIZONS:
            v = [sgn * x["fwd"][str(h)] for x in ev if x["fwd"][str(h)] is not None]
            avg[str(h)] = _round(sum(v) / len(v)) if v else None
        m = [sgn * x["fwd"][str(MAIN_H)] for x in ev if x["fwd"][str(MAIN_H)] is not None]
        hit = _round(100 * sum(1 for v in m if v > 0) / len(m)) if m else None
        out.append(dict(code=code, name=catalog.SIGNALS[code][1], side=side, n=len(ev), n_eval=len(m), hit=hit, avg=avg,
                        enough=len(m) >= MIN_N, base=catalog.base_score(code)[0]))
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
