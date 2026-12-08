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


class TestMultiBot(unittest.TestCase):
    def test_configs_old_and_new(self):
        old = P.configs(dict(initial_cash=5_000_000, pos_pct=30))                   # 예전 평평한 설정 -> 봇 1
        self.assertEqual([(c["id"], c["name"], c["mode"], c["initial_cash"]) for c in old], [("bot1", "봇 1", "long", 5_000_000)])
        new = P.configs(dict(bots=[dict(id="a", name="장기", mode="long"), dict(id="b", name="단타", mode="short", initial_cash=3_000_000),
                                   dict(id="a", name="중복")] + [dict(id=f"x{i}") for i in range(20)]))
        self.assertEqual(len(new), P.MAX_BOTS)
        self.assertEqual([c["id"] for c in new[:2]], ["a", "b"])
        sh = new[1]
        self.assertEqual((sh["mode"], sh["stop_loss"], sh["take_profit"], sh["max_hold_days"], sh["initial_cash"]), ("short", 5.0, 10.0, 2, 3_000_000))
        self.assertEqual(P.config(dict(mode="weird"))["mode"], "long")

    def test_migrate_old_doc(self):
        d = P.migrate(dict(cash=1, positions={}, trades=[], cache={"KRW-A": {"date": "x"}}))
        self.assertEqual((list(d["bots"]), d["cache"], "cache" in d["bots"]["bot1"]), (["bot1"], {"KRW-A": {"date": "x"}}, False))
        self.assertEqual(P.migrate(None), dict(bots={}, cache={}))

    def test_csv_export(self):
        t = [dict(t="2026-12-08T09:00+09:00", bot="봇 1", mode="short", market="KRW-A", name="에이", side="SELL", price=1.5, qty=2,
                  amount=3, fee=0, pnl=-1, pnl_pct=-25.0, hold_days=0.5, score=40, reason=["손절: x", "근거, 쉼표"])]
        c = P.trades_csv(t)
        self.assertTrue(c.startswith("\ufeff시각,봇,모드,구분"))
        self.assertIn("단기매매(급등·급락)", c)
        self.assertIn('"손절: x / 근거, 쉼표"', c)                              # 쉼표가 있는 칸은 따옴표로 감쌈
        self.assertIn("[봇 1] 매도 에이", P.trades_txt(t))


class TestShortMode(unittest.TestCase):
    def bot(self):
        return Bot(dict(mode="short", initial_cash=1_000_000))

    def hit(self, label=None, dir=1, mins=5, m="KRW-B"):
        k = dict(kind="pattern", label=label, dir=dir) if label else dict(kind="score", dir=dir, score=88)
        return dict(market=m, t=(NOW - timedelta(minutes=mins)).timestamp() * 1000, stage="close", **k)

    def test_buys_on_fresh_10m_buy_signal(self):
        b = self.bot()
        t = b.step(NOW, {"KRW-A": 100.0, "KRW-B": 50.0}, hits=[self.hit("SURGE_START"), self.hit(dir=1)])
        self.assertEqual([(x["market"], x["side"], x["mode"]) for x in t], [("KRW-B", "BUY", "short")])
        self.assertIn("10분봉 매수 신호", t[0]["reason"][0])
        self.assertAlmostEqual(b.st["positions"]["KRW-B"]["cost"], 100_000)          # 단기 기본 1회 10%
        self.assertIn("일봉 1일 상승 확률 70%", t[0]["reason"][0])                     # 매수 직전 단계에서만 일봉 분석
        b2 = self.bot()
        b2.step(NOW, {"KRW-B": 50.0}, hits=[self.hit(dir=1)])                          # 매수 조건 미달이면 분석도 안 함
        self.assertNotIn("KRW-B", b2.calls)

    def test_entry_filters(self):
        # '단기 급등 가속' 하나만으로는 안 삼 / '횡보 후 급등 돌파'는 혼자서도 삼
        self.assertEqual(self.bot().step(NOW, {"KRW-B": 50.0}, hits=[self.hit(dir=1), self.hit(dir=1, mins=12)]), [])
        self.assertEqual(len(self.bot().step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START")])), 1)
        # 08:50~09:20 진입 금지
        k850 = datetime(2026, 12, 5, 23, 55, tzinfo=timezone.utc)                      # 08:55 KST
        hs = [dict(h, t=(k850 - timedelta(minutes=5)).timestamp() * 1000) for h in (self.hit("SURGE_START"), self.hit(dir=1))]
        self.assertEqual(self.bot().step(k850, {"KRW-B": 50.0}, hits=hs), [])
        self.assertTrue(P.in_block(k850) and not P.in_block(k850 + timedelta(minutes=25)))
        # 일봉 1일 상승 확률 45% 미만 / 분석 실패면 안 삼
        hs = [self.hit("SURGE_START"), self.hit(dir=1)]
        self.assertEqual(Bot(dict(mode="short"), an={"KRW-B": res(40)}).step(NOW, {"KRW-B": 50.0}, hits=hs), [])
        self.assertEqual(Bot(dict(mode="short"), an={"KRW-B": RuntimeError("x")}).step(NOW, {"KRW-B": 50.0}, hits=hs), [])

    def test_grace_after_entry(self):
        b = self.bot()
        b.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START"), self.hit(dir=1)])
        t1 = NOW + timedelta(minutes=10)
        one = dict(market="KRW-B", kind="score", dir=-1, score=85, stage="close", t=(t1 - timedelta(minutes=2)).timestamp() * 1000)
        self.assertEqual(b.step(t1, {"KRW-B": 49.5}, hits=[one]), [])                   # 30분 안 반대 신호 하나 → 유지
        self.assertIn("손절", b.step(t1, {"KRW-B": 47.0}, hits=[one])[0]["reason"][0])   # 손절은 그대로
        b2 = self.bot()
        b2.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START"), self.hit(dir=1)])
        two = [one, dict(one, kind="pattern", label="CRASH_START")]
        self.assertIn("매도 신호", b2.step(t1, {"KRW-B": 49.5}, hits=two)[0]["reason"][0])   # 반대 신호 2개면 청산

    def test_guard_price_only(self):
        b = self.bot()
        b.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START"), self.hit(dir=1)])
        t5 = NOW + timedelta(minutes=5)
        self.assertEqual(P.guard(b.cfg, b.st, t5, {"KRW-B": 49.0}), [])
        t = P.guard(b.cfg, b.st, t5, {"KRW-B": 47.4})
        self.assertEqual((t[0]["side"], "5분 점검" in t[0]["reason"][0]), ("SELL", True))
        self.assertEqual((b.st["positions"], b.st["summary"]["n_sells"]), ({}, 1))

    def test_no_buy_when_stale_or_sell_signal(self):
        self.assertEqual(self.bot().step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START", mins=40), self.hit(dir=1, mins=40)]), [])
        self.assertEqual(self.bot().step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START"), self.hit("CRASH_START", dir=-1)]), [])

    def test_sells_on_10m_sell_signal_and_take_profit(self):
        b = self.bot()
        b.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START"), self.hit(dir=1)])
        later = NOW + timedelta(hours=1)                                               # 유예 30분 지난 뒤
        sell = dict(market="KRW-B", kind="score", dir=-1, score=85, stage="close", t=(later - timedelta(minutes=5)).timestamp() * 1000)
        t = b.step(later, {"KRW-B": 50.5}, hits=[sell])
        self.assertIn("매도 신호: 단기 급락 가속", t[0]["reason"][0])
        b2 = self.bot()
        b2.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("SURGE_START"), self.hit(dir=1)])
        self.assertIn("익절", b2.step(NOW + timedelta(hours=1), {"KRW-B": 55.6})[0]["reason"][0])   # +10%


class TestShortSelling(unittest.TestCase):
    def hit(self, label=None, dir=-1, mins=5, m="KRW-B", at=NOW):
        k = dict(kind="pattern", label=label, dir=dir) if label else dict(kind="score", dir=dir, score=88)
        return dict(market=m, t=(at - timedelta(minutes=mins)).timestamp() * 1000, stage="close", **k)

    def test_off_by_default(self):
        b = Bot(dict(mode="short"))
        self.assertEqual(b.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("CRASH_START"), self.hit()]), [])

    def test_short_mode_open_and_take_profit(self):
        b = Bot(dict(mode="short", allow_short=True, initial_cash=1_000_000))
        t = b.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("CRASH_START"), self.hit()])
        self.assertEqual((t[0]["side"], t[0]["market"]), ("SHORT", "KRW-B"))
        self.assertIn("10분봉 매도 신호", t[0]["reason"][0])
        q = b.st["positions"]["KRW-B"]
        self.assertAlmostEqual(b.st["summary"]["equity"], 1_000_000 - 100_000 * P.FEE - 100_000 * P.SLIP, delta=3)   # 진입 직후 = 수수료·미끄러짐만큼 감소
        c = b.step(NOW + timedelta(hours=1), {"KRW-B": 44.5})                                     # 11% 하락 -> 익절
        self.assertEqual(c[0]["side"], "COVER")
        self.assertIn("익절", c[0]["reason"][0])
        exp = q["collateral"] + (q["entry"] - 44.5 * (1 + P.SLIP)) * q["qty"] - q["qty"] * 44.5 * (1 + P.SLIP) * P.FEE - q["cost"]
        self.assertAlmostEqual(c[0]["pnl"], exp, delta=1)
        self.assertGreater(c[0]["pnl"], 0)
        self.assertEqual(b.st["summary"]["win_rate"], 100.0)
        self.assertIn("숏 청산", P.trades_csv(b.st["trades"]))

    def test_short_stop_loss_when_price_rises(self):
        b = Bot(dict(mode="short", allow_short=True))
        b.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("CRASH_START"), self.hit()])
        c = b.step(NOW + timedelta(hours=1), {"KRW-B": 53.0})
        self.assertEqual(c[0]["side"], "COVER")
        self.assertIn("손절", c[0]["reason"][0])
        self.assertLess(c[0]["pnl"], 0)

    def test_short_closed_by_opposite_signal(self):
        b = Bot(dict(mode="short", allow_short=True))
        b.step(NOW, {"KRW-B": 50.0}, hits=[self.hit("CRASH_START"), self.hit()])
        later = NOW + timedelta(hours=1)
        c = b.step(later, {"KRW-B": 49.5}, hits=[self.hit("SURGE_START", dir=1, at=later)])
        self.assertIn("매수 신호: 횡보 후 급등 돌파", c[0]["reason"][0])

    def test_long_mode_short_on_bearish_analysis(self):
        an = {"KRW-A": res(20, -3, active=[("S_EMA150_DN", 0), ("S_BREAKDOWN", 0)], regime="down")}
        b = Bot(dict(allow_short=True), an=an)
        t = b.step(NOW, {"KRW-A": 100.0})
        self.assertEqual(t[0]["side"], "SHORT")
        self.assertIn("하락 쪽", t[0]["reason"][0])
        self.assertEqual(Bot(dict(allow_short=False), an=an).step(NOW, {"KRW-A": 100.0}), [])


class TestConfig(unittest.TestCase):
    def test_clamp_and_types(self):
        c = P.config(dict(initial_cash="5000000", pos_pct=500, max_pos=0, stop_loss="abc", enabled=0, junk=1, reset_id=123, max_hold_days=0.5))
        self.assertEqual(c["max_hold_days"], 0.5)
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


class TestGuardCli(unittest.TestCase):
    def test_check_and_close(self):
        import json
        import tempfile
        from engine import guard as G
        d = tempfile.mkdtemp()
        cfg = dict(bots=[dict(id="b2", name="봇 2", mode="short", initial_cash=1_000_000)])
        b = Bot(cfg["bots"][0])
        with open(os.path.join(d, "paper_config.json"), "w") as f:
            json.dump(cfg, f)
        doc = dict(bots={"b2": b.st}, cache={})
        with open(os.path.join(d, "paper.json"), "w") as f:
            json.dump(doc, f, default=str)
        self.assertEqual(G.main(["--data", d, "--check"]), 1)                       # 보유 없음 → 점검 생략
        b.step(NOW, {"KRW-B": 50.0}, hits=[TestShortMode().hit("SURGE_START"), TestShortMode().hit(dir=1)])
        with open(os.path.join(d, "paper.json"), "w") as f:
            json.dump(dict(bots={"b2": b.st}, cache={}), f, default=str)
        self.assertEqual(G.main(["--data", d, "--check"]), 0)
        G.main(["--data", d, "--no-notify"], fetch=lambda ms: {"KRW-B": 49.0}, now=NOW + timedelta(minutes=5))
        self.assertFalse(os.path.exists(os.path.join(d, "paper_trades_b2.csv")))     # 청산 없음 → 파일 그대로
        G.main(["--data", d, "--no-notify"], fetch=lambda ms: {"KRW-B": 47.0}, now=NOW + timedelta(minutes=5))
        with open(os.path.join(d, "paper.json")) as f:
            self.assertEqual(json.load(f)["bots"]["b2"]["positions"], {})
        with open(os.path.join(d, "paper_trades_b2.csv"), encoding="utf-8") as f:
            self.assertIn("5분 점검", f.read())
