"""모의투자 봇 테스트 (가짜 분석·가격)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import paper as P  # noqa: E402

NOW = datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc)
NAMES = {"KRW-A": "에이", "KRW-B": "비", "KRW-C": "씨"}


def res(p_up3=70, p50=2.0, active=(), regime="flat"):
    return dict(regime=regime, forecast=dict(horizons=[dict(h=h, p_up=p_up3, ret=dict(p50=p50), n_sig=0) for h in (1, 3, 7)],
                                             active_all=[dict(code=c, side=P.catalog.SIGNALS[c][0], age_days=a) for c, a in active]))


class Bot:
    def __init__(self, cfg=None, an=None):
        self.cfg = P.config(cfg or {})
        self.st = P.fresh_state(self.cfg, NOW)
        self.an = an or {}
        self.calls = []

    def analyze(self, m):
        self.calls.append(m)
        v = self.an.get(m, res())
        if isinstance(v, Exception):
            raise v
        return v

    def step(self, now, prices, watch=("KRW-A",), hits=()):
        return P.step(self.cfg, self.st, now, list(watch), list(hits), prices, NAMES, self.analyze)


class TestConfig(unittest.TestCase):
    def test_clamp_and_types(self):
        c = P.config(dict(initial_cash="5000000", pos_pct=500, max_pos=0, stop_loss="abc", enabled=0, junk=1, reset_id=123))
        self.assertEqual((c["initial_cash"], c["pos_pct"], c["max_pos"], c["stop_loss"], c["enabled"], c["reset_id"]),
                         (5_000_000, 100, 1, P.DEFAULTS["stop_loss"], False, "123"))
        self.assertNotIn("junk", c)


class TestScore(unittest.TestCase):
    def test_components(self):
        an = P.summarize(res(70, 2.0, active=[("S_RESIST", 0), ("B_BREAKOUT", 1)], regime="up"))
        hit = dict(kind="pattern", label="SURGE_START", dir=1, t=NOW.timestamp() * 1000)
        s, why, cs = P.score(an, [hit], NOW.timestamp() * 1000)
        d = max(-20, min(20, (cs["buy"] - cs["sell"]) / 4))
        self.assertAlmostEqual(s, 50 + 12 + 6 + d)                                  # 상승 확률 +12, 중앙값 +6, 신호 차이/4
        self.assertGreater(cs["buy"], cs["sell"])
        self.assertTrue(any("매수점수" in w for w in why))
        self.assertTrue(any("거래량 동반 고점 돌파" in w for w in why))
        low = P.summarize(res(0, -20, active=[("S_EMA150_DN", 0), ("S_BREAKDOWN", 0)], regime="down"))
        self.assertEqual(P.score(low, [dict(kind="pattern", label="CRASH_START", dir=-1, t=0)], 0)[0], 0.0)


class TestEquityThin(unittest.TestCase):
    def test_interval_and_thinning(self):
        eq, t0 = [], NOW
        for k in range(6 * 24 * 5):                       # 10분마다 5일
            t = t0 + timedelta(minutes=10 * k)
            eq = P.thin_equity(eq, t.astimezone(P.KST).isoformat(timespec="minutes"), 100 + k, t, k == 7)
        ts = [datetime.fromisoformat(p[0]) for p in eq]
        end = t0 + timedelta(minutes=10 * (6 * 24 * 5 - 1))
        recent = [x for x in ts if x >= end - timedelta(hours=48)]
        self.assertTrue(90 <= len(recent) <= 100)                       # 최근 48시간: 30분 간격(약 97개)
        old = [x for x in ts if x < end - timedelta(hours=48)]
        self.assertTrue(all((b - a).total_seconds() >= 6 * 3600 for a, b in zip(old, old[1:])))
        self.assertLess(len(eq), 120)


class TestCommitCheck(unittest.TestCase):
    def test_volatile_only_is_skipped(self):
        import json
        from engine import commitcheck as C
        old = dict(updated_at="a", coins=[dict(market="KRW-A", price=1.0, signals=[1])], sent={"k": "t"})
        same = dict(updated_at="b", coins=[dict(market="KRW-A", price=2.0, signals=[1])], sent={"k": "t"})
        new_sig = dict(updated_at="b", coins=[dict(market="KRW-A", price=2.0, signals=[1, 2])], sent={"k": "t"})
        H = lambda p: json.dumps(old)  # noqa: E731
        self.assertIsNone(C.meaningful(["docs/data/signals.json"], H, lambda p: json.dumps(same)))
        self.assertEqual(C.meaningful(["docs/data/signals.json"], H, lambda p: json.dumps(new_sig)), "docs/data/signals.json")
        self.assertEqual(C.meaningful(["docs/data/new.json"], lambda p: None, lambda p: "{}"), "docs/data/new.json")


class TestTrading(unittest.TestCase):
    def test_buy_accounting_and_daily_cache(self):
        b = Bot(dict(initial_cash=1_000_000, pos_pct=20))
        t = b.step(NOW, {"KRW-A": 100.0})
        self.assertEqual([x["side"] for x in t], ["BUY"])
        q = b.st["positions"]["KRW-A"]
        self.assertAlmostEqual(q["cost"], 200_000)
        self.assertAlmostEqual(b.st["cash"], 800_000)
        self.assertAlmostEqual(q["entry"], 100 * (1 + P.SLIP))
        self.assertAlmostEqual(q["qty"], 200_000 * (1 - P.FEE) / q["entry"])
        b.step(NOW + timedelta(minutes=30), {"KRW-A": 100.0})
        self.assertEqual(b.calls, ["KRW-A"])                                   # 같은 날은 다시 분석 안 함
        b.step(NOW + timedelta(days=1), {"KRW-A": 100.0})
        self.assertEqual(b.calls, ["KRW-A", "KRW-A"])
        self.assertEqual(len(b.st["positions"]), 1)                            # 이미 보유 -> 추가 매수 없음

    def test_no_buy_when_sell_score_higher(self):
        an = {"KRW-A": res(80, 3, active=[("S_EMA150_DN", 0), ("S_BREAKDOWN", 0)])}
        b = Bot(an=an)
        self.assertEqual(b.step(NOW, {"KRW-A": 100.0}), [])
        r = b.st["candidates"][0]
        self.assertGreater(r["sell"], r["buy"])

    def test_no_buy_when_weak_or_disabled(self):
        self.assertEqual(Bot(an={"KRW-A": res(52, 0.1)}).step(NOW, {"KRW-A": 100.0}), [])
        self.assertEqual(Bot(dict(enabled=False)).step(NOW, {"KRW-A": 100.0}), [])

    def test_stop_loss_and_pnl(self):
        b = Bot(dict(stop_loss=5))
        b.step(NOW, {"KRW-A": 100.0})
        t = b.step(NOW + timedelta(hours=1), {"KRW-A": 94.0})
        self.assertEqual(t[0]["side"], "SELL")
        self.assertIn("손절", t[0]["reason"][0])
        self.assertLess(t[0]["pnl"], 0)
        self.assertAlmostEqual(b.st["summary"]["equity"], b.st["cash"], delta=1)
        self.assertEqual(b.st["summary"]["win_rate"], 0.0)
        self.assertEqual(b.step(NOW + timedelta(hours=2), {"KRW-A": 94.0}), [])   # 6시간 재매수 금지

    def test_take_profit_trailing_and_warning(self):
        b = Bot(dict(take_profit=12, trail=4))
        b.step(NOW, {"KRW-A": 100.0})
        self.assertIn("익절", b.step(NOW + timedelta(hours=1), {"KRW-A": 113.0})[0]["reason"][0])
        b2 = Bot(dict(take_profit=12, trail=4))
        b2.step(NOW, {"KRW-A": 100.0})
        self.assertEqual(b2.step(NOW + timedelta(hours=1), {"KRW-A": 107.0}), [])        # 최고 +6.9%
        self.assertIn("수익 보호", b2.step(NOW + timedelta(hours=2), {"KRW-A": 102.5})[0]["reason"][0])
        b3 = Bot()
        b3.step(NOW, {"KRW-A": 100.0})
        hit = dict(market="KRW-A", kind="pattern", label="SHORT_TOP", dir=-1, t=(NOW + timedelta(hours=1)).timestamp() * 1000)
        self.assertIn("매도 신호: 단기 과열 고점", b3.step(NOW + timedelta(hours=1), {"KRW-A": 101.0}, hits=[hit])[0]["reason"][0])

    def test_score_drop_and_expiry(self):
        an = {"KRW-A": res(70, 2)}
        b = Bot(dict(max_hold_days=3), an=an)
        b.step(NOW, {"KRW-A": 100.0})
        an["KRW-A"] = res(20, -3)
        self.assertIn("점수 하락", b.step(NOW + timedelta(days=1), {"KRW-A": 100.0})[0]["reason"][0])
        b2 = Bot(dict(max_hold_days=3))
        b2.step(NOW, {"KRW-A": 100.0})
        self.assertIn("보유 기간 만료", b2.step(NOW + timedelta(days=3), {"KRW-A": 100.0})[0]["reason"][0])

    def test_candidates_max_pos_and_errors(self):
        an = {"KRW-A": res(70, 2), "KRW-B": res(80, 3), "KRW-C": ValueError("boom")}
        b = Bot(dict(max_pos=1), an=an)
        hits = [dict(market="KRW-B", kind="score", dir=1, score=85, t=NOW.timestamp() * 1000),
                dict(market="KRW-C", kind="score", dir=1, score=85, t=NOW.timestamp() * 1000)]
        t = b.step(NOW, {"KRW-A": 100.0, "KRW-B": 50.0, "KRW-C": 10.0}, hits=hits)
        self.assertEqual([x["market"] for x in t], ["KRW-B"])                  # 점수 높은 것 하나만 (최대 1개)
        c = {r["market"]: r for r in b.st["candidates"]}
        self.assertIsNone(c["KRW-C"]["score"])
        self.assertIn("boom", c["KRW-C"]["why"][0])
        old = dict(market="KRW-C", kind="score", dir=1, score=85, t=(NOW - timedelta(hours=4)).timestamp() * 1000)
        b2 = Bot(an=an)
        b2.step(NOW, {"KRW-A": 100.0}, hits=[old])
        self.assertNotIn("KRW-C", [r["market"] for r in b2.st["candidates"]])  # 3시간 지난 특이 코인은 후보 제외


if __name__ == "__main__":
    unittest.main(verbosity=2)
