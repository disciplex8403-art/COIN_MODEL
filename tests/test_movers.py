"""특이 코인(점수표·10분봉 4구간)·상장 예정 로직 테스트 (합성 데이터)."""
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


class TestScore(unittest.TestCase):
    def test_bins_and_total(self):
        x = dict(rvol=5.2, z=3.1, r10=2.5, r5=0.8, r10p=1.0, r40=3.0, val=2e8)
        r = M.score2(x)
        self.assertEqual(r[1]["score"], 25 + 15 + 25 + 15 + 10 + 10)
        self.assertEqual(r[1]["items"][2]["name"], "10분 변동률")
        self.assertFalse(r[1]["hot"])
        x2 = dict(rvol=2.5, z=1.6, r10=0.7, r5=0.3, r10p=0.7, r40=5.0, val=1e7)
        r2 = M.score2(x2)[1]
        self.assertEqual([i["pts"] for i in r2["items"]], [10, 5, 5, 5, 0, 0])
        self.assertTrue(r2["hot"])
        self.assertEqual(M.score2(dict(rvol=1, z=0, r10=-1.7, r5=-0.6, r10p=0, r40=0, val=0))[-1]["score"], 20 + 10 + 10)

    def test_live_surge_scores_high(self):
        d = series(199)
        last = d[-1]["c"]
        price = last * 1.05
        cur = dict(t=CS, o=last, h=price, l=last, c=price, v=4000, val=4000 * price * 100)
        b1 = ones(d)
        for k in range(1, 5):
            b1[-k]["c"] = last * 1.035
        hits = M.eval_score(d + [cur], b1, price, NOW)
        live = [h for h in hits if h["stage"] == "live"][0]
        self.assertEqual(live["dir"], 1)
        self.assertGreaterEqual(live["score"], 80)
        self.assertEqual(len(live["items"]), 6)

    def test_live_skipped_before_3min(self):
        now = CS + 2 * MIN
        d = series(199)
        cur = dict(t=CS, o=1, h=1, l=1, c=1, v=1, val=1)
        self.assertEqual([h["stage"] for h in M.eval_score(d + [cur], ones(d, now), d[-1]["c"], now)], ["close"])

    def test_quiet_is_low(self):
        d = series(199, seed=11)
        self.assertLess(max(h["score"] for h in M.eval_score(d, ones(d), d[-1]["c"], NOW)), 50)


class TestPattern(unittest.TestCase):
    def labels(self, d):
        return [h["label"] for h in M.eval_pattern(d, NOW, 1e6)]

    def test_surge_start(self):
        d = series(199, noise=0.0005, seed=7)
        rnd = random.Random(7)
        for b in d[:140]:
            b["c"] = b["o"] * (1 + (rnd.random() - .5) * 0.03)
            b["h"], b["l"] = max(b["o"], b["c"]) * 1.002, min(b["o"], b["c"]) * .998
        relink(d)
        L, o = d[-1], d[-2]["c"]
        L.update(o=o, c=o * 1.03, h=o * 1.03 * 1.002, l=o * .998, v=5000)
        self.assertIn("SURGE_START", self.labels(d))

    def test_crash_start(self):
        d = series(199, seed=3)
        o = d[-2]["c"]
        d[-1].update(o=o, c=o * .95, l=o * .95 * .998, h=o * 1.002, v=4000)
        hs = M.eval_pattern(d, NOW, 1e6)
        self.assertEqual([h["label"] for h in hs], ["CRASH_START"])
        self.assertEqual(hs[0]["dir"], -1)
        self.assertEqual(len(hs[0]["conds"]), 3)

    def test_short_top(self):
        d = series(199, seed=5)
        for k in range(len(d) - 12, len(d)):
            o = d[k - 1]["c"]
            d[k].update(o=o, c=o * 1.009, h=o * 1.009 * 1.001, l=o * .999)
        d[-1]["h"], d[-1]["v"] = d[-1]["c"] * 1.03, 4000
        self.assertIn("SHORT_TOP", self.labels(d))

    def test_panic_bottom(self):
        d = series(199, seed=9)
        n = len(d)
        for k in range(n - 13, n - 1):
            o = d[k - 1]["c"]
            d[k].update(o=o, c=o * .99, h=o * 1.001, l=o * .99 * .999)
        P, L = d[-2], d[-1]
        P["v"] = 5000
        L.update(o=P["c"], c=P["c"] * 1.005, l=P["l"] * 1.001, h=P["c"] * 1.006, v=1500)
        self.assertIn("PANIC_BOTTOM", self.labels(d))

    def test_quiet_and_liquidity_filter(self):
        self.assertEqual(self.labels(series(199, seed=11)), [])
        d = series(199, seed=3)
        o = d[-2]["c"]
        d[-1].update(o=o, c=o * .95, l=o * .95 * .998, h=o * 1.002, v=4000)
        self.assertEqual(M.eval_pattern(d, NOW, 1e15), [])          # 거래대금 하한 미달 -> 판별 안 함

    def test_lookback_covers_delayed_run(self):
        d = series(199, seed=3)
        o = d[-2]["c"]
        d[-1].update(o=o, c=o * .95, l=o * .95 * .998, h=o * 1.002, v=4000)
        d.append(dict(t=CS, o=d[-1]["c"], h=d[-1]["c"], l=d[-1]["c"], c=d[-1]["c"], v=1000, val=1e8))
        later = NOW + BAR                                            # 실행이 한 봉 늦어짐
        self.assertIn("CRASH_START", [h["label"] for h in M.eval_pattern(d, later, 1e6, lookback=2)])
        self.assertNotIn("CRASH_START", [h["label"] for h in M.eval_pattern(d, later, 1e6, lookback=1)])


class TestScanAndText(unittest.TestCase):
    def test_scan_top_n_and_alert_text(self):
        d = series(199, seed=3)
        o = d[-2]["c"]
        d[-1].update(o=o, c=o * .95, l=o * .95 * .998, h=o * 1.002, v=4000)

        def raw(bars):
            return [dict(candle_date_time_utc=datetime.fromtimestamp(b["t"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                         opening_price=b["o"], high_price=b["h"], low_price=b["l"], trade_price=b["c"],
                         candle_acc_trade_volume=b["v"], candle_acc_trade_price=b["val"]) for b in reversed(bars)]
        calls = []

        def fm(m, unit, count):
            calls.append(m)
            self.assertIn(unit, (1, M.BAR_MIN))
            return raw(d if unit == M.BAR_MIN else ones(d))
        ticks = [dict(market="KRW-A", trade_price=d[-1]["c"], acc_trade_price_24h=10),
                 dict(market="KRW-B", trade_price=1, acc_trade_price_24h=1), dict(market="BTC-X", acc_trade_price_24h=99)]
        hits = M.scan(ticks, {"KRW-A": dict(korean="에이")}, fm, NOW, top_n=1)
        self.assertEqual(set(calls), {"KRW-A"})
        crash = [h for h in hits if h.get("label") == "CRASH_START"][0]
        self.assertEqual(crash["name"], "에이")
        self.assertEqual(crash["barT"], d[-1]["t"] * 1000)
        txt = M.alert_text(crash)
        self.assertIn("급락 초입", txt)
        self.assertIn("48봉(8시간) 최저가 이탈", txt)
        self.assertIn("10분봉 확정", txt)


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
