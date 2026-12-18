"""모의투자 봇 (사이버머니). 엔진이 10분마다 실행될 때 한 번씩 판단하고, 그 사이 5분 시점에 가격만 점검(guard)한다.

점수는 docs/data/strategy.json 의 조건별 배점을 '합산'한다 (켜진 조건 배점의 합, 0~100). 배점은 연구(engine/research.py) 결과.
모드
  long  (매집·추세 올라타기): 일봉+4시간봉 조건. 후보 = 보유 + 즐겨찾기 + 거래대금 상위 20 + 최근 3시간 특이 코인.
        매수: 장기 매수점수 ≥ 기준(전략표 기준, 100점 배점) 이고 매수점수 > 매도점수 → 한 코인 몫(총자산 × 비중)의 1/3 씩, 최대 3번 나눠 삼
              (추가 매수: 하루 이상 지나고, 직전 매수가보다 5%↓ 이거나 매수점수가 기준+10 이상).
        매도: 매도점수 ≥ 기준(전략표 기준) 이고 매도점수 ≥ 매수점수 / 손절(평균가 대비 −20%) / 추적 손절(수익 중 최고가 대비 −15%) / 최대 120일.
  short (단기매매 10분봉): 후보 = 보유 + 거래대금 상위 30 + 즐겨찾기 + 최근 60분 특이 코인.
        매수(롱): 전날까지 일봉 매수점수 ≥ 기준(daily_min) (추세가 살아 있는 코인) + 10분봉 상방점수 ≥ 55 + 상방 > 하방.
                  (연구: 10분봉 상승 신호만 보고 사면 평균 손해, 일봉 추세가 받쳐 줄 때만 이익)
        숏(허용 시): 10분봉 하방점수 ≥ 기준 + 하방 > 상방.
        청산: 손절 −5% · 추적 손절(+5% 넘은 뒤 최고점 대비 −5%) · 반대 점수 ≥ 기준(진입 30분 안에는 반대 조건 2개 이상일 때만) · 최대 12시간.
        08:50~09:20(일봉이 바뀌는 시간)에는 새로 진입하지 않음.
단기 셋업 v4 (2026-12-14):
        손절은 점검 사이 1분봉으로 확인해 손절가(갭이면 그 시가)에 체결 — 거래소에 걸어 둔 손절 주문처럼, 검증(research)과 같은 기준.
        셋업 필터(숏 차단 · BTC 같은 방향 · 정배열·유동성)는 검증에서 고른 것만 씀. 거래대금 30억↑ · 한 번에 새 진입 2개 ·
        같은 방향 3개 · 하루 −3%면 그날 진입 중단 · 손절한 코인 6시간 재진입 금지.
숏(공매도, allow_short): 업비트 현물에는 없지만 모의로만 지원. 진입 금액(증거금)만큼 현금을 묶고 레버리지·대여 수수료는 계산하지 않는다.
설정: docs/data/paper_config.json (앱에서 저장)  /  상태·기록: docs/data/paper.json
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone

from . import strategy as SG
from . import indicators as ind

KST = timezone(timedelta(hours=9))
CFG_V = 3           # 설정 형식 (점수 방식·배점 단위가 바뀌면 올림 → 예전 기준값은 새 기본값으로 바꿈)
MODES = {"long": "매집·추세 올라타기", "short": "단기매매(10분봉)"}
DEFAULTS = dict(enabled=True, allow_short=False, initial_cash=10_000_000, pos_pct=20, max_pos=5, stop_loss=20.0, take_profit=0.0,
                trail=15.0, max_hold_days=120, buy_score=48, sell_score=25, daily_min=24, reset_id="init", v=CFG_V, th_ver="")
MODE_DEFAULTS = {
    "long": dict(DEFAULTS),
    "short": dict(DEFAULTS, pos_pct=10, stop_loss=5.0, take_profit=0.0, trail=5.0, max_hold_days=0.5, buy_score=55, sell_score=20, daily_min=24),
}
STRAT_KEYS = ("stop_loss", "take_profit", "trail", "max_hold_days", "buy_score", "sell_score", "daily_min")
LIMITS = dict(initial_cash=(100_000, 10_000_000_000), pos_pct=(1, 100), max_pos=(1, 20), stop_loss=(0.5, 50), take_profit=(0, 200),
              trail=(0.5, 50), max_hold_days=(0.05, 365), buy_score=(1, 100), sell_score=(1, 100), daily_min=(0, 100))
MAX_BOTS = 10
FEE = 0.0005        # 업비트 수수료 0.05%
SLIP = 0.001        # 체결 미끄러짐 0.1% (시장가 가정)
MIN_ORDER = 5000    # 업비트 최소 주문 금액
COOLDOWN_H = 6      # 판 코인은 6시간 동안 다시 사지 않음 (단기 2시간)
SHORT_COOLDOWN_H = 2
TOP_LONG, TOP_SHORT = 20, 30
MOVE_SHORT = 15           # 단기: 거래대금 상위 밖에서도 오늘 등락 폭 상위 15개 (조용하던 코인의 급등·급락)
CAND_HIT_HOURS = 3
SHORT_CAND_MIN = 60
SHORT_GRACE_MIN = 30
SHORT_BLOCK_KST = ((8, 58), (9, 3))      # 일봉이 바뀌는 09:00 직전·직후 5분만 (신호가 아주 강하면 예외)
LIVE_EXTRA = 10           # 진행 중인 10분봉(잠정)으로 진입할 때는 기준 + 10점 (최대 100점)
CHASE_MAX = 8.0           # 2시간에 이미 ±8% 넘게 움직였으면 그 방향으로 새로 진입하지 않음 (눌림목 재출발만 예외)
                          #   연구: 2시간 +8% 뒤 거래량 폭발은 60분 뒤 평균 하락(단기 과열 반전) — 늦은 추격은 고점 매수
TRANCHES = 3
# 단기 셋업 v4 (2026-12-14) — 실전 모의 기록에서 드러난 문제 보완
SETUP_MIN_VAL = 3e9       # 셋업 진입은 24시간 거래대금 30억↑ 코인만 (슬리피지)
MAX_NEW_RUN = 2           # 한 번 판단에서 새 진입 최대 2개 (같은 분에 3개 숏 → 현금 0원이 됐던 문제)
MAX_SAME_SIDE = 2         # 같은 방향(롱/숏) 동시 보유 최대 2개 (로직표 12-16: 한쪽 쏠림 방지)
DAY_LOSS = 3.0            # 단기 봇: 오늘(09:00 KST 기준) 시작 자산 대비 −3%면 그날 새 진입 중단
STOP_COOLDOWN_H = 6       # 손절한 코인은 6시간 동안 다시 들어가지 않음 (같은 코인 연속 손절 방지)
M1_MAX = 200              # 손절 확인용 1분봉 최대 개수
BE_LOCK = 0.2             # 본전 방어 손절선: 진입가 대비 +0.2% (셋업 청산 '추세+본전': +4% 닿으면 켜짐)
REGIME = dict(long_min=-2.0, short_max=2.0)   # BTC 레짐 (research.REGIME 과 같음)
# 로직표 12-16 공통 규칙
BTC_1H = 1.5              # BTC 1시간 등락이 진입 반대 방향으로 1.5% 넘으면 보류 (research.BTC_1H)
VOL_BAND = (10.0, 70.0)   # 24시간 변동폭 이 범위 밖은 진입 안 함 (research.VOL_BAND)
VOL_SIZE = ((25.0, 1.0), (50.0, 0.7), (70.0, 0.4))   # 24시간 변동폭 ~25% 100% · ~50% 70% · ~70% 40% 비중
DAY_STOPS = 2             # 오늘 손절 2번이면 6시간 동안 새 진입 중단
STOP_PAUSE_H = 6
STABLE = {"USDT", "USDC", "USDS", "USD1", "DAI", "TUSD", "PYUSD", "USDE"}
SIDE_KO = {"BUY": "매수", "SELL": "매도", "SHORT": "숏 진입", "COVER": "숏 청산"}


def in_block(now):
    k = now.astimezone(KST)
    return SHORT_BLOCK_KST[0] <= (k.hour, k.minute) < SHORT_BLOCK_KST[1]


def strat_defaults(mode, S=None):
    """기준 점수 기본값 = 전략표(strategy.json)의 기준. 배점이 100점 단위라 연구 결과가 바뀌면 기준도 같이 바뀐다."""
    S = S or SG.load()
    if mode == "short":
        return dict(buy_score=S["short"]["up_th"], sell_score=S["short"]["down_th"], daily_min=S["long"]["short_daily_min"])
    return dict(buy_score=S["long"]["buy_th"], sell_score=S["long"]["sell_th"], daily_min=S["long"]["short_daily_min"])


def config(raw, mode=None):
    """봇 하나의 설정 (모드별 기본값 + 범위 제한). 예전 형식(v<2)의 점수·청산 기준은 새 기본값으로 바꾼다."""
    raw = raw or {}
    mode = mode or raw.get("mode") or "long"
    mode = mode if mode in MODES else "long"
    old = int(raw.get("v") or 1) < CFG_V
    S = SG.load()
    sd = strat_defaults(mode, S)
    c = dict(MODE_DEFAULTS[mode], **sd, mode=mode, id=str(raw.get("id") or "bot1"), name=str(raw.get("name") or "봇 1")[:20])
    # 전략표(배점)가 다시 검증돼 바뀌면 점수 기준(매수·매도·일봉 최소)도 새 기준으로 — 배점과 기준은 한 쌍
    stale = raw.get("th_ver") != S.get("research")
    for k, v in raw.items():
        if k not in DEFAULTS or k in ("v", "th_ver") or (old and k in STRAT_KEYS) or (stale and k in sd):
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
    c["v"] = CFG_V
    c["th_ver"] = S.get("research")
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


def pos_value(q, p):
    """포지션 평가액. 롱 = 수량 × 현재가, 숏 = 증거금 + (진입가 − 현재가) × 수량."""
    p = p or q["entry"]
    if q.get("side") == "SHORT":
        return q["collateral"] + (q["entry"] - p) * q["qty"]
    return q["qty"] * p


def top_markets(all_t, n, n_move=0):
    """거래대금 상위 n (+ 오늘 등락 폭 상위 n_move, 24시간 거래대금 10억↑). 스테이블코인 제외."""
    tk = [t for t in (all_t or []) if t.get("market", "").startswith("KRW-") and t["market"].split("-")[1] not in STABLE]
    tk.sort(key=lambda t: -(t.get("acc_trade_price_24h") or 0))
    out = [t["market"] for t in tk[:n]]
    mv = sorted([t for t in tk[n:] if (t.get("acc_trade_price_24h") or 0) >= 1e9], key=lambda t: -abs(t.get("signed_change_rate") or 0))
    return out + [t["market"] for t in mv[:n_move]]


def _names(lst):
    return ", ".join(f"{x['name']}({x['w']:g})" for x in lst if x["w"] > 0) or "없음"


def candidates(cfg, st, now, watch, hits, all_t):
    short = cfg.get("mode") == "short"
    now_ms = now.timestamp() * 1000
    win = SHORT_CAND_MIN if short else CAND_HIT_HOURS * 60
    recent = []
    for h in sorted(hits, key=lambda h: -h.get("t", 0)):
        if now_ms - h.get("t", 0) <= win * 60e3 and h["market"] not in recent:
            recent.append(h["market"])
    tops = top_markets(all_t, TOP_SHORT, MOVE_SHORT) if short else top_markets(all_t, TOP_LONG)
    return list(dict.fromkeys(list(st["positions"]) + list(watch) + recent + tops))


def setup_block(cfg, x, flt, ds, se, b24, bup=None, btr=None, b1h=None):
    """셋업이 켜졌어도 진입하지 않는 이유 (없으면 None). 필터는 검증(research.setup_keep)과 같은 규칙.
    b24 = BTC 24시간 등락(%), bup = BTC 10분봉 EMA20 상승 중인지, btr = BTC EMA20 vs EMA60 (1/−1), b1h = BTC 1시간 등락(%).
    se: v24(24시간 변동폭) · r2h(2시간 등락) · lock · trend."""
    d = x["dir"]
    v24, r2h = se.get("v24"), se.get("r2h")
    if d < 0 and not cfg.get("allow_short"):
        return "이 봇은 숏 꺼짐"
    if d < 0 and (b24 or 0) > REGIME["short_max"] and bup:
        return f"BTC 강세 중 숏 금지 (24시간 {b24:+.1f}% · EMA20 상승)"
    if b1h is not None and d * b1h < -BTC_1H:
        return f"BTC 1시간 {b1h:+.1f}% 급변 (진입 반대 방향)"
    if v24 is not None and not (VOL_BAND[0] <= v24 <= VOL_BAND[1]):
        return f"24시간 변동폭 {v24}% (진입은 {VOL_BAND[0]:g}~{VOL_BAND[1]:g}%만)"
    if flt.get("dl_max") is not None and (ds or 0) > flt["dl_max"]:
        return f"일봉 매수점수 {ds:g} > {flt['dl_max']:g} (강세 코인 숏 금지)"
    if flt.get("v24_max") and v24 is not None and v24 > flt["v24_max"]:
        return f"24시간 변동폭 {v24}% > {flt['v24_max']:g}%"
    if flt.get("r2h_max") is not None and (r2h or 0) > flt["r2h_max"]:
        return f"2시간 등락 {r2h:+.1f}% > +{flt['r2h_max']:g}% (추격·반등 진행 중)"
    if flt.get("b24_min") is not None and (b24 is None or b24 < flt["b24_min"]):
        return f"BTC 24시간 {'확인 실패' if b24 is None else f'{b24:+.1f}%'} < {flt['b24_min']:+g}%"
    if flt.get("b24_max") is not None and (b24 is None or b24 > flt["b24_max"]):
        return f"BTC 24시간 {'확인 실패' if b24 is None else f'{b24:+.1f}%'} > {flt['b24_max']:+g}%"
    if flt.get("btr") and btr != flt["btr"]:
        return "BTC 10분봉 " + ("정배열(EMA20>EMA60) 아님" if flt["btr"] > 0 else "역배열(EMA20<EMA60) 아님")
    if flt.get("dl_min") and (ds or 0) < flt["dl_min"]:
        return f"일봉 매수점수 {ds:g} < {flt['dl_min']}"
    if flt.get("v24_min") and (se["v24"] or 0) < flt["v24_min"]:
        return f"24시간 변동폭 {se['v24']}% < {flt['v24_min']}%"
    if flt.get("lock") and x["dir"] < 0 and se.get("lock"):
        return "숏 차단 필터 (EMA20 위 · RSI 65↑ · 거래량 3배 중 하나)"
    if flt.get("btc") and (b24 is None or x["dir"] * b24 < 0):
        return "BTC 24시간 흐름이 반대 방향" + (f" ({b24:+.1f}%)" if b24 is not None else " (확인 실패)")
    if flt.get("regime") and not regime_ok(x["dir"], b24, bup):
        return ("BTC 레짐 미달 (롱: BTC 24시간 −2%↑ 또는 EMA20 상승)" if x["dir"] > 0 else "BTC 레짐 미달 (숏: BTC 24시간 +2% 이하)") + \
            (f" · 지금 {b24:+.1f}%" if b24 is not None else " · BTC 확인 실패")
    if flt.get("trend") and not (se.get("trend") or {}).get(x["dir"]):
        return "10분봉 " + ("정배열" if x["dir"] > 0 else "역배열") + "·거래대금 100억 미달"
    return None


def setup_row(cfg, m, md, S):
    """단기 봇(셋업 방식) 후보 한 줄: 켜진 셋업 · 봇이 실제로 들어갈 수 있는지 · 이유."""
    bars = md.m10(m)
    se = SG.setup_eval(bars, S)
    ds = md.daily_closed_score(m)
    b24 = btc_r24(md) if se["fired"] else None
    bup = btc_up(md) if se["fired"] else None
    btr, b1h = btc_more(md) if se["fired"] else (None, None)
    r2h = (bars[-1]["c"] / bars[-13]["c"] - 1) * 100 if bars and len(bars) > 13 else None
    at_ = ind.atr([x["h"] for x in bars], [x["l"] for x in bars], [x["c"] for x in bars]) if bars and len(bars) > 15 else [None]
    atr_pct = at_[-1] / bars[-1]["c"] * 100 if at_[-1] and bars[-1]["c"] else None
    se["r2h"] = r2h
    why, ok_l, ok_s, names = [], False, False, []
    for x in se["fired"]:
        flt, side = x.get("filter") or {}, "롱" if x["dir"] > 0 else "숏"
        block = setup_block(cfg, x, flt, ds, se, b24, bup, btr, b1h)
        names.append(dict(name=x["name"], dir=x["dir"], ok=block is None))
        why.append(f"{side} 셋업 '{x['name']}' — " + (f"진입 대상 · 청산: {x.get('exit_label') or SG.EXITS[x['exit']]['label']}" if block is None else f"켜졌지만 진입 안 함 ({block})"))
        ok_l |= block is None and x["dir"] > 0
        ok_s |= block is None and x["dir"] < 0
    if not se["fired"]:
        why.append("켜진 셋업 없음 — 셋업이 나올 때까지 대기")
    need = [x for x in (S["short"].get("setups") or []) if (x.get("filter") or {}).get("dl_min")]
    why.append(f"일봉 매수점수(어제까지) {ds:g}점" + (f" — 롱 셋업 '{need[0]['name']}'은 {need[0]['filter']['dl_min']}점↑ 코인만" if need else ""))
    if se["v24"] is not None:
        why.append(f"24시간 변동폭 {se['v24']}%" + (f" · 2시간 등락 {r2h:+.1f}%" if r2h is not None else ""))
    return dict(score=100 if (ok_l or ok_s) else 0, buy=100 if ok_l else 0, sell=100 if ok_s else 0, daily=ds, why=why,
                setups=se["fired"], set_names=names, ema20=se["ema20"], v24=se["v24"], r2h=r2h,
                lock=se.get("lock"), trend=se.get("trend"), b24=b24, bup=bup, btr=btr, b1h=b1h, atr=atr_pct)


def evaluate(cfg, m, md, S, held=False):
    """후보 한 코인 점수. md: 시세 공급자 (daily, closed_daily, h4, closed_h4, btc, m10, m10_live, daily_closed_score)."""
    if cfg.get("mode") == "short" and (S.get("short") or {}).get("setups"):
        return setup_row(cfg, m, md, S)
    if cfg.get("mode") == "short":
        e = SG.m10_eval(md.m10(m), S)
        lb = md.m10_live(m) if hasattr(md, "m10_live") else None
        el = SG.m10_eval(lb, S) if lb else None
        ds = md.daily_closed_score(m)
        why = [f"10분봉 상방 {e['up']:g}점: {_names(e['up_on'])}", f"10분봉 하방 {e['down']:g}점: {_names(e['down_on'])}"]
        if el:
            why.append(f"진행 중인 10분봉(잠정) 상방 {el['up']:g} · 하방 {el['down']:g}")
        why.append(f"일봉 매수점수(어제까지) {ds:g}점 (롱 진입은 {cfg['daily_min']:g}점↑ 코인만)")
        if e.get("r24") is not None:
            why.append(f"24시간 등락 {e['r24']:+.1f}%")
        r2h = (el or e).get("r2h")
        if r2h is not None:
            why.append(f"2시간 등락 {r2h:+.1f}%" + (" — 추격 금지 구간" if abs(r2h) >= CHASE_MAX else ""))
        se = SG.setup_eval(md.m10(m), S)
        if se["fired"]:
            why.insert(0, "셋업: " + ", ".join(f"{x['name']}({'롱' if x['dir'] > 0 else '숏'}, 승률 {x.get('win')}%)" for x in se["fired"]))
        pb_up = any(x["code"] == "M_PULLBACK" for x in e["up_on"] + (el["up_on"] if el else []))
        pb_dn = any(x["code"] == "M_PULLBACK" for x in e["down_on"] + (el["down_on"] if el else []))
        return dict(score=e["up"], buy=e["up"], sell=e["down"], daily=ds, why=why, n_up=len(e["up_on"]), n_down=len(e["down_on"]),
                    r2h=r2h, pb_up=pb_up, pb_dn=pb_dn, setups=se["fired"], ema20=se["ema20"], v24=se["v24"],
                    live_up=el["up"] if el else None, live_down=el["down"] if el else None,
                    n_up_live=len(el["up_on"]) if el else 0, n_down_live=len(el["down_on"]) if el else 0)
    closed = SG.long_eval(md.closed_daily(m), md.closed_h4(m), md.btc(), S) if hasattr(md, "closed_daily") else None
    live = SG.long_eval(md.daily(m), md.h4(m), md.btc(), S)
    c = closed or live
    buy = max(c["buy"], live["buy"])               # 매수는 장중(잠정) 신호도 반영 — 돌파 당일 바로 올라타기
    why = [f"매수점수 {buy:g}: {_names(live['buy_on'] if live['buy'] > c['buy'] else c['buy_on'])}" + (" (장중 잠정)" if live["buy"] > c["buy"] else ""),
           f"매도점수 {c['sell']:g}: {_names(c['sell_on'])} (마감된 일봉 기준)"]
    row = dict(score=buy, buy=buy, sell=c["sell"], why=why)
    if held:                                       # 보유 중이면 10분봉 흐름도 봄 (급등 중엔 점수로 팔지 않음)
        try:
            row["m10_up"] = SG.m10_eval(md.m10(m), S)["up"]
        except Exception:  # noqa
            row["m10_up"] = 0
    return row


def step(cfg, st, now, watch, hits, prices, names, md, all_t=None, S=None):
    """봇 하나 한 번 판단. md: 시세 공급자. 돌려주는 값: 이번에 생긴 거래 목록."""
    S = S or SG.load()
    short = cfg.get("mode") == "short"
    iso = now.astimezone(KST).isoformat(timespec="minutes")
    pos = st["positions"]
    m1 = getattr(md, "m1", None)
    rows = []
    for m in candidates(cfg, st, now, watch, hits, all_t):
        p = prices.get(m)
        row = dict(market=m, name=names.get(m, m), price=p, held=m in pos)
        if p is None:
            row.update(score=None, why=["현재가 없음"])
        else:
            try:
                row.update(evaluate(cfg, m, md, S, held=m in pos))
            except Exception as ex:  # noqa: 한 코인 실패가 전체를 막지 않게
                row.update(score=None, why=[f"분석 실패: {type(ex).__name__}"])
        rows.append(row)
    st["candidates"] = sorted(rows, key=lambda r: -((r.get("buy") or 0) - (r.get("sell") or 0)) if r.get("score") is not None else 999)
    by = {r["market"]: r for r in rows}
    trades = []

    def equity():
        return st["cash"] + sum(pos_value(q, prices.get(mm)) for mm, q in pos.items())

    def cooled(m):
        ls = st.get("last_sell", {}).get(m)
        lst = st.get("last_stop", {}).get(m)
        if short and lst and now - datetime.fromisoformat(lst) < timedelta(hours=STOP_COOLDOWN_H):
            return False
        return not ls or now - datetime.fromisoformat(ls) >= timedelta(hours=SHORT_COOLDOWN_H if short else COOLDOWN_H)

    B, Sl = cfg["buy_score"], cfg["sell_score"]
    if cfg["enabled"]:
        # 1) 청산
        for m in list(pos):
            q, p = pos[m], prices.get(m)
            if p is None:
                continue
            is_short = q.get("side") == "SHORT"
            why, fill = check_stop(cfg, q, now, m1, m)
            if why:
                trades.append(close(cfg, st, m, fill, now, why, by.get(m)))
                continue
            why, g = price_exit(cfg, q, p)
            held_d = (now - datetime.fromisoformat(q["t"])).total_seconds() / 86400
            r = by.get(m, {})
            b, s = r.get("buy"), r.get("sell")
            st_ = q.get("style")
            if not why and st_ == "mr" and r.get("ema20") is not None and (1 if not is_short else -1) * (p - r["ema20"]) >= 0:
                why = f"평균선 복귀: 10분봉 EMA20 {r['ema20']:.4g} 도달 (현재 {g:+.1f}%)"
            ex_ = q.get("exit") or {}
            if not why and st_ and ex_.get("early_h") and held_d * 24 >= ex_["early_h"]:
                pk_ = ((q["entry"] - q.get("trough", q["entry"])) / q["entry"] if is_short else q.get("peak", q["entry"]) / q["entry"] - 1) * 100
                if pk_ < ex_["early_min"]:
                    why = f"조기 정리: {ex_['early_h']:g}시간 안에 +{ex_['early_min']:g}% 못 감 (최고 {pk_:+.1f}%, 현재 {g:+.1f}%)"
            if not why and st_ and held_d * 24 >= q.get("max_h", 2):
                why = f"보유 시간 만료: {held_d * 24:.1f}시간 (현재 {g:+.1f}%)"
            if not why and b is not None and not st_:
                if short:
                    n_against = r.get("n_up" if is_short else "n_down", 0)
                    grace = held_d * 1440 < SHORT_GRACE_MIN and n_against < 2
                    if not grace and not is_short and s >= Sl and s > b:
                        why = f"하방 신호: 10분봉 하방 {s:g}점 ≥ {Sl:g} (현재 {g:+.1f}%)"
                    elif not grace and is_short and b >= B and b > s:
                        why = f"상방 신호: 10분봉 상방 {b:g}점 ≥ {B:g} (현재 {g:+.1f}%)"
                else:
                    # 점수로 파는 건: 하루 이상 보유 + 매도점수 > 매수점수(마감 일봉 기준) + 지금 10분봉이 급등 중이 아닐 때
                    surging = (r.get("m10_up") or 0) >= S["short"]["up_th"]
                    if not is_short and s >= Sl and s > b and held_d >= 1 and not surging:
                        why = f"매도점수 {s:g} ≥ {Sl:g} (매수 {b:g}) (현재 {g:+.1f}%)"
                    elif is_short and b >= B and b > s and held_d >= 1:
                        why = f"매수점수 {b:g} ≥ {B:g} (현재 {g:+.1f}%)"
            if not why and held_d >= cfg["max_hold_days"]:
                why = f"보유 기간 만료: {held_d * 24:.1f}시간 (현재 {g:+.1f}%)" if cfg["max_hold_days"] < 2 else f"보유 기간 만료: {held_d:.1f}일 (현재 {g:+.1f}%)"
            if why:
                trades.append(close(cfg, st, m, p, now, why, r))
        # 2) 매수 (롱) — 점수 높은 순
        eq = equity()
        slot = eq * cfg["pos_pct"] / 100
        sets_mode = short and bool((S.get("short") or {}).get("setups"))
        if sets_mode:                                           # 단기: 검증으로 고른 셋업으로 진입 (롱·숏), 셋업별 청산 방식
            val24 = {t["market"]: t.get("acc_trade_price_24h") or 0 for t in (all_t or [])}
            halt = day_halt(st, now, equity()) or stop_paused(st, now)
            n_new = 0
            for r in sorted([r for r in rows if r.get("setups")], key=lambda r: -max(x.get("win") or 0 for x in r["setups"])):
                m = r["market"]
                if halt or n_new >= MAX_NEW_RUN:
                    break
                if m in pos or len(pos) >= cfg["max_pos"] or not cooled(m) or in_block(now):
                    continue
                if val24 and val24.get(m, 0) < SETUP_MIN_VAL:     # 거래대금 30억 미만 (시세 목록이 있을 때만 확인)
                    continue
                for x in sorted(r["setups"], key=lambda x: -(x.get("win") or 0)):
                    flt = x.get("filter") or {}
                    if setup_block(cfg, x, flt, r.get("daily") or 0, r, r.get("b24"), r.get("bup"), r.get("btr"), r.get("b1h")):
                        continue
                    if sum(1 for q_ in pos.values() if (q_.get("side") == "SHORT") == (x["dir"] < 0)) >= MAX_SAME_SIDE:
                        continue
                    ex = dict(x["exit_p"], label=x.get("exit_label")) if x.get("exit_p") else dict(SG.EXITS[x["exit"]])
                    if ex.get("sl_atr"):                                  # ATR 기준 손절: 진입 때 이 코인 10분봉 ATR% × 배수 (범위 제한)
                        mul, lo, hi = ex["sl_atr"]
                        ex["stop_loss"] = round(min(max(mul * (r.get("atr") or 0), lo), hi), 2)
                        ex["label"] = ex["label"] + f" → 이번 손절 {ex['stop_loss']:g}%"
                    if x["dir"] < 0 and ex.get("stop_loss", 0) > SG.SHORT_SL_CAP:   # 숏 손절 상한 7%
                        ex = dict(ex, stop_loss=SG.SHORT_SL_CAP, label=(ex.get("label") or "") + f" → 숏 손절 상한 {SG.SHORT_SL_CAP:g}%")
                    budget = min(st["cash"], slot * vol_size(r.get("v24")) * (SG.SHORT_SIZE if x["dir"] < 0 else 1.0))
                    if budget < MIN_ORDER:
                        break
                    side = "BUY" if x["dir"] > 0 else "SHORT"
                    px = r["price"] * (1 + SLIP if x["dir"] > 0 else 1 - SLIP)
                    fee = budget * FEE
                    qty = (budget - fee) / px
                    st["cash"] -= budget
                    base_q = dict(name=r["name"], qty=qty, entry=px, cost=budget, t=iso, score=r["score"], reason=r["why"], style=x["exit"], setup=x["name"],
                                  max_h=ex["max_h"], exit={k_: ex.get(k_) for k_ in ("stop_loss", "take_profit", "trail", "be", "be_lock", "trail_at", "early_h", "early_min")})
                    pos[m] = dict(base_q, side="SHORT", collateral=budget - fee, trough=px) if side == "SHORT" else dict(base_q, tl=iso, pl=px, n=1, peak=px)
                    first = f"셋업 '{x['name']}' ({'롱' if x['dir'] > 0 else '숏'}) · 검증 승률 {x.get('win')}%, 평균 {x.get('avg')}% · 청산: {ex['label']}"
                    pos[m]["chk"] = int(now.timestamp())
                    trades.append(dict(t=iso, bot=cfg.get("name"), mode=cfg.get("mode"), market=m, name=r["name"], side=side, price=px, qty=qty,
                                       amount=round(budget - fee), fee=round(fee), reason=[first] + r["why"], score=r["score"]))
                    n_new += 1
                    break
        for r in sorted([r for r in rows if r.get("score") is not None and not sets_mode], key=lambda r: -(r["buy"] - r["sell"])):
            m, b, s = r["market"], r["buy"], r["sell"]
            q = pos.get(m)
            if q and q.get("side") == "SHORT":
                continue
            if short:
                if q or len(pos) >= cfg["max_pos"] or not cooled(m) or r.get("daily", 0) < cfg["daily_min"]:
                    continue
                lu, ld = r.get("live_up"), r.get("live_down")
                if b >= B and b > s:
                    first = f"10분봉 상방 {b:g}점 ≥ {B:g} + 일봉 매수점수 {r['daily']:g} ≥ {cfg['daily_min']:g}"
                    strong = b >= min(100, B + LIVE_EXTRA)
                elif lu is not None and lu >= min(100, B + LIVE_EXTRA) and lu > (ld or 0):
                    first = f"진행 중인 10분봉(잠정) 상방 {lu:g}점 ≥ {min(100, B + LIVE_EXTRA):g} + 일봉 매수점수 {r['daily']:g} ≥ {cfg['daily_min']:g}"
                    strong = True
                else:
                    continue
                if in_block(now) and not strong:
                    continue
                if (r.get("r2h") or 0) >= CHASE_MAX and not r.get("pb_up"):
                    continue                                        # 이미 크게 오른 뒤 추격 금지
                budget = min(st["cash"], slot)
            else:
                if not (b >= B and b > s):
                    continue
                if q:                                                   # 추가 매수 (분할 매집)
                    n = q.get("n", 1)
                    days = (now - datetime.fromisoformat(q.get("tl", q["t"]))).total_seconds() / 86400
                    if n >= TRANCHES or days < 1 or not (r["price"] <= q.get("pl", q["entry"]) * 0.95 or b >= B + 10):
                        continue
                    first = f"추가 매수 {n + 1}/{TRANCHES}: 매수점수 {b:g} ≥ {B:g}" + (" · 직전 매수가보다 5%↓" if r["price"] <= q.get("pl", q["entry"]) * 0.95 else "")
                else:
                    if len(pos) >= cfg["max_pos"] or not cooled(m):
                        continue
                    first = f"매수 1/{TRANCHES}: 매수점수 {b:g} ≥ {B:g} (매도 {s:g})"
                budget = min(st["cash"], slot / TRANCHES)
            if budget < MIN_ORDER:
                continue
            px = r["price"] * (1 + SLIP)
            fee = budget * FEE
            qty = (budget - fee) / px
            st["cash"] -= budget
            if q:
                tot = q["qty"] + qty
                q.update(entry=(q["entry"] * q["qty"] + px * qty) / tot, qty=tot, cost=q["cost"] + budget, n=q.get("n", 1) + 1, tl=iso, pl=px)
            else:
                pos[m] = dict(name=r["name"], qty=qty, entry=px, cost=budget, t=iso, tl=iso, pl=px, n=1, peak=px, score=r["score"], reason=r["why"])
            trades.append(dict(t=iso, bot=cfg.get("name"), mode=cfg.get("mode"), market=m, name=r["name"], side="BUY", price=px, qty=qty,
                               amount=round(budget - fee), fee=round(fee), reason=[first] + r["why"], score=r["score"]))
        # 3) 숏 진입 (허용한 봇만)
        if cfg.get("allow_short") and not (short and (S.get("short") or {}).get("setups")):
            eq = equity()
            for r in sorted([r for r in rows if r.get("score") is not None], key=lambda r: -(r["sell"] - r["buy"])):
                m, b, s = r["market"], r["buy"], r["sell"]
                if m in pos or len(pos) >= cfg["max_pos"] or not cooled(m):
                    continue
                if short:
                    ld, lu = r.get("live_down"), r.get("live_up")
                    if s >= Sl and s > b:
                        first = f"10분봉 하방 {s:g}점 ≥ {Sl:g} (상방 {b:g})"
                    elif ld is not None and ld >= min(100, Sl + LIVE_EXTRA) and ld > (lu or 0):
                        first = f"진행 중인 10분봉(잠정) 하방 {ld:g}점 ≥ {min(100, Sl + LIVE_EXTRA):g}"
                    else:
                        continue
                    if in_block(now) and s < min(100, Sl + LIVE_EXTRA) and (ld or 0) < min(100, Sl + LIVE_EXTRA):
                        continue
                    if (r.get("r2h") or 0) <= -CHASE_MAX and not r.get("pb_dn"):
                        continue                                    # 이미 크게 내린 뒤 숏 추격 금지
                else:
                    if not (s >= Sl + 15 and b < Sl / 2):
                        continue
                    first = f"매도점수 {s:g} ≥ {Sl + 15:g} · 매수점수 {b:g} (하락 쪽)"
                budget = min(st["cash"], eq * cfg["pos_pct"] / 100 / (1 if short else TRANCHES))
                if budget < MIN_ORDER:
                    continue
                px = r["price"] * (1 - SLIP)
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


def day_halt(st, now, eq):
    """단기 봇 하루 손실 한도: 오늘(09:00 KST 기준) 처음 판단할 때 자산을 기억하고, −DAY_LOSS% 아래면 True (그날 새 진입 중단)."""
    day = str((now.astimezone(KST) - timedelta(hours=9)).date())
    d0 = st.get("day0")
    if not d0 or d0[0] != day:
        st["day0"] = d0 = [day, round(eq)]
    return eq <= d0[1] * (1 - DAY_LOSS / 100)


def be_armed(cfg, q):
    """본전 방어가 켜졌는지: 셋업 청산에 be(%)가 있고 최고 수익이 그 이상이었으면 True."""
    be = {**cfg, **(q.get("exit") or {})}.get("be")
    if not be:
        return False
    pk = (q["entry"] - q.get("trough", q["entry"])) / q["entry"] * 100 if q.get("side") == "SHORT" else (q.get("peak", q["entry"]) / q["entry"] - 1) * 100
    return pk >= be


def vol_size(v24):
    """24시간 변동폭(%)에 따른 투입 비중 (로직표 12-16 비중표). 범위 밖은 진입 자체를 막으므로 여기선 1."""
    for hi, k in VOL_SIZE:
        if v24 is None or v24 <= hi:
            return k
    return VOL_SIZE[-1][1]


def stop_paused(st, now):
    """오늘(09:00 KST 기준) 손절이 DAY_STOPS 번 이상이면 마지막 손절 뒤 STOP_PAUSE_H 시간 동안 새 진입 중단."""
    day = (now.astimezone(KST) - timedelta(hours=9)).date()
    today = [datetime.fromisoformat(t) for t in st.get("stops", []) if (datetime.fromisoformat(t).astimezone(KST) - timedelta(hours=9)).date() == day]
    return len(today) >= DAY_STOPS and now - max(today) < timedelta(hours=STOP_PAUSE_H)


def stop_level(cfg, q):
    """손절선 (가격, 기준 %). 본전 방어가 켜지면 진입가 +0.2% (숏은 −0.2%)."""
    sl = {**cfg, **(q.get("exit") or {})}["stop_loss"]
    if be_armed(cfg, q):
        bl = (q.get("exit") or {}).get("be_lock")
        bl = BE_LOCK if bl is None else bl
        return (q["entry"] * (1 - bl / 100) if q.get("side") == "SHORT" else q["entry"] * (1 + bl / 100)), -bl
    return (q["entry"] * (1 + sl / 100) if q.get("side") == "SHORT" else q["entry"] * (1 - sl / 100)), sl


def stop_fill(cfg, q, bars, since):
    """점검 사이(1분봉)에 손절가를 건드렸는지 확인 → 체결가 (거래소에 걸어 둔 손절 주문처럼).
    지난 점검 뒤 새로 시작한 봉이 손절가 너머에서 열렸으면(갭) 그 시가, 아니면 손절가. 안 건드렸으면 None.
    research.py 검증도 손절가 그대로 체결로 계산하므로, 실전 모의와 검증이 같은 기준이 된다."""
    lvl, _ = stop_level(cfg, q)
    short = q.get("side") == "SHORT"
    for b in bars or []:
        if b["t"] + 60 <= since:                     # 지난 점검 전에 끝난 봉
            continue
        if short and b["h"] >= lvl:
            return max(lvl, b["o"]) if b["t"] >= since else lvl
        if not short and b["l"] <= lvl:
            return min(lvl, b["o"]) if b["t"] >= since else lvl
    return None


def bar_exit(cfg, q, b, fresh):
    """1분봉 하나로 청산 조건 확인 (검증 research.short_sim 과 같은 순서: 손절·본전 → 익절 → 최고가 갱신 → 추적).
    fresh: 이 봉이 지난 점검 뒤에 시작했는지 (그래야 갭 시가 체결을 씀). (이유, 체결가) 또는 (None, None)."""
    c = {**cfg, **(q.get("exit") or {})}
    short = q.get("side") == "SHORT"
    e = q["entry"]
    lvl, sl = stop_level(cfg, q)                                   # 1) 손절 / 본전 방어 (앞선 봉까지의 최고 수익 기준)
    if (short and b["h"] >= lvl) or (not short and b["l"] <= lvl):
        px = (max(lvl, b["o"]) if short else min(lvl, b["o"])) if fresh else lvl
        g = ((e - px) / e if short else px / e - 1) * 100
        if sl < 0:
            return f"본전 방어: 손절선 {lvl:.4g}(진입가 +{-sl:g}%) 도달 (1분봉 확인, 체결 {g:+.1f}%)", px
        return f"손절: 손절가 {lvl:.4g} 도달 (1분봉 확인, 체결 {g:+.1f}% · 기준 −{sl:g}%)", px
    tp = c.get("take_profit") or 0                                 # 2) 익절 (걸어 둔 지정가처럼)
    if tp:
        tpx = e * (1 - tp / 100) if short else e * (1 + tp / 100)
        if (short and b["l"] <= tpx) or (not short and b["h"] >= tpx):
            px = (min(tpx, b["o"]) if short else max(tpx, b["o"])) if fresh else tpx
            g = ((e - px) / e if short else px / e - 1) * 100
            return f"익절: 목표가 {tpx:.4g} 도달 (1분봉 확인, 체결 {g:+.1f}% · 기준 +{tp:g}%)", px
    if short:                                                       # 3) 최고 수익 갱신 (봉의 고가·저가)
        q["trough"] = min(q.get("trough", e), b["l"])
    else:
        q["peak"] = max(q.get("peak", e), b["h"])
    why, _ = price_exit(cfg, q, b["c"])                             # 4) 봉 마감가로 추적 손절·본전 방어
    if why:
        return why + " (1분봉 마감 확인)", b["c"]
    return None, None


def check_stop(cfg, q, now, m1, m):
    """지난 점검 뒤 1분봉을 차례로 보며 손절·본전 방어·익절·추적 손절을 확인 → (이유, 체결가) 또는 (None, None).
    거래소에 걸어 둔 손절·익절 주문처럼 그 가격(갭이면 시가)에, 추적 손절은 그 1분봉 마감가에 체결. 확인한 시각은 q['chk'] 에 남김."""
    ex_ = q.get("exit") or {}
    if q.get("side") == "SHORT" and (ex_.get("stop_loss") or 0) > SG.SHORT_SL_CAP:   # 이미 들고 있는 숏도 손절 상한 7%
        q["exit"] = dict(ex_, stop_loss=SG.SHORT_SL_CAP)
    since = q.get("chk") or now.timestamp() - 60       # 예전 포지션은 지금부터 확인 (지난 일을 소급해 청산하지 않음)
    q["chk"] = int(now.timestamp())
    if m1 is None:
        return None, None
    try:
        n = min(M1_MAX, int((now.timestamp() - since) // 60) + 2)
        bars = [b for b in m1(m, n) if b["t"] <= now.timestamp()]
    except Exception:  # noqa: 1분봉 실패 시 현재가 점검으로
        return None, None
    for b in bars:
        if b["t"] + 60 <= since:                        # 지난 점검 전에 끝난 봉
            continue
        if b["t"] + 60 > now.timestamp():               # 아직 안 끝난 봉: 손절·익절가만 확인 (마감가 판단은 다음 점검에)
            lvl, _ = stop_level(cfg, q)
            short = q.get("side") == "SHORT"
            if (short and b["h"] >= lvl) or (not short and b["l"] <= lvl):
                return bar_exit(cfg, q, dict(b, c=b["c"]), b["t"] >= since)
            tp = {**cfg, **(q.get("exit") or {})}.get("take_profit") or 0
            if tp and ((short and b["l"] <= q["entry"] * (1 - tp / 100)) or (not short and b["h"] >= q["entry"] * (1 + tp / 100))):
                return bar_exit(cfg, q, b, b["t"] >= since)
            continue
        why, px = bar_exit(cfg, q, b, b["t"] >= since)
        if why:
            return why, px
    return None, None


def btc_r24(md):
    """BTC 24시간 등락(%) — 10분봉 145개로 계산. 실패하면 None. (BTC 10분봉 EMA20 상승 여부는 md._btcup 에)"""
    if not hasattr(md, "_btc24"):
        md._btc24 = md._btcup = None
        try:
            b = md.m10("KRW-BTC")
            if isinstance(b, list) and len(b) >= 145:
                md._btc24 = (b[-1]["c"] / b[-145]["c"] - 1) * 100
                e = ind.ema([x["c"] for x in b], 20)
                md._btcup = bool(e[-1] is not None and e[-2] is not None and e[-1] > e[-2])
                e60 = ind.ema([x["c"] for x in b], 60)
                md._btctr = (1 if e[-1] > e60[-1] else -1) if e60[-1] is not None else None
                md._btc1h = (b[-1]["c"] / b[-7]["c"] - 1) * 100
        except Exception:  # noqa
            md._btc24 = md._btcup = None
    return md._btc24


def btc_more(md):
    """(BTC 10분봉 EMA20 vs EMA60 방향 1/−1, BTC 1시간 등락 %) — 모르면 None."""
    btc_r24(md)
    return getattr(md, "_btctr", None), getattr(md, "_btc1h", None)


def regime_ok(d, b24, bup):
    """BTC 레짐 필터: 롱 = BTC 24h −2%↑ 또는 EMA20 상승 / 숏 = BTC 24h +2% 이하."""
    if b24 is None:
        return False
    return (b24 >= REGIME["long_min"] or bool(bup)) if d > 0 else b24 <= REGIME["short_max"]


def btc_up(md):
    btc_r24(md)
    return getattr(md, "_btcup", None)


def price_exit(cfg, q, p):
    """가격만 보는 청산 조건 (손절·익절·수익 보호). 최고가/최저가도 갱신. (이유 또는 None, 현재 수익률 %)
    포지션에 셋업별 청산 값(q["exit"] = {stop_loss, take_profit, trail})이 있으면 그것을 씀."""
    cfg = {**cfg, **(q.get("exit") or {})}
    if q.get("side") == "SHORT":
        q["trough"] = min(q.get("trough", q["entry"]), p)
        g, pk = (q["entry"] - p) / q["entry"] * 100, (q["entry"] - q["trough"]) / q["entry"] * 100
        back = p >= q["trough"] * (1 + cfg["trail"] / 100)
    else:
        q["peak"] = max(q.get("peak", q["entry"]), p)
        g, pk = (p / q["entry"] - 1) * 100, (q["peak"] / q["entry"] - 1) * 100
        back = p <= q["peak"] * (1 - cfg["trail"] / 100)
    if g <= -cfg["stop_loss"]:
        return f"손절: 평균 매수가 대비 {g:+.1f}% (기준 −{cfg['stop_loss']:g}%)", g
    bl = cfg.get("be_lock") if cfg.get("be_lock") is not None else BE_LOCK
    if cfg.get("be") and pk >= cfg["be"] and g <= bl:
        return f"본전 방어: 최고 {pk:+.1f}%까지 갔다가 본전(+{bl:g}%)으로 밀림 (현재 {g:+.1f}%)", g
    tp = cfg.get("take_profit") or 0
    if tp and g >= tp:
        return f"익절: 평균 매수가 대비 {g:+.1f}% (기준 +{tp:g}%)", g
    # 추적 손절: 익절이 꺼져 있으면 (장기) 수익 중일 때 / (단기) 최고 수익이 추적 폭 이상일 때부터 작동
    act = pk >= cfg["trail_at"] if cfg.get("trail_at") else pk >= tp / 2 if tp else (g > 0 if cfg.get("mode") != "short" else pk >= cfg["trail"])
    if act and back:
        return f"추적 손절: 최고 {pk:+.1f}%에서 {cfg['trail']:g}% 넘게 되밀림 (현재 {g:+.1f}%)", g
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
    if why.startswith("손절"):
        st.setdefault("last_stop", {})[m] = iso
        st["stops"] = [t for t in st.get("stops", []) if datetime.fromisoformat(t) > now - timedelta(hours=24)] + [iso]
    return dict(t=iso, bot=cfg.get("name"), mode=cfg.get("mode"), market=m, name=q["name"], side=side, price=px, qty=q["qty"], amount=round(amt), fee=round(fee),
                pnl=round(pnl), pnl_pct=round(pnl / q["cost"] * 100, 2), hold_days=round(held_d, 1),
                reason=[why] + (r.get("why") or [])[:3], score=r.get("score"))


def guard(cfg, st, now, prices, m1=None):
    """5분 가격 점검: 보유 포지션의 손절·익절·수익 보호만 확인 (신호 판단은 10분마다 step 에서).
    m1(market, n): 1분봉 공급자 — 있으면 점검 사이에 손절가를 건드렸는지 확인해 손절가로 체결."""
    trades = []
    if cfg["enabled"]:
        for m in list(st["positions"]):
            why, fill = check_stop(cfg, st["positions"][m], now, m1, m)
            if why:
                trades.append(close(cfg, st, m, fill, now, why))
                continue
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

