import json
import math
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta, datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import indicators as ind, rules, upbit, derivs, net, targets, run, notify, movers  # noqa: E402
from engine.rules import Ctx  # noqa: E402

START = date(2025, 1, 1)


def mk(closes, vols=None, start=START, spread=0.005):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append(dict(t=start + timedelta(days=i), o=o, h=max(o, c) * (1 + spread), l=min(o, c) * (1 - spread),
                        c=c, v=(vols[i] if vols else 100.0)))
        prev = c
    return out


def crash_minutes(unit, now):
    """업비트 분봉 원본 형식(최신 먼저). 기준 봉(10분봉)의 마지막 완성봉이 48봉 최저가를 장대음봉으로 이탈."""
    step = unit * 60
    end = int(now // step) * step
    rows, p = [], 1000.0
    n = 200
    for k in range(n):
        t = end - (n - 1 - k) * step
        o = p
        c = o * (1 + (0.001 if k % 2 else -0.001))
        h, l, v = max(o, c) * 1.001, min(o, c) * 0.999, 1000.0
        if unit != 1 and k == n - 2:           # 마지막 완성봉
            c, h, l, v = o * 0.95, o * 1.001, o * 0.95 * 0.999, 4500.0
        rows.append(dict(candle_date_time_utc=datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                         opening_price=o, high_price=h, low_price=l, trade_price=c,
                         candle_acc_trade_volume=v, candle_acc_trade_price=v * c * 1000))
        p = c
    return rows[::-1]


def candle(i, o, h, l, c, v=100.0, start=START):
    return dict(t=start + timedelta(days=i), o=o, h=h, l=l, c=c, v=v)


def ctx(candles):
    today = candles[-1]["t"] + timedelta(days=1)
    return Ctx(candles, ind.to_weekly(candles, today), ind.to_monthly(candles, today))


def scan(fn, candles, first=110):
    """모든 접두 구간에서 규칙을 돌려 (인덱스, side) 를 모은다."""
    hits = []
    for n in range(first, len(candles) + 1):
        for s in fn(ctx(candles[:n])):
            hits.append((n - 1, s.side))
    return hits


def wave(*legs):
    """(목표가, 일수) 구간들을 이어 붙인 종가 배열."""
    out = [legs[0][0]]
    for target, days in legs[1:]:
        a = out[-1]
        out += [a + (target - a) * (i + 1) / days for i in range(days)]
    return out


class TestIndicators(unittest.TestCase):
    def test_sma_ema(self):
        self.assertEqual(ind.sma([1, 2, 3, 4], 2), [None, 1.5, 2.5, 3.5])
        e = ind.ema([1, 2, 3, 4, 5], 3)
        self.assertAlmostEqual(e[2], 2.0)
        self.assertAlmostEqual(e[3], 3.0)

    def test_rsi_bounds(self):
        up = ind.rsi([float(i) for i in range(1, 40)])
        self.assertEqual(up[-1], 100.0)
        down = ind.rsi([float(i) for i in range(40, 1, -1)])
        self.assertAlmostEqual(down[-1], 0.0, places=6)
        flat_osc = ind.rsi([100 + (i % 2) for i in range(60)])
        self.assertTrue(40 < flat_osc[-1] < 60)

    def test_atr_constant_range(self):
        h = [11.0] * 30
        l = [9.0] * 30
        c = [10.0] * 30
        self.assertAlmostEqual(ind.atr(h, l, c)[-1], 2.0)

    def test_cross(self):
        self.assertTrue(ind.crossed_up([1, 3], [2, 2]))
        self.assertFalse(ind.crossed_up([3, 4], [2, 2]))
        self.assertTrue(ind.crossed_down([3, 1], [2, 2]))

    def test_pivots(self):
        c = mk([5, 4, 3, 2, 3, 4, 5, 6, 5, 4])
        lows, highs = ind.pivots(c, 2)
        self.assertEqual([i for i, _ in lows], [3])
        self.assertEqual([i for i, _ in highs], [7])

    def test_weekly_monthly_boundaries(self):
        days = mk([100 + i for i in range(60)], start=date(2025, 1, 6))  # 월요일 시작
        today = date(2025, 3, 6)
        w = ind.to_weekly(days, today)
        self.assertEqual(w[0]["t"], date(2025, 1, 6))
        self.assertEqual(w[0]["c"], 106)                  # 일주일 마지막 날 종가
        self.assertTrue(all(x["t"] + timedelta(days=7) <= today for x in w))
        m = ind.to_monthly(days, today)
        self.assertEqual([x["t"] for x in m], [date(2025, 2, 1)])   # 1월은 불완전(6일 시작), 3월은 진행 중

    def test_atr_trailing_flips(self):
        closes = wave((100, 1), (200, 60), (140, 20), (210, 40))
        h = [c * 1.005 for c in closes]
        l = [c * 0.995 for c in closes]
        flips, _, _ = ind.atr_trailing_flips(closes, ind.atr(h, l, closes))
        sides = [s for _, s in flips]
        self.assertIn("SELL", sides)
        self.assertEqual(sides[-1], "BUY")


class TestRules(unittest.TestCase):
    def test_rule1_stop_and_tp(self):
        s = rules.rule1("테스트", 94.9, 100, True, 5, 10)
        self.assertEqual([x.side for x in s], ["SELL"])
        self.assertIn("손절", s[0].text)
        s = rules.rule1("테스트", 110, 100, True, 5, 10)
        self.assertIn("익절", s[0].text)
        self.assertEqual(rules.rule1("테스트", 94, 100, False, 5, 10), [])   # 손절 비활성(비트코인 모으기)
        self.assertEqual(rules.rule1("테스트", 94, None, True, 5, 10), [])     # 매수가 없으면 없음

    def test_rule8_50ma_up_down(self):
        up = mk([100] * 55 + [98, 98, 98, 98, 103])
        s = rules.rule8("코인", ctx(up))
        self.assertEqual([x.side for x in s], ["BUY"])
        self.assertIn("50일선", s[0].text)
        self.assertIn("위로 올라갔습니다", s[0].text)
        dn = mk([100] * 55 + [102, 102, 102, 102, 97])
        s = rules.rule8("코인", ctx(dn))
        self.assertEqual([x.side for x in s], ["SELL"])
        self.assertIn("아래로 내려갔습니다", s[0].text)

    def test_rule8_no_signal_when_already_above(self):
        self.assertEqual(rules.rule8("코인", ctx(mk([100] * 55 + [105] * 5))), [])

    def test_rule9_ema150(self):
        closes = wave((100, 1), (60, 160), (130, 40))
        hits = scan(lambda x: rules.rule9("코인", x), mk(closes), first=151)
        self.assertIn("BUY", [s for _, s in hits])

    def test_rule10_golden_dead_cross(self):
        closes = wave((200, 1), (100, 120), (220, 120), (90, 120))
        hits = scan(lambda x: rules.rule10("코인", x), mk(closes), first=110)
        sides = [s for _, s in hits]
        self.assertEqual(sides.count("BUY"), 1)
        self.assertIn("SELL", sides)
        self.assertLess([i for i, s in hits if s == "BUY"][0], [i for i, s in hits if s == "SELL"][-1])

    def test_rule2_and_11_rsi(self):
        closes = wave((200, 1), (100, 80), (125, 12), (90, 25), (105, 15))
        c = mk(closes)
        buy2 = [i for i, s in scan(lambda x: rules.rule2("코인", x, False), c, 60) if s == "BUY"]
        self.assertTrue(buy2, "RSI 30 복귀 매수 신호 없음")
        enter11 = [i for i, s in scan(lambda x: rules.rule11("코인", x, False), c, 60) if s == "BUY"]
        self.assertTrue(enter11, "RSI 30 이하 매수 신호 없음")
        self.assertEqual(scan(lambda x: rules.rule11("코인", x, True), c, 60), [])   # 보유 중이면 규칙 11 없음
        # 규칙 11 진입일이 규칙 2 복귀일보다 앞서야 함
        self.assertLess(enter11[0], buy2[-1])

    def test_rule2_sell_only_when_holding(self):
        closes = wave((100, 1), (60, 40), (110, 40))
        c = mk(closes)
        hold = [s for _, s in scan(lambda x: rules.rule2("코인", x, True), c, 20) if s == "SELL"]
        none = [s for _, s in scan(lambda x: rules.rule2("코인", x, False), c, 20) if s == "SELL"]
        self.assertTrue(hold)
        self.assertEqual(none, [])

    def test_rule4_volume_breakout_and_fail(self):
        base = [100.0] * 25
        vols = [100.0] * 25
        c = mk(base, vols)
        c.append(candle(25, 100, 111, 99.5, 110, v=160))        # 1.6배 -> 돌파
        s = rules.rule4("코인", ctx(c))
        self.assertEqual([x.side for x in s], ["BUY"])
        c2 = mk(base, vols)
        c2.append(candle(25, 100, 111, 99.5, 110, v=120))       # 1.2배 -> 거래량 부족
        self.assertEqual(rules.rule4("코인", ctx(c2)), [])
        c.append(candle(26, 110, 110.5, 98, 99, v=100))          # 돌파선(100.5 부근) 아래로 이탈 마감
        s = rules.rule4("코인", ctx(c))
        self.assertEqual([x.side for x in s], ["SELL"])

    def test_rule5_capitulation_and_blowoff(self):
        closes = wave((100, 1), (90, 30))
        c = mk(closes)
        c.append(candle(30, 90, 90.2, 84, 85, v=300))             # 하락 중 거래량 3배
        c.append(candle(31, 85, 86, 84.5, 85.5, v=110))
        c.append(candle(32, 85.5, 86, 81, 85.8, v=100))           # 거래량 감소 + 긴 아랫꼬리
        s = rules.rule5("코인", ctx(c))
        self.assertEqual([x.side for x in s], ["BUY"])
        up = mk(wave((100, 1), (110, 30)))
        up.append(candle(30, 110, 118, 109.8, 117, v=300))
        up.append(candle(31, 117, 118, 116, 117.5, v=110))
        up.append(candle(32, 117.5, 124, 117, 118, v=100))        # 긴 윗꼬리
        s = rules.rule5("코인", ctx(up))
        self.assertEqual([x.side for x in s], ["SELL"])

    def test_rule3_support_wick_buy_and_break_sell(self):
        closes = wave((130, 1), (100, 40), (130, 40), (106, 30))
        c = mk(closes)
        x = ctx(c)
        support = min(l for l in x.l)
        last = c[-1]
        c_buy = c + [candle(len(c), last["c"], last["c"] + 0.3, support + 0.05, last["c"] + 1.5, v=100)]
        s = rules.rule3("코인", ctx(c_buy), False, None)
        self.assertIn("BUY", [y.side for y in s], [y.text for y in s])
        self.assertIn("아랫꼬리", " ".join(y.text for y in s))
        c_sell = c + [candle(len(c), last["c"], last["c"] + 0.2, support - 8, support - 6)]
        s = rules.rule3("코인", ctx(c_sell), True, 110)
        self.assertIn("SELL", [y.side for y in s])
        self.assertIn("이탈", " ".join(y.text for y in s))

    def test_rule7_atr_trailing(self):
        closes = wave((100, 1), (200, 60), (140, 20), (210, 40))
        hits = scan(lambda x: rules.rule7("코인", x), mk(closes), first=30)
        sides = [s for _, s in hits]
        self.assertIn("SELL", sides)
        self.assertEqual(sides[-1], "BUY")

    def test_rule6_and_12_derivs(self):
        closes = wave((100, 1), (80, 60))
        c = mk(closes)
        c.append(candle(60, 80, 80.5, 74, 79.5))      # 긴 아랫꼬리
        x = ctx(c)
        days = [str(START + timedelta(days=i)) for i in range(61)]
        dv = dict(source="TEST", funding_daily=[(d, -0.0002) for d in days], oi_daily=[(d, 100 + i * 1.0) for i, d in enumerate(days)])
        s6 = rules.rule6("코인", x, dv)
        self.assertTrue(any(y.side == "BUY" and "숏 과밀" in y.text for y in s6))
        s12 = rules.rule12("코인", x, dv)
        self.assertEqual([y.side for y in s12], ["BUY"])
        dv_hot = dict(source="TEST", funding_daily=[(d, 0.0004) for d in days], oi_daily=dv["oi_daily"])
        self.assertTrue(any(y.side == "SELL" and "롱 과열" in y.text for y in rules.rule6("코인", x, dv_hot)))
        self.assertEqual([y.side for y in rules.rule12("코인", x, dv_hot)], ["SELL"])
        self.assertEqual(rules.rule6("코인", x, None), [])
        short = dict(dv, funding_daily=dv["funding_daily"][-10:])
        self.assertEqual(rules.rule12("코인", x, short), [])      # 45일 미만이면 신호 없음

    def test_rule6_liquidation_then_volume_fade(self):
        c = mk([100.0] * 30)
        c.append(candle(30, 100, 100.5, 88, 90, v=300))   # 청산성 급락
        c.append(candle(31, 90, 91, 89, 90.5, v=110))
        c.append(candle(32, 90.5, 91, 89.5, 90.8, v=100))
        days = [str(START + timedelta(days=i)) for i in range(33)]
        oi = [(d, 100.0) for d in days]
        oi[30] = (days[30], 90.0)                          # OI -10%
        dv = dict(source="TEST", funding_daily=[(d, 0.0001) for d in days], oi_daily=oi)
        s = rules.rule6("코인", ctx(c), dv)
        self.assertTrue(any("대량 청산" in y.text for y in s), [y.text for y in s])

    def test_evaluate_priority_order_and_text(self):
        closes = wave((100, 1), (100, 55), (97, 4), (104, 1))
        sigs = rules.evaluate("비트코인", ctx(mk(closes)), 104, None, None)
        ids = [s.rule_id for s in sigs]
        self.assertEqual(ids, sorted(ids))
        self.assertTrue(all(s.text and s.rule for s in sigs))


class TestData(unittest.TestCase):
    def setUp(self):
        net.LOG.clear()

    def test_closed_only_drops_forming_candle(self):
        c = mk([1, 2, 3])
        today = c[-1]["t"]       # 마지막 봉 날짜 == 오늘(UTC) -> 진행 중
        self.assertEqual(len(upbit.closed_only(c, today)), 2)

    def test_fetch_daily_paging_and_parse(self):
        calls = []

        def fake(url, params=None, **kw):
            calls.append(params)
            n = params["count"]
            end = datetime(2025, 6, 1) if "to" not in params else datetime.fromisoformat(params["to"]) - timedelta(days=1)
            return [dict(candle_date_time_utc=(end - timedelta(days=i)).strftime("%Y-%m-%dT00:00:00"), opening_price=1, high_price=2,
                         low_price=0.5, trade_price=1.5, candle_acc_trade_volume=10) for i in range(n)]
        orig, upbit.net.get_json = upbit.net.get_json, fake
        try:
            out = upbit.fetch_daily("KRW-BTC", 400)
        finally:
            upbit.net.get_json = orig
        self.assertEqual(len(out), 400)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(out[i]["t"] < out[i + 1]["t"] for i in range(399)))

    def test_derivs_buckets_use_0900_kst_boundary(self):
        ts = lambda y, m, d, h: int(datetime(y, m, d, h, tzinfo=timezone.utc).timestamp() * 1000)
        rows = [(ts(2026, 1, 1, 16), 0.0001), (ts(2026, 1, 2, 0), 0.0003), (ts(2026, 1, 2, 8), 0.0005)]
        got = derivs.daily_buckets(rows)
        self.assertEqual([d for d, _ in got], ["2026-01-01", "2026-01-02"])
        self.assertAlmostEqual(got[1][1], 0.0004)

    def test_derivs_provider_fallback(self):
        def bad(sym):
            raise RuntimeError("blocked")
        good = lambda sym: ([(1_700_000_000_000, 0.0001)], [(1_700_000_000_000, 5.0)])
        r = derivs.fetch("XRP", [("OKX", bad), ("Bybit", good)])
        self.assertEqual(r["source"], "Bybit")
        self.assertIsNone(derivs.fetch("XRP", [("OKX", bad)]))

    def test_get_json_gives_up_after_3(self):
        n = {"c": 0}
        import urllib.request
        orig = urllib.request.urlopen

        def boom(*a, **k):
            n["c"] += 1
            raise OSError("down")
        urllib.request.urlopen = boom
        try:
            self.assertIsNone(net.get_json("https://example.invalid/x", retries=3))
        finally:
            urllib.request.urlopen = orig
        self.assertEqual(n["c"], 3)
        self.assertTrue(net.LOG)


class TestTargets(unittest.TestCase):
    def test_target_structure_and_bias(self):
        up = ctx(mk(wave((50, 1), (150, 200))))
        down = ctx(mk(wave((150, 1), (50, 200))))
        mac = dict(macro={"달러지수(5일)": (0.0, "+0%")}, sentiment={})
        tu = targets.compute(up, up.close, None, mac)
        td = targets.compute(down, down.close, None, mac)
        self.assertGreater(tu["score"], td["score"])
        self.assertLess(tu["target_low"], tu["target_mid"])
        self.assertLess(tu["target_mid"], tu["target_high"])
        self.assertIn(tu["stance"], ("상승 우위", "중립", "하락 우위"))
        self.assertTrue(-1 <= tu["score"] <= 1)


class TestEndToEnd(unittest.TestCase):
    def test_run_main_dedup_and_files(self):
        closes = wave((100, 1), (100, 120), (101, 80), (96, 5), (104, 1))
        base = mk(closes, start=date(2026, 1, 1))
        today = base[-1]["t"] + timedelta(days=1)
        forming = candle(len(base), 104, 105, 103, 104, start=date(2026, 1, 1))
        forming["t"] = today                                    # 진행 중 봉은 무시되어야 함
        candles = base + [forming]

        sent = []

        class FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(today.year, today.month, today.day, 1, 0, tzinfo=timezone.utc)
        fakes = dict(
            fetch_markets=lambda: [dict(market="KRW-XRP", ticker="XRP", korean="리플", english="Ripple")],
            fetch_daily=lambda m, total=400: candles,
            fetch_tickers=lambda ms: {"KRW-XRP": 104.0, "KRW-BTC": 1.3e8, "USDT-BTC": 90000.0, "KRW-USDT": 1400.0},
            fetch_all_tickers=lambda ms=None: [dict(market="KRW-XRP", trade_price=104.0, signed_change_rate=0.123, acc_trade_price_24h=9e11)],
            fetch_minutes=lambda m, unit, count=200: crash_minutes(unit, FakeDT.now().timestamp()),
        )
        saved = {k: getattr(upbit, k) for k in fakes}
        for k, v in fakes.items():
            setattr(upbit, k, v)
        orig_d, orig_m, orig_s, orig_l = derivs.fetch, run.macro.collect, notify.send, run.movers.fetch_listings
        run.movers.LISTINGS_ON_SERVER = True
        run.movers.fetch_listings = lambda gj, now: [dict(id=1, title="[거래] 테스트(TST) 디지털 자산 추가", posted=None, tickers=["TST"],
                                                         start=dict(t=(now + 86400) * 1000, timeKnown=True))]
        derivs.fetch = lambda t: None
        run.macro.collect = lambda prices, path=None: dict(macro={}, sentiment={})
        notify.send = lambda title, msg, priority=3: sent.append((title, msg)) or ["ntfy"]
        orig_dt = run.datetime
        run.datetime = FakeDT
        try:
            with tempfile.TemporaryDirectory() as d:
                json.dump({"coins": [{"market": "KRW-XRP", "buy_price": 100}]}, open(os.path.join(d, "watchlist.json"), "w"))
                out1 = run.main(["--data", d])
                n1 = len(out1["coins"][0]["new_signals"])
                out2 = run.main(["--data", d])
                n2 = len(out2["coins"][0]["new_signals"])
                mvj = json.load(open(os.path.join(d, "movers.json")))
                self.assertEqual((mvj["kind"], mvj["bar_min"]), ("strat", 10))
                self.assertTrue(all(h["kind"] == "strat" and h["label"] in ("상방", "하방") for h in mvj["hits"]))
                self.assertEqual(mvj["new"], [])          # 두 번째 실행에서는 이미 알린 봉이라 신규 없음
                self.assertEqual(mvj["listings"][0]["tickers"], ["TST"])
                sj = json.load(open(os.path.join(d, "signals.json")))         # 코인별 매수·매도 점수
                self.assertTrue(all("score" in c and "buy" in c["score"] for c in sj["coins"] if not c.get("error")))
                pj = json.load(open(os.path.join(d, "paper.json")))           # 모의투자 봇도 실행·저장됨 (봇 여러 개 형식)
                b1 = pj["bots"]["bot1"]
                self.assertEqual((pj["order"], b1["initial_cash"]), (["bot1"], 10_000_000))
                self.assertEqual(len(b1["equity"]), 1)                       # 같은 시각 두 번 실행 -> 30분 간격이라 1개
                self.assertIn("KRW-XRP", [c["market"] for c in b1["candidates"]])
                self.assertTrue(open(os.path.join(d, "paper_trades_bot1.csv"), encoding="utf-8").read().startswith("\ufeff시각,봇"))
                for f in ("signals.json", "state.json", "markets.json", "target_history.json", "movers.json"):
                    self.assertTrue(os.path.exists(os.path.join(d, f)), f)
                coin = out1["coins"][0]
                self.assertEqual(coin["name"], "리플")
                self.assertIsNotNone(coin["target"])
                self.assertEqual(coin["status"]["date"], str(base[-1]["t"]))
        finally:
            for k, v in saved.items():
                setattr(upbit, k, v)
            derivs.fetch, run.macro.collect, notify.send, run.datetime = orig_d, orig_m, orig_s, orig_dt
            run.movers.fetch_listings = orig_l
            run.movers.LISTINGS_ON_SERVER = False
        self.assertGreater(n1, 0)
        self.assertEqual(n2, 0)          # 같은 신호는 다시 보내지 않음
        self.assertLessEqual(len([x for x in sent if "특이 코인" in x[0]]), 1)   # 같은 봉의 특이 코인은 한 번만 알림
        self.assertEqual(len([x for x in sent if "상장 예정" in x[0]]), 1)
        sig = [x for x in sent if "특이 코인" not in x[0] and "상장 예정" not in x[0] and "전략 신호" not in x[0] and "모의투자" not in x[0]]
        self.assertEqual(len(sig), 1)
        self.assertIn("점", sig[0][1])                                  # 알림: 신호 이름 · 기본 점수


class TestIntraday(unittest.TestCase):
    def _run(self, forming_close):
        base = mk([100] * 70 + [98, 98, 98, 98], start=date(2026, 1, 1))
        today = base[-1]["t"] + timedelta(days=1)
        f = candle(0, 98, max(98, forming_close) + 0.2, min(98, forming_close) - 0.2, forming_close)
        f["t"] = today
        info = {"KRW-XRP": dict(market="KRW-XRP", ticker="XRP", korean="리플")}
        return run.analyze_coin({"market": "KRW-XRP"}, info, base + [f], forming_close, None, dict(macro={}, sentiment={}), today)

    def test_live_signal_before_close_and_labels(self):
        r = self._run(103)                       # 장중 현재가가 50일선(약 99.7) 위
        live = [s for s in r["_sigs"] if s.stage == "live" and s.rule_id == 8]
        self.assertEqual([s.side for s in live], ["BUY"])
        self.assertTrue(live[0].key.startswith("i|"))
        self.assertIn("장중", live[0].text)
        self.assertEqual([s for s in r["_sigs"] if s.stage == "close" and s.rule_id == 8], [])  # 마감 확정은 아직 없음
        self.assertIn("장중·미확정", notify.build_message("리플", live))
        self.assertIn("매수 신호", notify.build_message("리플", live))

    def test_no_live_signal_when_below(self):
        r = self._run(97)
        self.assertEqual([s for s in r["_sigs"] if s.rule_id == 8], [])

    def test_target_is_fixed_by_cache(self):
        r1 = self._run(103)
        cached = dict(r1["target"], target_mid=12345.0)
        base = mk([100] * 70 + [98, 98, 98, 98], start=date(2026, 1, 1))
        today = base[-1]["t"] + timedelta(days=1)
        f = candle(0, 98, 105, 97, 103); f["t"] = today
        r2 = run.analyze_coin({"market": "KRW-XRP"}, {}, base + [f], 103, None, dict(macro={}, sentiment={}), today, cached)
        self.assertEqual(r2["target"]["target_mid"], 12345.0)


class TestRecentEvents(unittest.TestCase):
    def _events(self, tail_days):
        closes = [100] * 70 + [98, 98, 98, 98, 103] + [104] * tail_days
        closed = mk(closes, start=date(2026, 1, 1))
        today = closed[-1]["t"] + timedelta(days=1)
        recent = run.recent_events("리플", closed, [], [], {}, None, True, today)
        return {e["code"]: e for e in recent}, closed

    def test_event_within_3_days_is_listed(self):
        ev, closed = self._events(2)             # 50일선 돌파가 2일 전 (최근 3개 마감봉 안)
        e = ev["B_MA50_UP"]
        self.assertEqual((e["side"], e["date"], e["stage"], e["name"], e["age_days"]), ("BUY", str(closed[-3]["t"]), "close", "50일선 회복", 2))
        self.assertGreater(e["base"], 0)

    def test_older_event_is_not_listed(self):
        ev, _ = self._events(3)                  # 3일 전 돌파 -> 최근 3개 마감봉 밖
        self.assertNotIn("B_MA50_UP", ev)

    def test_analyze_coin_recent_and_score(self):
        closes = [100] * 70 + [98, 98, 98, 98, 103]
        base = mk(closes, start=date(2026, 1, 1))
        today = base[-1]["t"] + timedelta(days=1)
        f = candle(0, 103, 104, 102, 103); f["t"] = today
        r = run.analyze_coin({"market": "KRW-XRP", "buy_price": 100}, {}, base + [f], 103, None, dict(macro={}, sentiment={}), today)
        self.assertIn("B_MA50_UP", [x["code"] for x in r["recent"]])
        json.dumps(r["recent"], default=str)
        sc = run.catalog.coin_score(run.score_items(r["recent"], [], "KRW-XRP", 0), run.catalog.regime(r["status"]))
        self.assertGreater(sc["buy"], sc["sell"])
        self.assertIn(sc["verdict"], ("매수 우위", "혼조 (관망)", "신호 약함", "매도 우위"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
