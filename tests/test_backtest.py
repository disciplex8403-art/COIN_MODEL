"""규칙 검증(백테스트) 테스트 (합성 일봉)."""
import json
import math
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import backtest as BT, net  # noqa: E402

TODAY = date(2026, 12, 4)


def daily(n=500, seed=0):
    """오르내림이 있는 일봉 (오래된 것부터, 오늘 봉 포함)."""
    out, p = [], 1000.0
    for k in range(n):
        d = TODAY - timedelta(days=n - 1 - k)
        drift = 0.03 * math.sin(k / 9.0 + seed) + 0.004 * math.cos(k / 2.3)
        o, c = p, p * (1 + drift)
        out.append(dict(t=d, o=o, h=max(o, c) * 1.01, l=min(o, c) * 0.99, c=c, v=100 + 80 * (k % 7 == 0)))
        p = c
    return out


class TestRun(unittest.TestCase):
    def setUp(self):
        self.c = daily()
        self.fd = lambda m, total: self.c[-total:]

    def test_events_and_stats(self):
        r = BT.run("KRW-XRP", "2026-06-01", "2026-11-30", "리플", today=TODAY, fetch_daily=self.fd, fetch_dv=lambda t: None)
        self.assertNotIn("error", r)
        self.assertEqual(r["start"], "2026-06-01")
        self.assertEqual(r["end"], "2026-11-30")
        self.assertEqual(len(r["prices"]), (date(2026, 11, 30) - date(2026, 6, 1)).days + 1)
        self.assertTrue(r["events"], "이 데이터에서는 신호가 나야 함")
        for e in r["events"]:
            self.assertTrue("2026-06-01" <= e["date"] <= "2026-11-30")
            self.assertNotEqual(e["rule_id"], 1)
            i = [p[0] for p in r["prices"]].index(e["date"])
            if e["fwd"]["7"] is not None and i + 7 < len(r["prices"]):
                self.assertAlmostEqual(e["fwd"]["7"], (r["prices"][i + 7][1] / e["price"] - 1) * 100, places=1)
        st = r["stats"]
        self.assertTrue(st)
        keys = [(s["enough"], s["hit"] if s["hit"] is not None else -1) for s in st]
        self.assertEqual(keys, sorted(keys, reverse=True))           # 신뢰도 높은 순
        for s in st:
            self.assertEqual(s["n"], len([e for e in r["events"] if e["code"] == s["code"]]))
            self.assertIn(s["side"], ("BUY", "SELL"))
        self.assertIn(r["regime"], ("up", "down", "flat"))

    def test_end_capped_to_yesterday_and_errors(self):
        r = BT.run("KRW-XRP", "2026-11-20", "2026-12-31", today=TODAY, fetch_daily=self.fd, fetch_dv=lambda t: None)
        self.assertEqual(r["end"], "2026-12-03")
        self.assertIn("error", BT.run("KRW-XRP", "2026-12-04", "2026-12-04", today=TODAY, fetch_daily=self.fd, fetch_dv=lambda t: None))
        short = lambda m, total: self.c[-20:]  # noqa: E731
        self.assertIn("60일", BT.run("KRW-NEW", "2026-11-20", "2026-12-01", today=TODAY, fetch_daily=short, fetch_dv=lambda t: None)["error"])

    def test_stats_direction(self):
        ev = [dict(code="B_MA50_UP", side="BUY", fwd={"1": 1, "3": 2, "7": 5, "14": 1}),
              dict(code="B_MA50_UP", side="BUY", fwd={"1": 1, "3": 2, "7": -1, "14": 1}),
              dict(code="B_MA50_UP", side="BUY", fwd={"1": 1, "3": 2, "7": 3, "14": None}),
              dict(code="S_MA50_DN", side="SELL", fwd={"1": -1, "3": -2, "7": -4, "14": -1})]
        st = BT.stats(ev)
        self.assertEqual((st[0]["code"], st[0]["side"], st[0]["hit"], st[0]["n"]), ("B_MA50_UP", "BUY", 66.67, 3))
        self.assertTrue(st[0]["enough"])
        sell = [s for s in st if s["side"] == "SELL"][0]
        self.assertEqual((sell["hit"], sell["avg"]["7"], sell["enough"]), (100.0, 4.0, False))   # 매도는 하락이 '적중'
        self.assertEqual(st[0]["avg"]["14"], 1.0)                                                  # 없는 값은 평균에서 제외


class TestForecast(unittest.TestCase):
    def test_forecast_shape_and_order(self):
        c = daily()
        r = BT.run("KRW-XRP", "2026-06-01", "2026-12-03", today=TODAY, fetch_daily=lambda m, n: c[-n:], fetch_dv=lambda t: None)
        f = r["forecast"]
        self.assertEqual(f["base_date"], "2026-12-03")
        self.assertEqual([h["h"] for h in f["horizons"]], [1, 3, 7])
        for h in f["horizons"]:
            self.assertTrue(0 <= h["p_up"] <= 100)
            p = h["price"]
            self.assertTrue(p["p10"] <= p["p25"] <= p["p50"] <= p["p75"] <= p["p90"])
            self.assertAlmostEqual(p["p50"], f["price"] * (1 + h["ret"]["p50"] / 100), delta=f["price"] * 1e-3)

    def test_no_signal_equals_base(self):
        c = [dict(t=TODAY - timedelta(days=400 - k), o=100.0, h=101.0, l=99.0, c=100.0 * (1.01 if k % 2 else 1.0), v=100) for k in range(400)]
        f = BT.forecast(c[:-1], [], [], [])
        for h in f["horizons"]:
            self.assertEqual((h["n_sig"], h["weight"]), (0, 0.0))
            self.assertEqual(h["p_up"], h["p_up_base"])

    def test_signal_shifts_probability(self):
        c = daily()[:-1]
        ev = [dict(code="B_MA50_UP", side="BUY", fwd={"1": 2.0, "3": 3.0, "7": 5.0, "14": 6.0}) for _ in range(20)]
        st = BT.stats(ev)
        f = BT.forecast(c, ev, [dict(code="B_MA50_UP", name="50일선 회복", side="BUY", date="2026-12-03", text="", age_days=0)], st)
        h7 = [h for h in f["horizons"] if h["h"] == 7][0]
        self.assertEqual(h7["n_sig"], 20)
        self.assertAlmostEqual(h7["weight"], 0.8)
        self.assertGreater(h7["p_up"], h7["p_up_base"])                    # 과거에 전부 오른 신호 -> 상승 확률 증가
        self.assertEqual(f["active"][0]["hit"], 100.0)


class TestProcess(unittest.TestCase):
    def test_request_to_result_and_cleanup(self):
        c = daily()
        orig = BT.upbit.fetch_daily, BT.derivs.fetch
        BT.upbit.fetch_daily, BT.derivs.fetch = (lambda m, total: c[-total:]), (lambda t: None)
        try:
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(os.path.join(d, "bt"))
                json.dump([dict(market="KRW-XRP", korean="리플")], open(os.path.join(d, "markets.json"), "w"))
                now = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)
                rid = f"{int(now.timestamp() * 1000)}-xrp"
                json.dump(dict(market="KRW-XRP", start="2026-10-01", end="2026-11-30"), open(os.path.join(d, "bt", f"req_{rid}.json"), "w"))
                json.dump(dict(market="KRW-X", start="bad", end="2026-11-30"), open(os.path.join(d, "bt", f"req_{rid}-bad.json"), "w"))
                old = os.path.join(d, "bt", f"{int((now.timestamp() - 8 * 86400) * 1000)}-old.json")
                json.dump({}, open(old, "w"))
                done = BT.process(d, today=TODAY, now=now)
                self.assertEqual(sorted(done), sorted([rid, f"{rid}-bad"]))
                res = json.load(open(os.path.join(d, "bt", f"{rid}.json")))
                self.assertEqual((res["id"], res["name"], res["request"]["market"]), (rid, "리플", "KRW-XRP"))
                self.assertIn("분석 실패", json.load(open(os.path.join(d, "bt", f"{rid}-bad.json")))["error"])
                self.assertFalse([p for p in os.listdir(os.path.join(d, "bt")) if p.startswith("req_")])
                self.assertFalse(os.path.exists(old))                                              # 7일 지난 결과 삭제
        finally:
            BT.upbit.fetch_daily, BT.derivs.fetch = orig


class TestDerivsQuiet(unittest.TestCase):
    def test_fallback_errors_not_logged(self):
        from engine import derivs

        def blocked(t):
            net.LOG.append("https://api.bybit.com/v5/market/open-interest 실패: HTTP 403")
            return [], []
        n = len(net.LOG)
        self.assertIsNone(derivs.fetch("SANC", [("Bybit", blocked), ("Binance", blocked)]))
        self.assertEqual(len(net.LOG), n)


if __name__ == "__main__":
    unittest.main(verbosity=2)
