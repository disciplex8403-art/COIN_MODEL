"""특이 코인 + 상장 예정.

특이 코인 = 스캔 대상(24시간 거래대금 상위 TOP_N + 오늘 등락 폭 상위 MOVE_N) 중 '단기 전략표' 조건으로
  10분봉 상방 점수 ≥ 기준 또는 하방 점수 ≥ 기준인 코인 (docs/data/strategy.json 의 배점·기준, 봇과 같은 계산).
  마감된 10분봉(확정)과 진행 중인 10분봉(잠정, 거래량 10분 환산, 기준 +10)을 본다.
  (예전 '급등·급락 점수표 80점'과 '4구간'은 전략표 조건으로 옮겨 검증·배점함 — 점수표 80점·횡보 후 돌파·과열 반전·투매 소진)
상장 예정 = 업비트 거래 공지에서 7일 이내 '거래지원 개시' 일정.
"""
from __future__ import annotations
import re
from datetime import datetime, timezone

TOP_N = 30                  # 스캔 대상: 거래대금 상위 N
KEEP_HOURS = 6              # movers.json 에 남기는 기록 시간
LISTINGS_ON_SERVER = False  # 업비트 공지 서버가 GitHub 서버(해외 IP) 요청을 403으로 막아 꺼 둠 (앱에서 확인)
LOOKBACK_BARS = 2           # 마감된 10분봉 최근 2개 검사 (실행 지연 대비, 봉별 1회만 알림)
LIVE_EXTRA = 10             # 진행 중인 봉(잠정)은 기준 +10점
BAR_MIN = 10
MIN, BAR = 60, BAR_MIN * 60  # 초


def pct(x):
    return "-" if x is None else f"{x:+.2f}%"


def pf(p):
    return f"{p:,.0f}" if p >= 1000 else f"{p:.1f}" if p >= 100 else f"{p:.2f}" if p >= 1 else f"{p:.4f}"


def won(v):
    return f"{v / 1e8:.1f}억" if v >= 1e8 else f"{v / 1e4:,.0f}만" if v >= 1e4 else f"{v:.0f}"


def to_bars(arr):
    """업비트 분봉 → 시간순 [{t(epoch 초), o,h,l,c,v,val}]"""
    out = []
    for c in arr or []:
        t = datetime.fromisoformat(c["candle_date_time_utc"]).replace(tzinfo=timezone.utc).timestamp()
        out.append(dict(t=int(t), o=c["opening_price"], h=c["high_price"], l=c["low_price"], c=c["trade_price"],
                        v=c["candle_acc_trade_volume"], val=c.get("candle_acc_trade_price") or 0))
    return sorted(out, key=lambda b: b["t"])


MOVE_N = 15                 # 거래대금 상위 밖에서도: 오늘 등락이 큰 코인 상위 N개 (조용하던 코인이 갑자기 튀는 경우)
MOVE_MIN_VAL = 1e9          #   단, 24시간 거래대금 10억 원 이상만 (체결이 안 되는 코인 제외)


def top_markets(tickers, n=TOP_N, n_move=MOVE_N):
    """스캔·후보 대상: 24시간 거래대금 상위 n + 오늘(09:00 이후) 등락 폭 상위 n_move."""
    rows = [t for t in (tickers or []) if str(t.get("market", "")).startswith("KRW-")]
    rows.sort(key=lambda t: t.get("acc_trade_price_24h") or 0, reverse=True)
    out = rows[:n]
    seen = {t["market"] for t in out}
    mv = [t for t in rows[n:] if (t.get("acc_trade_price_24h") or 0) >= MOVE_MIN_VAL]
    mv.sort(key=lambda t: -abs(t.get("signed_change_rate") or 0))
    return out + [t for t in mv[:n_move] if t["market"] not in seen]


def scan(tickers, by_id, md, S, now):
    """md: run.MarketData (10분봉 공유), S: 전략표. 돌려주는 값: 특이 코인 목록 (코인·방향·봉별 하나)."""
    from . import strategy as SG
    th = dict(up=S["short"]["up_th"], down=S["short"]["down_th"])
    hits = []
    for tk in top_markets(tickers):
        m, price = tk["market"], tk.get("trade_price")
        try:
            bars = md.m10(m)
        except Exception:  # noqa
            continue
        if len(bars) < 60 or price is None:
            continue
        info = by_id.get(m, {})
        base = dict(market=m, ticker=m.split("-")[1], name=info.get("korean") or m, price=price, t=int(now * 1000))
        se_sets = S["short"].get("setups") or []
        evs = [] if se_sets else [("close", bars[i]["t"], SG.m10_eval(bars, S, i)) for i in range(len(bars) - LOOKBACK_BARS, len(bars))]
        live = None if se_sets else md.m10_live(m)
        if live:
            evs.append(("live", live[-1]["t"], SG.m10_eval(live, S)))
        for stage, bt, e in evs:
            extra = LIVE_EXTRA if stage == "live" else 0
            for d, key, oth in ((1, "up", "down"), (-1, "down", "up")):
                if e[key] >= min(100, th[key] + extra) and e[key] > e[oth]:
                    hits.append({**base, "kind": "strat", "stage": stage, "barT": bt * 1000, "dir": d, "score": e[key],
                                 "label": "상방" if d > 0 else "하방", "th": min(100, th[key] + extra), "r2h": e.get("r2h"), "r24": e.get("r24"),
                                 "conds": [dict(name=x["name"], w=x["w"]) for x in e[key + "_on"] if x["w"] > 0]})
        if se_sets:                                    # 단기 봇 셋업 (검증 통과한 진입 패턴) — 마감된 봉 기준, 봇과 같은 필터 통과한 것만
            from . import paper
            b24, bup = paper.btc_r24(md), paper.btc_up(md)
            btr, b1h = paper.btc_more(md)
            for i in range(len(bars) - LOOKBACK_BARS, len(bars)):
                se = SG.setup_eval(bars[:i + 1], S)
                se["r2h"] = (bars[i]["c"] / bars[i - 12]["c"] - 1) * 100 if i >= 12 else None
                for x in se["fired"]:
                    flt = {k: v for k, v in (x.get("filter") or {}).items() if k not in ("dl_min", "dl_max")}     # 일봉 점수는 봇이 진입 때 확인
                    if paper.setup_block(dict(allow_short=True), x, flt, 0, se, b24, bup, btr, b1h):
                        continue
                    hits.append({**base, "kind": "strat", "stage": "close", "barT": bars[i]["t"] * 1000, "dir": x["dir"], "score": 100,
                                 "label": f"셋업 {'롱' if x['dir'] > 0 else '숏'}", "th": 100, "setup": x["name"],
                                 "conds": [dict(name=f"{x['name']} · 검증 승률 {x['win']}% · 평균 {x['avg']:+g}%", w=100)]})
    return hits


def hit_key(h):
    return f"{h['market']}|{h.get('kind', 'strat')}|{h['dir']}|{h['barT']}"


def alert_text(h):
    if h.get("setup"):
        return f"{h['name']}({h['ticker']}) 단기 {h['label']}: {h['setup']} · {BAR_MIN}분봉 확정 · 현재가 {pf(h['price'])}\n  - {h['conds'][0]['name']}"
    stage = "진행 중 봉·잠정" if h["stage"] == "live" else f"{BAR_MIN}분봉 확정"
    why = ", ".join(f"{c['name']}({c['w']:g})" for c in h["conds"])
    extra = f" · 일봉 매수점수 {h['daily']:g}" if h.get("daily") is not None else ""
    return f"{h['name']}({h['ticker']}) {h['label']} {h['score']:g}점 · {stage} · 현재가 {pf(h['price'])}{extra}\n  - {why}"


# ---------- 상장 예정
NOTICE = "https://api-manager.upbit.com/api/v1/announcements"
_LIST = re.compile(r"(신규\s*거래\s*지원|디지털\s*자산\s*추가|마켓\s*추가|거래\s*지원\s*안내|거래지원\s*개시)")
_EXCL = re.compile(r"(종료|유의|경고|입출금|에어드랍|이벤트|점검)")
_D = r"(?:(\d{4})\s*[년.\-/]\s*)?(\d{1,2})\s*[월.\-/]\s*(\d{1,2})\s*일?(?:\s*\([^)]{1,3}\))?"
_DT = re.compile(_D + r"[^\d]{0,12}?(?:(오전|오후)\s*)?(\d{1,2})\s*(?::|시)\s*(\d{2})?")
_DO = re.compile(_D)


def is_listing(title):
    return bool(_LIST.search(title or "")) and not _EXCL.search(title or "")


def tickers_of(title):
    return re.findall(r"\(([A-Z0-9]{2,12})\)", title or "")


def parse_start(body, posted=None):
    """공지 본문에서 '거래지원 개시 시점' 날짜·시간(KST) → (epoch 초, 시간 표기 여부) 또는 None."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(body or "")).replace("&nbsp;", " "))
    k = re.search(r"거래\s*(?:지원\s*)?(?:개시|시작)|개시\s*시점|오픈\s*시점", text)
    if not k:
        return None
    seg = text[k.start():k.start() + 160]
    m = _DT.search(seg) or _DO.search(seg)
    if not m:
        return None
    g = m.groups()
    py = datetime.fromisoformat(posted.replace("Z", "+00:00")).year if posted else datetime.now(timezone.utc).year
    y, mo, d = int(g[0]) if g[0] else py, int(g[1]), int(g[2])
    known = len(g) > 4 and g[4] is not None
    h = int(g[4]) if known else 0
    mi = int(g[5]) if known and g[5] else 0
    if len(g) > 3 and g[3] == "오후" and h < 12:
        h += 12
    if len(g) > 3 and g[3] == "오전" and h == 12:
        h = 0
    try:
        t = datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp() - 9 * 3600
    except ValueError:
        return None
    return int(t), known


def fetch_listings(get_json, now, days=7):
    """get_json(url, params) -> dict. 실패하면 None."""
    j = get_json(NOTICE, dict(os="android", page=1, per_page=30, category="trade"))
    if not j:
        return None
    d = j.get("data") or j
    arr = (d.get("fixed_notices") or []) + (d.get("notices") or d.get("list") or [])
    out, seen = [], set()
    for n in arr:
        if not n or n.get("id") in seen or not is_listing(n.get("title")):
            continue
        seen.add(n["id"])
        posted = n.get("listed_at") or n.get("first_listed_at") or n.get("created_at")
        pt = datetime.fromisoformat(posted.replace("Z", "+00:00")).timestamp() if posted else None
        if pt and pt < now - 14 * 86400:
            continue
        if len(out) >= 10:
            break
        dd = get_json(f"{NOTICE}/{n['id']}") or {}
        x = dd.get("data") or dd
        st = parse_start(x.get("body") or x.get("content") or "", posted)
        item = dict(id=n["id"], title=n["title"], posted=posted, tickers=tickers_of(n["title"]),
                    start=dict(t=st[0] * 1000, timeKnown=st[1]) if st else None)
        if st and now - 6 * 3600 < st[0] <= now + days * 86400:
            out.append(item)
        elif not st and pt and pt > now - days * 86400:
            out.append(item)
    return out


def listing_text(x):
    if x["start"]:
        dt = datetime.fromtimestamp(x["start"]["t"] / 1000 + 9 * 3600, timezone.utc)
        when = f"{dt.month}/{dt.day}" + (f" {dt:%H:%M} KST" if x["start"]["timeKnown"] else "")
    else:
        when = "일정은 공지 본문 확인"
    return f"{', '.join(x['tickers']) or '신규 상장'} — 거래지원 개시 {when}\n  {x['title']}"
