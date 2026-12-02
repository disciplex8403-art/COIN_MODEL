"""특이 코인: 업비트 원화마켓 24시간 거래대금 상위 N개 중 등락률 절댓값이 기준 이상인 코인.
등락률 = 업비트 앱과 같은 '전일 종가(09:00 KST) 대비' 변동률(signed_change_rate)."""
from __future__ import annotations

TOP_N = 20
THRESHOLD_PCT = 10.0


def compute(tickers, by_id=None, top_n=TOP_N, pct=THRESHOLD_PCT):
    by_id = by_id or {}
    rows = [t for t in (tickers or []) if str(t.get("market", "")).startswith("KRW-")]
    rows.sort(key=lambda t: t.get("acc_trade_price_24h") or 0, reverse=True)
    top = []
    for i, t in enumerate(rows[:top_n], 1):
        ch = (t.get("signed_change_rate") or 0) * 100
        info = by_id.get(t["market"], {})
        top.append(dict(rank=i, market=t["market"], ticker=t["market"].split("-")[1],
                        name=info.get("korean") or t["market"], price=t.get("trade_price"),
                        change_pct=round(ch, 2), value_24h=t.get("acc_trade_price_24h"),
                        mover=abs(ch) >= pct))
    return dict(top_n=top_n, threshold_pct=pct, top=top, movers=[x for x in top if x["mover"]])


def alert_text(m):
    arrow = "급등" if m["change_pct"] > 0 else "급락"
    return (f"{m['name']}({m['ticker']}) {m['change_pct']:+.1f}% {arrow} · 현재가 {m['price']:,} · "
            f"거래대금 {m['rank']}위 ({(m['value_24h'] or 0) / 1e8:,.0f}억)")
