"""펀딩비·미결제약정(OI). 거래소 공개 API를 OKX -> Bybit -> Binance 순으로 시도.
(GitHub Actions 는 미국 IP 라 일부 거래소는 차단될 수 있어 여러 곳을 순서대로 시도한다.)
정규화 형식: funding=[(ts_ms, rate)], oi=[(ts_ms, value)] 오래된 것부터."""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timezone
from . import net


def _okx(sym):
    f, after = [], None
    for _ in range(3):
        p = {"instId": f"{sym}-USDT-SWAP", "limit": 100}
        if after:
            p["after"] = after
        r = net.get_json("https://www.okx.com/api/v5/public/funding-rate-history", p, retries=3)
        rows = (r or {}).get("data") or []
        if not rows:
            break
        f += [(int(x["fundingTime"]), float(x["fundingRate"])) for x in rows]
        after = rows[-1]["fundingTime"]
    r = net.get_json("https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume", {"ccy": sym, "period": "1D"})
    oi = [(int(x[0]), float(x[1])) for x in ((r or {}).get("data") or [])]
    return sorted(f), sorted(oi)


def _bybit(sym):
    r = net.get_json("https://api.bybit.com/v5/market/funding/history", {"category": "linear", "symbol": f"{sym}USDT", "limit": 200})
    f = [(int(x["fundingRateTimestamp"]), float(x["fundingRate"])) for x in ((r or {}).get("result") or {}).get("list", [])]
    r = net.get_json("https://api.bybit.com/v5/market/open-interest", {"category": "linear", "symbol": f"{sym}USDT", "intervalTime": "1d", "limit": 200})
    oi = [(int(x["timestamp"]), float(x["openInterest"])) for x in ((r or {}).get("result") or {}).get("list", [])]
    return sorted(f), sorted(oi)


def _binance(sym):
    r = net.get_json("https://fapi.binance.com/fapi/v1/fundingRate", {"symbol": f"{sym}USDT", "limit": 1000})
    f = [(int(x["fundingTime"]), float(x["fundingRate"])) for x in (r or [])]
    r = net.get_json("https://fapi.binance.com/futures/data/openInterestHist", {"symbol": f"{sym}USDT", "period": "1d", "limit": 200})
    oi = [(int(x["timestamp"]), float(x["sumOpenInterest"])) for x in (r or [])]
    return sorted(f), sorted(oi)


PROVIDERS = [("OKX", _okx), ("Bybit", _bybit), ("Binance", _binance)]


def daily_buckets(rows, mean=True):
    """일봉 경계(00:00 UTC = 09:00 KST)로 묶는다. -> [(YYYY-MM-DD, value)]"""
    b = defaultdict(list)
    for ts, v in rows:
        b[datetime.fromtimestamp(ts / 1000, timezone.utc).date().isoformat()].append(v)
    return [(d, (sum(v) / len(v)) if mean else v[-1]) for d, v in sorted(b.items())]


def normalize(funding, oi, source):
    return dict(source=source, funding_daily=daily_buckets(funding), oi_daily=daily_buckets(oi, mean=False))


def fetch(ticker, providers=None):
    """여러 거래소를 순서대로 시도. 선물이 없는 코인이거나 해외 거래소가 GitHub 서버(미국 IP)를 막는 경우가 흔해서
    실패 기록은 '데이터 수집 경고'에 남기지 않는다. 못 받으면 None -> 앱 카드에 '선물 데이터 없음'으로 표시."""
    mark = len(net.LOG)
    try:
        for name, fn in (providers or PROVIDERS):
            try:
                f, oi = fn(ticker)
            except Exception:  # noqa
                continue
            if f:
                return normalize(f, oi, name)
        return None
    finally:
        del net.LOG[mark:]
