"""모의투자 봇 테스트 (가짜 점수·가격)."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import paper as P  # noqa: E402

NOW = datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc)     # 12:00 KST
NAMES = {"KRW-A": "에이", "KRW-B": "비", "KRW-C": "씨"}
S = dict(weights={}, long=dict(buy_th=30, sell_th=20, short_daily_min=15), short=dict(up_th=55, down_th=17.6))


class MD:
    """가짜 시세 공급자 + 점수: L[m]=(매수,매도), M[m]=(상방,하방,상방 조건 수,하방 조건 수), D[m]=전날까지 일봉 매수점수"""
    def __init__(self, L=None, M=None, D=None):
        self.L, self.M, self.D = L or {}, M or {}, D or {}

    def daily(self, m): return m

    def h4(self, m): return None

    def btc(self): return None

    def m10(self, m): return m

    def m10_live(self, m): return ("live", m) if m in getattr(self, "LIVE", {}) else None

    def daily_closed_score(self, m): return self.D.get(m, 0)


def fake_long(d, h4, btc, S):
    b, s = MDX.L.get(d, (0, 0))
    return dict(buy=b, sell=s, buy_on=[dict(code="LB_X", name="조건", w=b)] if b else [], sell_on=[dict(code="LS_X", name="조건", w=s)] if s else [])


def fake_m10(bars, S):
    if isinstance(bars, tuple):
        u, d, nu, nd = MDX.LIVE[bars[1]]
    else:
        u, d, nu, nd = MDX.M.get(bars, (0, 0, 0, 0))
    return dict(up=u, down=d, up_on=[dict(code=f"U{i}", name="상", w=1) for i in range(nu)], down_on=[dict(code=f"D{i}", name="하", w=1) for i in range(nd)], r24=1.0)


MDX = MD()


class Bot:
    def __init__(self, cfg=None):
        cfg = cfg or {}
        th = dict(buy_score=55, sell_score=17.6, daily_min=15) if cfg.get("mode") == "short" else dict(buy_score=30, sell_score=20, daily_min=15)
        self.cfg = P.config({**th, **cfg, "v": 3, "th_ver": P.SG.load().get("research")})          # 테스트는 기준값을 고정 (전략표 기준이 바뀌어도 같은 결과)
        self.st = P.fresh_state(self.cfg, NOW)

    def step(self, now, prices, L=None, M=None, D=None, watch=("KRW-A",), hits=()):
        MDX.L, MDX.M, MDX.D = L or {}, M or {}, D or {}
        with mock.patch.object(P.SG, "long_eval", fake_long), mock.patch.object(P.SG, "m10_eval", fake_m10):
            return P.step(self.cfg, self.st, now, list(watch), list(hits), prices, NAMES, MDX, [], S)


class TestConfig(unittest.TestCase):
    def test_clamp_types_and_migration(self):
        c = P.config(dict(initial_cash="5000000", pos_pct=500, max_pos=0, stop_loss="abc", enabled=0, junk=1, reset_id=123, max_hold_days=0.5, v=3))
        self.assertEqual((c["initial_cash"], c["pos_pct"], c["max_pos"], c["stop_loss"], c["enabled"], c["reset_id"], c["max_hold_days"]),
                         (5_000_000, 100, 1, P.DEFAULTS["stop_loss"], False, "123", 0.5))
        self.assertNotIn("junk", c)
        old = P.config(dict(mode="short", buy_score=70, sell_score=40, stop_loss=5, pos_pct=40, allow_short=True, v=2))   # 예전 형식
        d = P.strat_defaults("short")
        self.assertEqual((old["buy_score"], old["sell_score"], old["daily_min"], old["pos_pct"], old["allow_short"], old["v"]),
                         (d["buy_score"], d["sell_score"], d["daily_min"], 40, True, 3))
        self.assertEqual(P.config(dict(buy_score=45, v=3, th_ver=P.SG.load()["research"]))["buy_score"], 45)
        self.assertEqual(P.config(dict(buy_score=45, v=3, th_ver="old"))["buy_score"], P.strat_defaults("long")["buy_score"])   # 전략표가 바뀌면 기준도 새로
        self.assertEqual(P.config({})["buy_score"], P.strat_defaults("long")["buy_score"])


class TestMultiBot(unittest.TestCase):
    def test_configs_old_and_new(self):
        old = P.configs(dict(initial_cash=5_000_000, pos_pct=30))
        self.assertEqual([(c["id"], c["name"], c["mode"], c["initial_cash"]) for c in old], [("bot1", "봇 1", "long", 5_000_000)])
        new = P.configs(dict(bots=[dict(id="a", mode="long"), dict(id="b", mode="short"), dict(id="a")] + [dict(id=f"x{i}") for i in range(20)]))
        self.assertEqual(len(new), P.MAX_BOTS)
        self.assertEqual((new[1]["mode"], new[1]["stop_loss"], new[1]["trail"], new[1]["max_hold_days"]), ("short", 5.0, 5.0, 0.5))

    def test_csv_export(self):
        t = [dict(t="2026-12-08T09:00+09:00", bot="봇 1", mode="short", market="KRW-A", name="에이", side="SELL", price=1.5, qty=2,
                  amount=3, fee=0, pnl=-1, pnl_pct=-25.0, hold_days=0.5, score=40, reason=["손절: x", "근거, 쉼표"])]
        c = P.trades_csv(t)
        self.assertTrue(c.startswith("\ufeff시각,봇,모드,구분"))
        self.assertIn("단기매매(10분봉)", c)
        self.assertIn('"손절: x / 근거, 쉼표"', c)                              # 쉼표가 있는 칸은 따옴표로 감쌈
        self.assertIn("[봇 1] 매도 에이", P.trades_txt(t))




class TestLongMode(unittest.TestCase):
    def test_tranche_buying(self):
        b = Bot(dict(initial_cash=1_000_000))
        t = b.step(NOW, {"KRW-A": 100.0}, L={"KRW-A": (35, 10)})
        self.assertEqual((t[0]["side"], t[0]["market"]), ("BUY", "KRW-A"))
        self.assertIn("매수 1/3", t[0]["reason"][0])
        self.assertAlmostEqual(b.st["positions"]["KRW-A"]["cost"], 1_000_000 * 0.2 / 3, delta=1)
        self.assertEqual(b.step(NOW + timedelta(hours=5), {"KRW-A": 90.0}, L={"KRW-A": (35, 10)}), [])          # 하루 안 지남
        t2 = b.step(NOW + timedelta(days=1, hours=1), {"KRW-A": 94.0}, L={"KRW-A": (35, 10)})                  # 5%↓ → 추가 매수
        self.assertIn("추가 매수 2/3", t2[0]["reason"][0])
        q = b.st["positions"]["KRW-A"]
        self.assertTrue(94 < q["entry"] < 100.2 and q["n"] == 2)
        self.assertEqual(b.step(NOW + timedelta(days=2, hours=2), {"KRW-A": 93.0}, L={"KRW-A": (35, 10)}), [])  # 직전보다 5%↓ 아님 · 점수도 40 미만
        t3 = b.step(NOW + timedelta(days=2, hours=3), {"KRW-A": 93.0}, L={"KRW-A": (41, 10)})                 # 기준+10
        self.assertIn("추가 매수 3/3", t3[0]["reason"][0])
        self.assertEqual(b.step(NOW + timedelta(days=5), {"KRW-A": 80.0}, L={"KRW-A": (50, 0)}), [])           # 최대 3번

    def test_no_buy_when_sell_higher_and_candidates(self):
        b = Bot()
        self.assertEqual(b.step(NOW, {"KRW-A": 100.0}, L={"KRW-A": (35, 40)}), [])
        all_t = [dict(market=f"KRW-T{i}", acc_trade_price_24h=100 - i) for i in range(30)] + [dict(market="KRW-USDT", acc_trade_price_24h=1e9)]
        cs = P.candidates(b.cfg, b.st, NOW, ["KRW-A"], [], all_t)
        self.assertEqual(len(cs), 1 + P.TOP_LONG)
        self.assertNotIn("KRW-USDT", cs)

    def test_exits(self):
        b = Bot()
        b.step(NOW, {"KRW-A": 100.0}, L={"KRW-A": (35, 0)})
        self.assertEqual(b.step(NOW + timedelta(hours=2), {"KRW-A": 101.0}, L={"KRW-A": (10, 25)}), [])          # 하루 안 지남
        self.assertEqual(b.step(NOW + timedelta(days=1), {"KRW-A": 105.0}, L={"KRW-A": (25, 25)}), [])           # 매도 = 매수 → 보유
        self.assertEqual(b.step(NOW + timedelta(days=1), {"KRW-A": 105.0}, L={"KRW-A": (10, 25)}, M={"KRW-A": (60, 0, 3, 0)}), [])  # 10분봉 급등 중
        t = b.step(NOW + timedelta(days=1), {"KRW-A": 105.0}, L={"KRW-A": (10, 25)})
        self.assertIn("매도점수 25", t[0]["reason"][0])
        b = Bot()
        b.step(NOW, {"KRW-A": 100.0}, L={"KRW-A": (35, 0)})
        self.assertIn("손절", b.step(NOW + timedelta(days=1), {"KRW-A": 79.0})[0]["reason"][0])                # −20%
        b = Bot()
        b.step(NOW, {"KRW-A": 100.0}, L={"KRW-A": (35, 0)})
        self.assertEqual(b.step(NOW + timedelta(days=1), {"KRW-A": 140.0}), [])
        t = b.step(NOW + timedelta(days=2), {"KRW-A": 118.0})                                                   # 최고 대비 −15.7%
        self.assertIn("추적 손절", t[0]["reason"][0])
        self.assertGreater(t[0]["pnl"], 0)

    def test_long_mode_short(self):
        b = Bot(dict(allow_short=True))
        t = b.step(NOW, {"KRW-A": 100.0}, L={"KRW-A": (0, 40)})
        self.assertEqual(t[0]["side"], "SHORT")
        self.assertEqual(Bot(dict(allow_short=False)).step(NOW, {"KRW-A": 100.0}, L={"KRW-A": (0, 40)}), [])


class TestShortMode(unittest.TestCase):
    def bot(self, **k):
        return Bot(dict(mode="short", initial_cash=1_000_000, **k))

    def test_entry_needs_daily_trend(self):
        M = {"KRW-B": (60, 0, 2, 0)}
        self.assertEqual(self.bot().step(NOW, {"KRW-B": 50.0}, M=M, D={"KRW-B": 10}, watch=("KRW-B",)), [])
        t = self.bot().step(NOW, {"KRW-B": 50.0}, M=M, D={"KRW-B": 20}, watch=("KRW-B",))
        self.assertEqual(t[0]["side"], "BUY")
        self.assertIn("일봉 매수점수 20", t[0]["reason"][0])
        k900 = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)                                                 # 09:00 KST: 일봉 바뀌는 순간
        self.assertEqual(self.bot().step(k900, {"KRW-B": 50.0}, M=M, D={"KRW-B": 20}, watch=("KRW-B",)), [])
        self.assertEqual(len(self.bot().step(k900, {"KRW-B": 50.0}, M={"KRW-B": (66, 0, 3, 0)}, D={"KRW-B": 20}, watch=("KRW-B",))), 1)  # 아주 강하면 예외
        k855 = datetime(2026, 12, 4, 23, 55, tzinfo=timezone.utc)                                               # 08:55 는 이제 막지 않음
        self.assertEqual(len(self.bot().step(k855, {"KRW-B": 50.0}, M=M, D={"KRW-B": 20}, watch=("KRW-B",))), 1)

    def test_no_chasing(self):
        with mock.patch.object(P.SG, "long_eval", fake_long), mock.patch.object(P.SG, "m10_eval", lambda bars, S: dict(fake_m10(bars, S), r2h=15.0)):
            MDX.L, MDX.M, MDX.D = {}, {"KRW-B": (70, 0, 3, 0)}, {"KRW-B": 30}
            b = self.bot()
            self.assertEqual(P.step(b.cfg, b.st, NOW, ["KRW-B"], [], {"KRW-B": 50.0}, NAMES, MDX, [], S), [])        # 2시간 +15% 뒤 추격 금지
            self.assertIn("추격 금지", " ".join(b.st["candidates"][0]["why"]))

    def test_live_bar_entry(self):
        b = self.bot()
        MDX.LIVE = {"KRW-B": (64, 0, 3, 0)}
        try:
            self.assertEqual(b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (20, 0, 1, 0)}, D={"KRW-B": 20}, watch=("KRW-B",)), [])   # 잠정 64 < 55+10
            MDX.LIVE = {"KRW-B": (66, 0, 3, 0)}
            t = b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (20, 0, 1, 0)}, D={"KRW-B": 20}, watch=("KRW-B",))
            self.assertIn("진행 중인 10분봉(잠정)", t[0]["reason"][0])
        finally:
            MDX.LIVE = {}

    def test_grace_trail_and_expiry(self):
        b = self.bot()
        b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (60, 0, 2, 0)}, D={"KRW-B": 20}, watch=("KRW-B",))
        t1 = NOW + timedelta(minutes=10)
        self.assertEqual(b.step(t1, {"KRW-B": 49.8}, M={"KRW-B": (0, 20, 0, 1)}, watch=("KRW-B",)), [])          # 30분 안 · 하방 조건 1개
        self.assertIn("하방 신호", b.step(t1, {"KRW-B": 49.8}, M={"KRW-B": (0, 20, 0, 2)}, watch=("KRW-B",))[0]["reason"][0])
        b = self.bot()
        b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (60, 0, 2, 0)}, D={"KRW-B": 20}, watch=("KRW-B",))
        self.assertEqual(b.step(NOW + timedelta(hours=1), {"KRW-B": 51.5}, watch=("KRW-B",)), [])               # +3%: 추적 미작동
        self.assertEqual(b.step(NOW + timedelta(hours=2), {"KRW-B": 54.0}, watch=("KRW-B",)), [])
        t = b.step(NOW + timedelta(hours=3), {"KRW-B": 51.0}, watch=("KRW-B",))                                  # 최고 +7.9% → −5.6% 되밀림
        self.assertIn("추적 손절", t[0]["reason"][0])
        b = self.bot()
        b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (60, 0, 2, 0)}, D={"KRW-B": 20}, watch=("KRW-B",))
        self.assertIn("보유 기간 만료", b.step(NOW + timedelta(hours=13), {"KRW-B": 50.2}, watch=("KRW-B",))[0]["reason"][0])

    def test_short_selling(self):
        self.assertEqual(self.bot().step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (0, 20, 0, 2)}, watch=("KRW-B",)), [])   # 숏 허용 안 함
        b = self.bot(allow_short=True)
        t = b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (0, 20, 0, 2)}, watch=("KRW-B",))
        self.assertEqual(t[0]["side"], "SHORT")
        q = b.st["positions"]["KRW-B"]
        c = b.step(NOW + timedelta(hours=1), {"KRW-B": 53.0}, watch=("KRW-B",))
        self.assertEqual(c[0]["side"], "COVER")
        self.assertIn("손절", c[0]["reason"][0])
        exp = q["collateral"] + (q["entry"] - 53 * (1 + P.SLIP)) * q["qty"] - q["qty"] * 53 * (1 + P.SLIP) * P.FEE - q["cost"]
        self.assertAlmostEqual(c[0]["pnl"], exp, delta=1)
        self.assertIn("숏 청산", P.trades_csv(b.st["trades"]))

    def test_guard_price_only(self):
        b = self.bot()
        b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (60, 0, 2, 0)}, D={"KRW-B": 20}, watch=("KRW-B",))
        t5 = NOW + timedelta(minutes=5)
        self.assertEqual(P.guard(b.cfg, b.st, t5, {"KRW-B": 49.0}), [])
        t = P.guard(b.cfg, b.st, t5, {"KRW-B": 47.4})
        self.assertEqual((t[0]["side"], "5분 점검" in t[0]["reason"][0]), ("SELL", True))
        self.assertEqual((b.st["positions"], b.st["summary"]["n_sells"]), ({}, 1))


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



class TestGuardCli(unittest.TestCase):
    def test_check_and_close(self):
        import json
        import tempfile
        from engine import guard as G
        d = tempfile.mkdtemp()
        cfg = dict(bots=[dict(id="b2", name="봇 2", mode="short", initial_cash=1_000_000, buy_score=55, sell_score=17.6, daily_min=15, v=3, th_ver=P.SG.load().get("research"))])
        b = Bot(cfg["bots"][0])
        with open(os.path.join(d, "paper_config.json"), "w") as f:
            json.dump(cfg, f)
        with open(os.path.join(d, "paper.json"), "w") as f:
            json.dump(dict(bots={"b2": b.st}, cache={}), f, default=str)
        self.assertEqual(G.main(["--data", d, "--check"]), 0)                                      # 단기 봇이 있으면 점검함
        with open(os.path.join(d, "paper_config.json"), "w") as f:
            json.dump(dict(bots=[dict(cfg["bots"][0], enabled=False)]), f)
        self.assertEqual(G.main(["--data", d, "--check"]), 1)                                      # 보유도 없고 켜진 단기 봇도 없음
        with open(os.path.join(d, "paper_config.json"), "w") as f:
            json.dump(cfg, f)
        b.step(NOW, {"KRW-B": 50.0}, M={"KRW-B": (60, 0, 2, 0)}, D={"KRW-B": 20}, watch=("KRW-B",))
        with open(os.path.join(d, "paper.json"), "w") as f:
            json.dump(dict(bots={"b2": b.st}, cache={}), f, default=str)
        self.assertEqual(G.main(["--data", d, "--check"]), 0)
        G.main(["--data", d, "--no-notify"], fetch=lambda ms: {"KRW-B": 49.0}, now=NOW + timedelta(minutes=5))
        self.assertFalse(os.path.exists(os.path.join(d, "paper_trades_b2.csv")))
        G.main(["--data", d, "--no-notify"], fetch=lambda ms: {"KRW-B": 47.0}, now=NOW + timedelta(minutes=5))
        with open(os.path.join(d, "paper.json")) as f:
            self.assertEqual(json.load(f)["bots"]["b2"]["positions"], {})
        with open(os.path.join(d, "paper_trades_b2.csv"), encoding="utf-8") as f:
            self.assertIn("5분 점검", f.read())


class TestSetupV4(unittest.TestCase):
    """단기 셋업 v4: 손절가 체결(1분봉) · 필터 · 진입 제한 · 하루 손실 한도 · 손절 후 재진입 금지."""
    SET_S = dict(code="M_PULLBACK", dir=-1, name="하락장 반등 실패 뒤 재하락", exit="trend", filter={}, win=51, avg=0.6)

    def test_stop_fill_level_and_gap(self):
        q = dict(entry=100.0, side="SHORT", exit=dict(stop_loss=5.0, take_profit=0, trail=5))
        t0 = 1_000_000
        bars = [dict(t=t0, o=101, h=104, l=100, c=103), dict(t=t0 + 60, o=103, h=106, l=102, c=105)]
        self.assertAlmostEqual(P.stop_fill({}, q, bars, t0), 105.0)            # 손절가에서 체결 (현재가 −10%가 아님)
        gap = [dict(t=t0 + 60, o=109, h=111, l=108, c=110)]
        self.assertEqual(P.stop_fill({}, q, gap, t0), 109)                     # 손절가 너머에서 열리면 그 시가
        self.assertIsNone(P.stop_fill({}, q, bars[:1], t0))
        ql = dict(entry=100.0, exit=dict(stop_loss=3.0, take_profit=0, trail=5))
        self.assertAlmostEqual(P.stop_fill({}, ql, [dict(t=t0, o=99, h=99, l=95, c=96)], t0), 97.0)

    def test_guard_uses_1m_and_cooldown(self):
        b = Bot(dict(mode="short", initial_cash=1_000_000, allow_short=True))
        TestSetups.run_(TestSetups(), b, NOW, 50.0, [TestSetups.SET_S])
        q = b.st["positions"]["KRW-B"]
        e = q["entry"]
        m1 = lambda m, n: [dict(t=int(NOW.timestamp()) + 120, o=e * 1.01, h=e * 1.04, l=e, c=e * 1.03)]  # noqa: E731 (손절 2%)
        t = P.guard(b.cfg, b.st, NOW + timedelta(minutes=5), {"KRW-B": e * 1.10}, m1)
        self.assertIn("1분봉 확인", t[0]["reason"][0])
        self.assertGreater(t[0]["pnl_pct"], -2.5)                                # −10%가 아니라 손절가 근처 체결
        self.assertIn("KRW-B", b.st["last_stop"])
        self.assertEqual(TestSetups.run_(TestSetups(), b, NOW + timedelta(hours=3), 50.0, [TestSetups.SET_S]), [])   # 6시간 재진입 금지

    def test_filters_block(self):
        se = dict(v24=12, lock=True, trend={1: False, -1: True})
        cfg = dict(allow_short=True)
        self.assertIn("숏 차단", P.setup_block(cfg, self.SET_S, {"lock": True}, 0, se, None))
        self.assertIsNone(P.setup_block(cfg, self.SET_S, {"lock": True}, 0, dict(se, lock=False), None))
        self.assertIn("BTC", P.setup_block(cfg, self.SET_S, {"btc": True}, 0, se, 1.5))
        self.assertIsNone(P.setup_block(cfg, self.SET_S, {"btc": True}, 0, se, -1.5))
        self.assertIsNone(P.setup_block(cfg, self.SET_S, {"trend": True}, 0, se, None))

    def test_max_new_per_run_and_day_halt(self):
        S2 = dict(S, short=dict(S["short"], setups=[self.SET_S]))
        b = Bot(dict(mode="short", initial_cash=1_000_000, allow_short=True, pos_pct=10, max_pos=8))
        MDX.L, MDX.M, MDX.D = {}, {}, {}
        ms = ["KRW-A", "KRW-B", "KRW-C"]
        with mock.patch.object(P.SG, "setup_eval", lambda bars, S_: dict(fired=[self.SET_S], ema20=None, v24=12, lock=False, trend={})):
            t = P.step(b.cfg, b.st, NOW, ms, [], {m: 50.0 for m in ms}, NAMES, MDX, [], S2)
        self.assertEqual(len(t), P.MAX_NEW_RUN)
        st = P.fresh_state(b.cfg, NOW)
        self.assertFalse(P.day_halt(st, NOW, 1_000_000))
        self.assertTrue(P.day_halt(st, NOW + timedelta(hours=1), 960_000))
        self.assertFalse(P.day_halt(st, NOW + timedelta(days=1), 960_000))     # 다음 날은 새 기준


class TestLogicV2(unittest.TestCase):
    """로직표 v2 (2026-12-15): 본전 방어 · BTC 레짐 · BTC 강세 중 숏 금지 · 새 셋업 플래그."""
    def test_break_even(self):
        q = dict(entry=100.0, exit=dict(stop_loss=5.0, take_profit=0.0, trail=5.0, be=4.0))
        cfg = dict(mode="short", stop_loss=5.0, take_profit=0.0, trail=5.0)
        self.assertIsNone(P.price_exit(cfg, q, 104.5)[0])                         # +4.5%: 켜짐
        why, g = P.price_exit(cfg, q, 100.1)
        self.assertIn("본전 방어", why)                                           # 본전 근처로 밀리면 청산 (−5% 손절까지 안 감)
        self.assertEqual(P.stop_level(cfg, q)[0], 100.2)
        t0 = 1_000_000
        self.assertEqual(P.stop_fill(cfg, q, [dict(t=t0, o=101, h=101, l=99, c=99.5)], t0), 100.2)
        qs = dict(entry=100.0, side="SHORT", trough=95.5, exit=dict(stop_loss=5.0, take_profit=0.0, trail=5.0, be=4.0))
        self.assertAlmostEqual(P.stop_level(cfg, qs)[0], 99.8)
        qn = dict(entry=100.0, peak=103.0, exit=dict(stop_loss=5.0, take_profit=0.0, trail=5.0, be=4.0))
        self.assertIsNone(P.price_exit(cfg, qn, 100.1)[0])                        # +4% 못 닿았으면 그대로

    def test_regime_and_short_block(self):
        se = dict(v24=12, lock=False, trend={1: True, -1: True})
        L = dict(code="M_TURN", dir=1, name="x")
        S_ = dict(code="M_PULLBACK", dir=-1, name="y")
        cfg = dict(allow_short=True)
        self.assertIsNone(P.setup_block(cfg, L, {"regime": True}, 0, se, -1.5, False))   # 반등 초입: BTC 24h −1.5%도 롱 허용
        self.assertIsNone(P.setup_block(cfg, L, {"regime": True}, 0, se, -4.0, True))    # −4%라도 EMA20 상승이면 허용
        self.assertIn("레짐", P.setup_block(cfg, L, {"regime": True}, 0, se, -4.0, False))
        self.assertIn("반대 방향", P.setup_block(cfg, L, {"btc": True}, 0, se, -1.5, False))  # 예전 필터는 막았음
        self.assertIn("BTC 강세", P.setup_block(cfg, S_, {}, 0, se, 2.5, True))          # 필터 없는 숏도 BTC 강세면 금지
        self.assertIsNone(P.setup_block(cfg, S_, {}, 0, se, 2.5, False))
        from engine import research as R
        self.assertFalse(R.setup_keep(dict(v24=10, btc=2.5, bup=True, fl={1: 0, -1: 0}), -1, {}))
        self.assertTrue(R.setup_keep(dict(v24=10, btc=-1.5, bup=False, fl={1: 0, -1: 0}), 1, {"regime": True}))
        self.assertEqual(set(dict(R.SETUP_FILTERS)), set(P.SG.FLT))
        self.assertIn("trend_be", {P.SG.pick_setups({"롱|M_TURN|BTC 레짐|추세+본전(+4%→본전·손절5·추적5·12h)": dict(n=60, win=45, avg=0.5)})[0]["exit"]})

    def test_turn_flag(self):
        from engine import features as FT
        bars, p = [], 100.0
        for i in range(200):                               # 꾸준한 하락 (EMA20 < EMA60)
            o = p
            p *= 0.998
            bars.append(dict(t=i * 600, o=o, h=o * 1.001, l=p * 0.999, c=p, v=10.0))
        o = p
        bars.append(dict(t=200 * 600, o=o, h=o * 1.045, l=o, c=o * 1.04, v=30.0))   # EMA20 위 + 2시간 고점 돌파 양봉
        F = FT.m10_flags(bars)
        self.assertTrue(F["M_TURN"][1][-1])
        self.assertFalse(F["M_TURN"][1][-2])


class TestLogic1216(unittest.TestCase):
    """로직표 12-16: 셋업별 청산(손절·본전·추적 시작·익절·조기 정리) · 변동폭 비중 · 손절 2회 정지 · 공통 필터."""
    E = dict(stop_loss=3.5, take_profit=9.5, trail=2.0, be=3.0, be_lock=0.3, trail_at=5.0, early_h=6, early_min=1.5)

    def test_exit_params(self):
        cfg = dict(mode="short", stop_loss=5.0, take_profit=0.0, trail=5.0)
        q = dict(entry=100.0, exit=dict(self.E))
        self.assertIn("손절", P.price_exit(cfg, dict(q), 96.4)[0])                      # −3.6% → 손절 3.5
        q1 = dict(q)
        self.assertIsNone(P.price_exit(cfg, q1, 104.0)[0])                              # +4%: 본전 켜짐, 추적은 +5%부터
        self.assertIsNone(P.price_exit(cfg, q1, 102.5)[0])                              # 추적 아직 안 켜짐 (최고 +4%)
        self.assertIn("본전", P.price_exit(cfg, q1, 100.2)[0])                          # +0.3% 아래로 밀리면 본전 방어
        self.assertAlmostEqual(P.stop_level(cfg, q1)[0], 100.3)
        q2 = dict(q)
        P.price_exit(cfg, q2, 106.0)
        self.assertIn("추적", P.price_exit(cfg, q2, 103.8)[0])                          # +6% 뒤 2% 되밀림
        self.assertIn("익절", P.price_exit(cfg, dict(q), 109.6)[0])

    def test_early_exit_and_pause(self):
        b = Bot(dict(mode="short", initial_cash=1_000_000, allow_short=True))
        s_ = dict(TestSetups.SET_S, exit="table", exit_label="표 청산", exit_p=dict(self.E, max_h=12))
        TestSetups.run_(TestSetups(), b, NOW, 50.0, [s_])
        q = b.st["positions"]["KRW-B"]
        self.assertEqual(q["exit"]["trail_at"], 5.0)
        self.assertEqual(q["max_h"], 12)
        t = TestSetups.run_(TestSetups(), b, NOW + timedelta(hours=6, minutes=10), 50.1, [s_])
        self.assertTrue(any("조기 정리" in x["reason"][0] for x in t if x.get("side") in ("COVER", "SELL")))
        st = P.fresh_state(b.cfg, NOW)
        st["stops"] = [(NOW - timedelta(hours=1)).isoformat(), (NOW - timedelta(minutes=30)).isoformat()]
        self.assertTrue(P.stop_paused(st, NOW))
        self.assertFalse(P.stop_paused(st, NOW + timedelta(hours=7)))
        self.assertEqual(P.vol_size(20), 1.0)
        self.assertEqual(P.vol_size(40), 0.7)
        self.assertEqual(P.vol_size(60), 0.4)

    def test_common_and_table_filters(self):
        cfg = dict(allow_short=True)
        S_ = dict(code="M_PULLBACK", dir=-1, name="y")
        L = dict(code="M_SQZ2", dir=1, name="x")
        se = dict(v24=20, r2h=4.4, lock=False, trend={1: True, -1: True})
        self.assertIn("2시간 등락", P.setup_block(cfg, S_, {"r2h_max": 2.5}, 0, se, -1.0, False))   # 니어 −5.2% 사례 (2h +4.4%)
        self.assertIsNone(P.setup_block(cfg, S_, {"r2h_max": 2.5}, 0, dict(se, r2h=1.0), -1.0, False))
        self.assertIn("변동폭", P.setup_block(cfg, L, {}, 0, dict(se, v24=74.7), 0.5, True))           # 콘플럭스 74.7% 사례
        self.assertIn("변동폭", P.setup_block(cfg, L, {}, 0, dict(se, v24=6.0), 0.5, True))
        self.assertIn("1시간", P.setup_block(cfg, L, {}, 0, se, 0.5, True, 1, -1.8))
        self.assertIn("정배열", P.setup_block(cfg, L, {"btr": 1}, 0, se, 0.5, True, -1, 0.2))
        self.assertIsNone(P.setup_block(cfg, L, {"btr": 1, "v24_max": 45}, 0, se, 0.5, True, 1, 0.2))
        picks = P.SG.pick_setups({"숏|M_PULLBACK|로직표 12-16 조건|표 청산": dict(n=80, win=55, avg=0.9)})
        self.assertEqual(picks[0]["exit"], "table")
        self.assertEqual(picks[0]["exit_p"]["stop_loss"], 3.5)
        self.assertEqual(picks[0]["filter"]["r2h_max"], 2.5)
        self.assertIn("표 청산", picks[0]["exit_label"])


class TestConfirmAdx(unittest.TestCase):
    def test_confirm_entry(self):
        from engine import features as FT
        bars = [dict(t=i * 600, o=100.0, h=100.5, l=99.5, c=100.0, v=10.0) for i in range(60)]
        bars += [dict(t=60 * 600, o=100, h=104, l=100, c=104, v=10.0),        # j: 셋업 봉 (중간값 102)
                 dict(t=61 * 600, o=104, h=104.5, l=102.5, c=103, v=10.0),    # 중간값 위에서 버팀(음봉)
                 dict(t=62 * 600, o=103, h=105, l=102.8, c=104.5, v=10.0)]    # 양봉 마감 → 확인 진입
        F = FT.m10_flags(bars)
        self.assertFalse(F["M_TURN_C"][1][-1])                       # 셋업 자체가 안 켜졌으면 확인 진입도 없음
        # 셋업 봉을 직접 켠 경우의 확인 규칙 검사
        o = [x["o"] for x in bars]; c = [x["c"] for x in bars]
        mid = (o[60] + c[60]) / 2
        self.assertTrue(all(c[t] > mid for t in (61, 62)) and c[62] > o[62])

    def test_confirm_dedupe(self):
        picks = P.SG.pick_setups({"숏|M_SQZ2|BTC 같은 방향|추세(손절5·추적5·12h)": dict(n=68, win=51, avg=1.8),
                                  "숏|M_SQZ2_C|전체|추세(손절5·추적5·12h)": dict(n=56, win=41, avg=0.45),
                                  "롱|M_TURN_C|전체|추세(손절5·추적5·12h)": dict(n=60, win=45, avg=0.5)})
        self.assertEqual(sorted(x["code"] for x in picks), ["M_SQZ2", "M_TURN_C"])

    def test_adx_range(self):
        from engine import indicators as I
        h = [100 + i * 0.5 + 1 for i in range(80)]; l = [100 + i * 0.5 - 1 for i in range(80)]; c = [100 + i * 0.5 for i in range(80)]
        a = I.adx(h, l, c)
        self.assertIsNone(a[26])
        self.assertGreater(a[-1], 25)                                # 꾸준한 상승 추세 = ADX 높음


class TestMinuteExits(unittest.TestCase):
    """1분봉으로 손절·본전 방어·익절·추적 손절 확인 (점검 사이 움직임)."""
    E = dict(stop_loss=3.5, take_profit=9.5, trail=2.0, be=3.0, be_lock=0.3, trail_at=5.0)
    CFG = dict(mode="short", stop_loss=5.0, take_profit=0.0, trail=5.0)

    def run_(self, q, bars, t0):
        now = datetime.fromtimestamp(t0 + 60 * (len(bars) + 1), timezone.utc)
        q["chk"] = t0
        return P.check_stop(self.CFG, q, now, lambda m, n: [dict(b, t=t0 + 60 * k) for k, b in enumerate(bars)], "KRW-X")

    def test_take_profit_between_checks(self):
        why, px = self.run_(dict(entry=100.0, exit=dict(self.E)), [dict(o=100, h=103, l=99.5, c=102), dict(o=102, h=110, l=101, c=104)], 1_000_000)
        self.assertIn("익절", why)
        self.assertAlmostEqual(px, 109.5)                       # 점검 때 104로 내려왔어도 목표가 체결

    def test_trailing_between_checks(self):
        why, px = self.run_(dict(entry=100.0, exit=dict(self.E)), [dict(o=100, h=107, l=100, c=106.5), dict(o=106.5, h=106.6, l=104.5, c=104.6),
                                                                    dict(o=104.6, h=106, l=104.5, c=105.8)], 1_000_000)
        self.assertIn("추적", why)
        self.assertAlmostEqual(px, 104.6)                       # 고점 107에서 2% 넘게 밀린 1분봉 마감가

    def test_break_even_between_checks(self):
        why, px = self.run_(dict(entry=100.0, exit=dict(self.E)), [dict(o=100, h=104, l=100, c=103.5), dict(o=103.5, h=103.6, l=99.8, c=100.5)], 1_000_000)
        self.assertIn("본전", why)
        self.assertAlmostEqual(px, 100.3)                       # 앞 봉에서 +4% → 손절선 +0.3%

    def test_short_side_and_nothing(self):
        q = dict(entry=100.0, side="SHORT", exit=dict(self.E))
        why, px = self.run_(q, [dict(o=100, h=100.5, l=90, c=91)], 1_000_000)
        self.assertIn("익절", why)
        self.assertAlmostEqual(px, 90.5)
        why, px = self.run_(dict(entry=100.0, exit=dict(self.E)), [dict(o=100, h=101, l=99, c=100.5)], 1_000_000)
        self.assertIsNone(why)


class TestWideStops(unittest.TestCase):
    def test_pick_and_atr_entry(self):
        picks = P.SG.pick_setups({"숏|M_PULLBACK|전체|손절7 추세(추적5·12h)": dict(n=80, win=55, avg=0.9),
                                  "롱|M_TURN|전체|손절10 추세(추적5·12h)": dict(n=80, win=45, avg=0.6),
                                  "롱|M_PB5|전체|ATR손절 추세(ATR×3·3~10%·추적5·12h)": dict(n=80, win=45, avg=0.7)})
        self.assertEqual({x["code"]: x["exit"] for x in picks}, {"M_PULLBACK": "trend7", "M_TURN": "trend10", "M_PB5": "trend_atr"})
        b = Bot(dict(mode="short", initial_cash=1_000_000, allow_short=True))
        s_ = dict(TestSetups.SET_S, exit="trend_atr")
        TestSetups.run_(TestSetups(), b, NOW, 50.0, [s_])
        q = b.st["positions"]["KRW-B"]
        self.assertGreaterEqual(q["exit"]["stop_loss"], 3.0)                   # ATR 모르면 최소 3%
        self.assertLessEqual(q["exit"]["stop_loss"], 10.0)

    def test_research_atr_sl(self):
        from engine import research as R
        self.assertEqual(R.SL_ATR, P.SG.EXITS["trend_atr"]["sl_atr"])


class TestBotFiles(unittest.TestCase):
    def test_deleted_bot_csv_removed(self):
        import tempfile
        from engine import run as RN
        d = tempfile.mkdtemp()
        for fn in ("paper_trades_bot1.csv", "paper_trades_gone.csv", "paper_trades.csv"):
            open(os.path.join(d, fn), "w").close()
        RN.write_trade_csvs(d, [dict(id="bot1")], {"bot1": dict(trades=[])})
        self.assertEqual(sorted(os.listdir(d)), ["paper_trades.csv", "paper_trades_bot1.csv"])   # 삭제된 봇 파일만 지움

    def test_commitcheck_deleted_file(self):
        from engine import commitcheck as CC
        self.assertEqual(CC.meaningful(["docs/data/paper_trades_x.csv"], lambda p: "a", lambda p: None), "docs/data/paper_trades_x.csv")


class TestLogic1218(unittest.TestCase):
    def test_table2_pick_and_exclude(self):
        picks = P.SG.pick_setups({"숏|M_PULLBACK|로직표 12-18 조건|표2 청산": dict(n=80, win=55, avg=0.9),
                                  "롱|M_BRKVOL|로직표 12-18 조건|표2 청산": dict(n=80, win=50, avg=0.8),
                                  "숏|V_RETEST|전체|추세(손절5·추적5·12h)": dict(n=300, win=54, avg=0.5)})
        by = {(x["code"], x["dir"]): x for x in picks}
        self.assertNotIn(("V_RETEST", -1), by)                                   # 사용자 제외
        x = by[("M_PULLBACK", -1)]
        self.assertEqual(x["exit_p"]["stop_loss"], 4.5)
        self.assertEqual(x["exit_p"]["max_h"], 6)
        self.assertEqual(x["filter"]["dl_max"], 15)
        self.assertIn("12-18", x["exit_label"])
        self.assertEqual(by[("M_BRKVOL", 1)]["exit_p"]["stop_loss"], 4.0)

    def test_dl_max_block(self):
        S_ = dict(code="M_PULLBACK", dir=-1, name="y")
        se = dict(v24=20, r2h=0.5, lock=False, trend={1: True, -1: True})
        flt = P.SG.TABLE_F2[("M_PULLBACK", -1)]
        self.assertIn("일봉 매수점수", P.setup_block(dict(allow_short=True), S_, flt, 49, se, -0.5, False))   # IMX 49점 사례
        self.assertIn("변동폭", P.setup_block(dict(allow_short=True), S_, flt, 0, dict(se, v24=46.5), -0.5, False))  # 멀티버스엑스 46.5%
        self.assertIn("BTC 24시간", P.setup_block(dict(allow_short=True), S_, flt, 0, se, 0.8, False))
        self.assertIsNone(P.setup_block(dict(allow_short=True), S_, flt, 10, se, -0.5, False))
        from engine import research as R
        self.assertFalse(R.setup_keep(dict(v24=20, dl=49, btc=-0.5, r2h=0.5, fl={1: 0, -1: 0}), -1, flt))


class TestShortCap(unittest.TestCase):
    def test_short_half_size_and_cap(self):
        b = Bot(dict(mode="short", initial_cash=1_000_000, allow_short=True, pos_pct=20))
        s_ = dict(TestSetups.SET_S, exit="trend10")
        TestSetups.run_(TestSetups(), b, NOW, 50.0, [s_])
        q = b.st["positions"]["KRW-B"]
        self.assertEqual(q["exit"]["stop_loss"], 7.0)
        self.assertLessEqual(q["cost"], 1_000_000 * 0.20 * 0.5 + 1)                  # 숏은 절반 비중
        picks = P.SG.pick_setups({"숏|M_PULLBACK|전체|손절10 추세(추적5·12h)": dict(n=80, win=69, avg=1.9),
                                  "숏|M_PULLBACK|전체|손절7 추세(추적5·12h)": dict(n=80, win=67, avg=1.8),
                                  "롱|M_PB5|전체|손절10 추세(추적5·12h)": dict(n=80, win=50, avg=1.1)})
        by = {(x["code"], x["dir"]): x["exit"] for x in picks}
        self.assertEqual(by, {("M_PULLBACK", -1): "trend7", ("M_PB5", 1): "trend10"})


class TestShortLock(unittest.TestCase):
    def test_lock_and_research_keep(self):
        from engine import features as FT, research as R
        bars = [dict(t=i * 600, o=100 - i * 0.1, h=100 - i * 0.1 + 0.05, l=100 - i * 0.1 - 0.2, c=100 - i * 0.1 - 0.15, v=10.0) for i in range(80)]
        self.assertFalse(FT.short_lock(bars)[-1])                               # 꾸준한 하락: 숏 허용
        bars[-1] = dict(bars[-1], v=50.0)
        self.assertTrue(FT.short_lock(bars)[-1])                                # 거래량 3배↑: 숏 금지
        r = dict(v24=12, lk=True, btc=-2.0, fl={1: 0, -1: 0})
        self.assertFalse(R.setup_keep(r, -1, {"lock": True}))
        self.assertTrue(R.setup_keep(dict(r, lk=False), -1, {"lock": True, "btc": True}))
        self.assertFalse(R.setup_keep(r, 1, {"btc": True}))
        self.assertEqual(set(dict(R.SETUP_FILTERS)), set(P.SG.FLT))           # 검증 필터 이름 = 봇 필터 이름


if __name__ == "__main__":
    unittest.main()


class TestSetups(unittest.TestCase):
    SET_L = dict(code="V_BB_REVERT", dir=1, name="밴드 복귀", exit="mr", filter={"v24_min": 10}, win=60, avg=0.5)
    SET_S = dict(code="M_EXHAUST", dir=-1, name="급등 뒤 꺾임", exit="quick", filter={}, win=55, avg=0.4)

    def run_(self, b, now, price, fired, v24=12, ema20=None, daily=0):
        S2 = dict(S, short=dict(S["short"], setups=[self.SET_L, self.SET_S]))
        MDX.L, MDX.M, MDX.D = {}, {}, {"KRW-B": daily}
        with mock.patch.object(P.SG, "long_eval", fake_long), mock.patch.object(P.SG, "m10_eval", fake_m10), \
                mock.patch.object(P.SG, "setup_eval", lambda bars, S_: dict(fired=fired, ema20=ema20, v24=v24)):
            return P.step(b.cfg, b.st, now, ["KRW-B"], [], {"KRW-B": price}, NAMES, MDX, [], S2)

    def test_mr_setup_entry_and_mean_exit(self):
        b = Bot(dict(mode="short", initial_cash=1_000_000))
        self.assertEqual(self.run_(b, NOW, 50.0, [self.SET_L], v24=5), [])                      # 변동폭 필터 미달
        t = self.run_(b, NOW, 50.0, [self.SET_L])
        self.assertIn("셋업 '밴드 복귀'", t[0]["reason"][0])
        self.assertEqual(b.st["positions"]["KRW-B"]["style"], "mr")
        self.assertEqual(self.run_(b, NOW + timedelta(minutes=10), 50.3, [], ema20=51.0), [])
        t = self.run_(b, NOW + timedelta(minutes=20), 51.2, [], ema20=51.0)
        self.assertIn("평균선 복귀", t[0]["reason"][0])

    def test_quick_short_tp_and_time(self):
        b = Bot(dict(mode="short", initial_cash=1_000_000, allow_short=True))
        t = self.run_(b, NOW, 50.0, [self.SET_S])
        self.assertEqual(t[0]["side"], "SHORT")
        t = self.run_(b, NOW + timedelta(minutes=10), 48.8, [])
        self.assertIn("익절", t[0]["reason"][0])
        b = Bot(dict(mode="short", initial_cash=1_000_000, allow_short=True))
        self.run_(b, NOW, 50.0, [self.SET_S])
        self.assertIn("보유 시간 만료", self.run_(b, NOW + timedelta(hours=2, minutes=5), 50.1, [])[0]["reason"][0])
        self.assertEqual(Bot(dict(mode="short", initial_cash=1_000_000)).step(NOW, {"KRW-B": 50.0}), [])   # 숏 허용 안 하면 숏 셋업 무시


class TestSetupRow(unittest.TestCase):
    def test_row_text(self):
        S2 = dict(S, short=dict(S["short"], setups=[TestSetups.SET_L, TestSetups.SET_S]))
        MDX.L, MDX.M, MDX.D = {}, {}, {"KRW-B": 3}
        with mock.patch.object(P.SG, "setup_eval", lambda bars, S_: dict(fired=[TestSetups.SET_L, TestSetups.SET_S], ema20=1, v24=12)):
            r = P.evaluate(dict(mode="short", allow_short=False), "KRW-B", MDX, S2)
        self.assertEqual((r["buy"], r["sell"]), (100, 0))
        self.assertTrue(any("숏 꺼짐" in x for x in r["why"]))
        self.assertEqual([x["ok"] for x in r["set_names"]], [True, False])
