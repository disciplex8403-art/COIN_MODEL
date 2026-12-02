"""업비트 공개 REST API. 일봉 경계 = 09:00 KST = 00:00 UTC (요구사항과 일치)."""
from __future__ import annotations
import time
from datetime import date, datetime, timezone
from . import net

BASE = "https://api.upbit.com/v1"


def fetch_markets():
    data = net.get_json(f"{BASE}/market/all", {"isDetails": "false"})
    if not data:
        return None
    return [dict(market=m["market"], ticker=m["market"].split("-")[1],
                 korean=m["korean_name"], english=m["english_name"])
            for m in data if m["market"].startswith("KRW-")]


def _parse(c):
    return dict(t=date.fromisoformat(c["candle_date_time_utc"][:10]),
                o=c["opening_price"], h=c["high_price"], l=c["low_price"],
                c=c["trade_price"], v=c["candle_acc_trade_volume"])


def fetch_daily(market, total=400):
    """오래된 것부터. 마지막 봉이 진행 중일 수 있으니 closed_only 로 거른다."""
    out, to = {}, None
    while len(out) < total:
        params = {"market": market, "count": min(200, total - len(out))}
        if to:
            params["to"] = to
        page = net.get_json(f"{BASE}/candles/days", params)
        if not page:
            break
        for c in page:
            out[c["candle_date_time_utc"][:10]] = _parse(c)
        to = page[-1]["candle_date_time_utc"]
        if len(page) < 2:
            break
        time.sleep(0.15)
    return [out[k] for k in sorted(out)]


def closed_only(candles, today_utc=None):
    """UTC 날짜가 오늘인 봉 = 09:00 KST 에 시작해 아직 진행 중인 봉 -> 제외."""
    today_utc = today_utc or datetime.now(timezone.utc).date()
    return [c for c in candles if c["t"] < today_utc]


def fetch_tickers(markets):
    if not markets:
        return {}
    data = net.get_json(f"{BASE}/ticker", {"markets": ",".join(markets)})
    return {t["market"]: t["trade_price"] for t in (data or [])}


def fetch_all_tickers(markets=None):
    """원화마켓 전체 현재가. /ticker/all 이 안 되면 마켓 목록으로 /ticker 를 호출."""
    data = net.get_json(f"{BASE}/ticker/all", {"quote_currencies": "KRW"})
    if data:
        return data
    if markets:
        out = []
        for i in range(0, len(markets), 100):
            part = net.get_json(f"{BASE}/ticker", {"markets": ",".join(markets[i:i + 100])})
            out += part or []
        return out
    return []


def fetch_minutes(market, unit, count=200):
    """분봉 원본 (최신이 먼저). 실패하면 []."""
    time.sleep(0.12)            # 업비트 시세 요청 한도(초당 10회) 여유
    return net.get_json(f"{BASE}/candles/minutes/{unit}", {"market": market, "count": count}) or []
