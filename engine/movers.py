"""특이 코인 + 상장 예정 (앱 docs/scanner.js 와 같은 계산).

특이 코인 = 업비트 원화마켓 24시간 거래대금 상위 TOP_N 개를 10분봉으로 검사해
  ① 급등·급락 점수표(100점) SCORE_TH 점 이상  또는
  ② 4구간(SURGE_START / SHORT_TOP / CRASH_START / PANIC_BOTTOM) 조건을 모두 충족.
상장 예정 = 업비트 거래 공지에서 7일 이내 '거래지원 개시' 일정.
"""
from __future__ import annotations
import math
import re
from datetime import datetime, timezone

TOP_N = 30                  # 스캔 대상: 거래대금 상위 N
SCORE_TH = 80               # 점수표 알람 기준
MIN_VAL_BAR = 3e7           # 점수표 '10분 거래대금' 최소 기준 (원, 30분봉 1억의 1/3)
MIN_VAL_AVG48 = 1e7         # 4구간: 직전 48봉 평균 10분 거래대금 하한 (원)
KEEP_HOURS = 6              # movers.json 에 남기는 기록 시간
LISTINGS_ON_SERVER = False  # 업비트 공지 서버가 GitHub 서버(해외 IP) 요청을 403으로 막아 꺼 둠 (앱에서 확인)
LOOKBACK_BARS = 4           # 엔진은 10분마다 실행(지연·누락 대비 마지막 완성봉 4개 검사, 봉별 1회만 알림)

BAR_MIN = 10                # 기준 봉 (분). 봉 개수(48·12·20)와 4구간 수치는 엑셀 그대로, 점수표 가격 기준만 약 1/2
MIN, BAR = 60, BAR_MIN * 60  # 초

LABELS = {"SURGE_START": "급등 초입", "SHORT_TOP": "단기 고점", "CRASH_START": "급락 초입", "PANIC_BOTTOM": "투매 마무리"}


def _mean(a):
    return sum(a) / len(a) if a else 0.0


def _std(a):
    m = _mean(a)
    return math.sqrt(_mean([(x - m) ** 2 for x in a])) if a else 0.0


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


def _ret(a, b):
    return None if a is None or not b else (a / b - 1) * 100


def price_at(b1, now, price):
    def f(t):
        if t >= now - 1:
            return price
        p = None
        for b in b1:
            if b["t"] + MIN <= t:
                p = b["c"]
            else:
                break
        return p
    return f


# ---------- ① 점수표
def zscore(v, hist):
    L = [math.log1p(x) for x in hist]
    s = _std(L)
    return (math.log1p(v) - _mean(L)) / s if s > 0 else 0.0


def score2(x, min_val=MIN_VAL_BAR):
    out = {}
    r10, r5, r10p = x["r10"] or 0, x["r5"] or 0, x["r10p"] or 0
    for d in (1, -1):
        items = []

        def add(name, pts, mx, txt):
            items.append(dict(name=name, pts=pts, max=mx, txt=txt))
        rv, z = x["rvol"], x["z"]
        add("거래량 배율", 25 if rv >= 5 else 20 if rv >= 3 else 10 if rv >= 2 else 0, 25, f"{rv:.1f}배")
        add("거래량 Z-score", 15 if z >= 3 else 10 if z >= 2 else 5 if z >= 1.5 else 0, 15, f"{z:.1f}")
        a = d * r10
        add("10분 변동률", 25 if a >= 2 else 20 if a >= 1.5 else 15 if a >= 1 else 5 if a >= 0.5 else 0, 25, pct(x["r10"]))
        a = d * r5
        add("5분 변동률", 15 if a >= 0.75 else 10 if a >= 0.5 else 5 if a >= 0.25 else 0, 15, pct(x["r5"]))
        acc = r10 - r10p
        add("가격 가속도", int(round(max(0.0, min(10.0, d * acc * 10)))), 10, f"{acc:+.2f}%p")
        add("10분 거래대금", 10 if x["val"] >= min_val else 0, 10, won(x["val"]) + "원")
        out[d] = dict(score=sum(i["pts"] for i in items), items=items, hot=x["r40"] is not None and d * x["r40"] >= 4)
    return out


def eval_score(bb, b1, price, now, min_val=MIN_VAL_BAR, lookback=1):
    cs = int(now // BAR) * BAR
    done = [b for b in bb if b["t"] < cs]
    cur = next((b for b in bb if b["t"] == cs), None)
    P = price_at(b1, now, price)
    xs = []
    if len(done) < 30:
        return []
    el = (now - cs) / MIN
    if cur and el >= 3:             # 진행 중 봉: 같은 경과시간 기준선과 비교 (잠정)
        k, p10 = el / BAR_MIN, P(now - BAR)
        xs.append(dict(stage="live", barT=cs, rvol=cur["v"] / ((_mean([b["v"] for b in done[-20:]]) * k) or 1),
                       z=zscore(cur["v"] / k, [b["v"] for b in done[-48:]]), r10=_ret(price, p10), r5=_ret(price, P(now - 5 * MIN)),
                       r10p=_ret(p10, P(now - 2 * BAR)), r40=_ret(price, P(now - 4 * BAR)), val=cur["val"]))
    for j in range(lookback):       # 완성봉 (확정)
        sub = done[:len(done) - j]
        if len(sub) < 21:
            break
        last, prior = sub[-1], sub[:-1]
        e = last["t"] + BAR
        xs.append(dict(stage="close", barT=last["t"], rvol=last["v"] / (_mean([b["v"] for b in prior[-20:]]) or 1),
                       z=zscore(last["v"], [b["v"] for b in prior[-48:]]), r10=_ret(last["c"], prior[-1]["c"]),
                       r5=_ret(last["c"], P(e - 5 * MIN)), r10p=_ret(prior[-1]["c"], prior[-2]["c"]),
                       r40=_ret(last["c"], prior[-4]["c"]) if len(prior) >= 4 else None, val=last["val"]))
    hits = []
    for x in xs:
        sc = score2(x, min_val)
        d = 1 if sc[1]["score"] >= sc[-1]["score"] else -1
        r = sc[d]
        hits.append(dict(kind="score", stage=x["stage"], barT=x["barT"], dir=d, score=r["score"], items=r["items"],
                         hot=r["hot"], label="급등 후보" if d > 0 else "급락 후보"))
    return hits


# ---------- ② 4구간 (마감 확정 봉)
def rsi14(closes):
    if len(closes) < 15:
        return None
    g = l = 0.0
    for i in range(1, 15):
        d = closes[i] - closes[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    g, l = g / 14, l / 14
    for i in range(15, len(closes)):
        d = closes[i] - closes[i - 1]
        g, l = (g * 13 + max(d, 0)) / 14, (l * 13 + max(-d, 0)) / 14
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def _bbw(done, k):
    cl = [b["c"] for b in done[k - 47:k + 1]]
    m = _mean(cl)
    return 4 * _std(cl) / m if m else 0.0


def squeeze(done, j):
    """48봉 볼린저밴드 폭이 최근 144봉 하위 25% 이하인가 (j 봉 기준)."""
    if j - 143 - 47 < 0:
        return None
    ws = [_bbw(done, k) for k in range(j - 143, j + 1)]
    q25 = sorted(ws)[int(0.25 * (len(ws) - 1))]
    return ws[-1] <= q25


def eval_pattern(bb, now, min_val24=MIN_VAL_AVG48, lookback=1):
    cs = int(now // BAR) * BAR
    allDone = [b for b in bb if b["t"] < cs]
    out = []
    for jj in range(lookback):
        done = allDone[:len(allDone) - jj]
        out += _pattern_at(done, min_val24)
    return out


def _pattern_at(done, min_val24):
    n = len(done)
    i = n - 1
    if n < 62:
        return []
    c, p = done[i], done[i - 1]
    win = lambda end: done[end - 48:end]  # noqa: E731
    avgV = lambda end: _mean([b["v"] for b in win(end)])  # noqa: E731
    if _mean([b["val"] for b in win(i)]) < min_val24:
        return []
    rng = lambda b: (b["h"] - b["l"]) or 1e-12  # noqa: E731
    body = lambda b: abs(b["c"] - b["o"]) / rng(b)  # noqa: E731
    uw = lambda b: (b["h"] - max(b["o"], b["c"])) / rng(b)  # noqa: E731
    lw = lambda b: (min(b["o"], b["c"]) - b["l"]) / rng(b)  # noqa: E731
    r6 = lambda k: (done[k]["c"] / done[k - 12]["c"] - 1) * 100  # noqa: E731
    hi, lo = max(b["h"] for b in win(i)), min(b["l"] for b in win(i))
    vr = c["v"] / (avgV(i) or 1)
    rsi, sq = rsi14([b["c"] for b in done]), squeeze(done, i - 1)
    out = []

    def add(label, d, conds):
        out.append(dict(kind="pattern", stage="close", barT=c["t"], dir=d, label=label, conds=conds))
    if sq and c["c"] > hi and r6(i) < 15 and vr >= 3 and c["c"] > c["o"] and body(c) >= 0.65:
        add("SURGE_START", 1, ["변동성 수축(BB폭 하위25%)", f"48봉(8시간) 최고가 돌파 ({pf(hi)} → {pf(c['c'])})", f"12봉(2시간) 상승률 {pct(r6(i))} (<15%)",
                               f"거래량 {vr:.1f}배 (≥3.0)", f"양봉 몸통비율 {body(c):.2f} (≥0.65)"])
    if r6(i) >= 8 and vr >= 3.5 and (uw(c) >= 0.55 or (rsi is not None and rsi >= 78)):
        add("SHORT_TOP", -1, [f"12봉(2시간) 상승률 {pct(r6(i))} (≥8%)", f"거래량 {vr:.1f}배 (≥3.5)",
                              f"윗꼬리 비율 {uw(c):.2f} (≥0.55)" if uw(c) >= 0.55 else f"RSI {rsi:.1f} (≥78)"])
    if c["c"] < lo and vr >= 3 and c["c"] < c["o"] and body(c) >= 0.65:
        add("CRASH_START", -1, [f"48봉(8시간) 최저가 이탈 ({pf(lo)} → {pf(c['c'])})", f"거래량 {vr:.1f}배 (≥3.0)", f"음봉 몸통비율 {body(c):.2f} (≥0.65)"])
    pvr = p["v"] / (avgV(i - 1) or 1)
    if r6(i - 1) <= -8 and c["l"] >= p["l"] and pvr >= 3.5 and c["v"] <= 0.45 * p["v"] and (c["c"] >= c["o"] or lw(c) >= 0.45):
        add("PANIC_BOTTOM", 1, [f"직전 봉 기준 12봉(2시간) 하락률 {pct(r6(i - 1))} (≤-8%)", f"신저가 방어 (저가 {pf(c['l'])} ≥ 직전 {pf(p['l'])})",
                                f"직전 봉 거래량 {pvr:.1f}배 (≥3.5)", f"현재 거래량 직전의 {round(c['v'] / p['v'] * 100)}% (≤45%)",
                                "양봉" if c["c"] >= c["o"] else f"아랫꼬리 {lw(c):.2f} (≥0.45)"])
    return out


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


def scan(tickers, by_id, fetch_minutes, now, top_n=TOP_N):
    """fetch_minutes(market, unit, count) -> 업비트 분봉 원본 리스트."""
    hits = []
    for tk in top_markets(tickers, top_n):
        m, price = tk["market"], tk.get("trade_price")
        bb = to_bars(fetch_minutes(m, BAR_MIN, 200))
        b1 = to_bars(fetch_minutes(m, 1, 100))
        if not bb or price is None:
            continue
        info = by_id.get(m, {})
        base = dict(market=m, ticker=m.split("-")[1], name=info.get("korean") or m, price=price, t=int(now * 1000))
        sc = [h for h in eval_score(bb, b1, price, now, lookback=LOOKBACK_BARS) if h["score"] >= SCORE_TH]
        best = {}
        for h in sc:                                  # 봉별로 최고 점수 하나
            if h["barT"] not in best or h["score"] > best[h["barT"]]["score"]:
                best[h["barT"]] = h
        for h in best.values():
            hits.append({**h, **base, "barT": h["barT"] * 1000})
        for h in eval_pattern(bb, now, lookback=LOOKBACK_BARS):
            hits.append({**h, **base, "barT": h["barT"] * 1000})
    return hits


def hit_key(h):
    return f"{h['market']}|{h['kind']}|{h['dir'] if h['kind'] == 'score' else h['label']}|{h['barT']}"


def alert_text(h):
    t = f"{h['label']} {h['score']}점" if h["kind"] == "score" else f"{LABELS.get(h['label'], h['label'])}({h['label']})"
    why = [f"{i['name']} {i['txt']}({i['pts']}점)" for i in h["items"] if i["pts"]] if h["kind"] == "score" else h["conds"]
    stage = "장중·잠정" if h["stage"] == "live" else f"{BAR_MIN}분봉 확정"
    return f"{h['name']}({h['ticker']}) {t} · {stage} · 현재가 {pf(h['price'])}\n  - " + "\n  - ".join(why)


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
