"""특이 코인(단기 전략표 조건)·상장 예정 로직 테스트 (합성 데이터)."""
import os
import random
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import movers as M  # noqa: E402

BAR, MIN = M.BAR, M.MIN
NOW = datetime(2026, 12, 3, 0, 25, tzinfo=timezone.utc).timestamp()     # 진행 중 10분봉 5분 경과
CS = int(NOW // BAR) * BAR


def series(n, p=1000.0, noise=0.002, vol=1000.0, seed=1):
    rnd = random.Random(seed)
    out = []
    for k in range(n):
        o = p
        c = o * (1 + (rnd.random() - .5) * noise)
        out.append(dict(t=CS - (n - k) * BAR, o=o, h=max(o, c) * 1.001, l=min(o, c) * .999, c=c,
                        v=vol * (0.8 + rnd.random() * .4), val=0))
        p = c
    for b in out:
        b["val"] = b["v"] * b["c"] * 100
    return out


def ones(b30, now=NOW):
    out = []
    for k in range(200):
        t = int(now // MIN) * MIN - (200 - k) * MIN
        c = [b for b in b30 if b["t"] <= t][-1]["c"]
        out.append(dict(t=t, o=c, h=c, l=c, c=c, v=1, val=1))
    return out


def relink(d):
    for k in range(1, len(d)):
        d[k]["o"] = d[k - 1]["c"]
        d[k]["h"] = max(d[k]["h"], d[k]["o"], d[k]["c"])
        d[k]["l"] = min(d[k]["l"], d[k]["o"], d[k]["c"])


class TestScanAndText(unittest.TestCase):
    def test_scan_uses_strategy_conditions(self):
        from engine import strategy as SG
        d = series(199, seed=3)
        o = d[-2]["c"]
        d[-1].update(o=o, c=o * .95, l=o * .95 * .998, h=o * 1.002, v=4000)       # 장대음봉 + 거래량 4배 → 48봉 최저가 이탈
        S = SG.load(os.path.join(os.path.dirname(__file__), "..", "docs", "data", "strategy.json"))
        S = dict(S, short=dict(up_th=50, down_th=5), weights=dict(S["weights"], **{"M_SQZ_BRK|-1": 30}))

        class MD:
            calls = []

            def m10(self, m):
                self.calls.append(m)
                return d

            def m10_live(self, m):
                return None
        md = MD()
        ticks = [dict(market="KRW-A", trade_price=d[-1]["c"], acc_trade_price_24h=10, signed_change_rate=0),
                 dict(market="BTC-X", acc_trade_price_24h=99)]
        hits = M.scan(ticks, {"KRW-A": dict(korean="에이")}, md, S, NOW)
        self.assertEqual(md.calls, ["KRW-A"])
        dn = [h for h in hits if h["dir"] < 0 and h["barT"] == d[-1]["t"] * 1000]
        self.assertTrue(dn)
        h = dn[0]
        self.assertEqual((h["name"], h["kind"], h["label"], h["stage"]), ("에이", "strat", "하방", "close"))
        self.assertTrue(h["conds"] and h["score"] >= 5)
        h["daily"] = 12
        txt = M.alert_text(h)
        self.assertIn("하방", txt)
        self.assertIn("10분봉 확정", txt)
        self.assertIn("일봉 매수점수 12", txt)

    def test_top_markets_adds_movers(self):
        ticks = [dict(market=f"KRW-T{i}", acc_trade_price_24h=1e12 - i, signed_change_rate=0) for i in range(40)]
        ticks += [dict(market="KRW-JUMP", acc_trade_price_24h=2e9, signed_change_rate=0.3), dict(market="KRW-TINY", acc_trade_price_24h=1e8, signed_change_rate=0.9)]
        ms = [t["market"] for t in M.top_markets(ticks, 30, 15)]
        self.assertIn("KRW-JUMP", ms)
        self.assertNotIn("KRW-TINY", ms)                  # 거래대금 10억 미만 제외


class TestListings(unittest.TestCase):
    def test_parse_start(self):
        ts = lambda s: datetime.fromisoformat(s).timestamp()  # noqa: E731
        self.assertEqual(M.parse_start("<p>거래지원 개시 시점 : 2026년 12월 5일 17:00 예정</p>"), (ts("2026-12-05T08:00:00+00:00"), True))
        self.assertEqual(M.parse_start("거래 지원 개시 시점: 12월 4일(목) 오후 6시 예정", "2026-12-01T10:00:00+09:00"),
                         (ts("2026-12-04T09:00:00+00:00"), True))
        self.assertEqual(M.parse_start("- 거래지원 개시 시점 : 2026-12-06 14:00 (KST)"), (ts("2026-12-06T05:00:00+00:00"), True))
        self.assertIsNone(M.parse_start("내용 없음"))

    def test_is_listing(self):
        self.assertTrue(M.is_listing("[거래] 지오드넷(GEOD) KRW, USDT 마켓 디지털 자산 추가"))
        self.assertTrue(M.is_listing("[거래] 아이오넷(IO) 신규 거래지원 안내 (KRW, BTC, USDT 마켓)"))
        self.assertFalse(M.is_listing("[거래] 거래지원 종료 안내 (XYZ)"))
        self.assertFalse(M.is_listing("[거래] 프로비저널(PRV) 유의 종목 지정"))
        self.assertEqual(M.tickers_of("[거래] 지오드넷(GEOD) KRW 마켓"), ["GEOD"])

    def test_fetch_listings_window(self):
        now = datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc).timestamp()

        def gj(url, params=None):
            if url.endswith("/announcements"):
                return dict(success=True, data=dict(notices=[
                    dict(id=1, title="[거래] 에이(AAA) 디지털 자산 추가", listed_at="2026-12-02T10:00:00+09:00"),
                    dict(id=2, title="[거래] 비(BBB) 디지털 자산 추가", listed_at="2026-12-02T10:00:00+09:00"),
                    dict(id=3, title="[거래] 거래지원 종료 안내 (CCC)", listed_at="2026-12-02T10:00:00+09:00")]))
            body = {"1": "거래지원 개시 시점 : 2026년 12월 5일 17:00", "2": "거래지원 개시 시점 : 2026년 12월 20일 17:00"}[url.rsplit("/", 1)[1]]
            return dict(success=True, data=dict(body=body))
        r = M.fetch_listings(gj, now)
        self.assertEqual([x["tickers"] for x in r], [["AAA"]])           # 7일 밖(BBB)·종료 공지 제외
        self.assertIn("12/5 17:00", M.listing_text(r[0]))
        self.assertIsNone(M.fetch_listings(lambda *a, **k: None, now))


if __name__ == "__main__":
    unittest.main(verbosity=2)
