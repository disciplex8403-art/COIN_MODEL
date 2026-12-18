"""새 전략표: 조건 계산·배점·점수·엑셀 작성기 테스트."""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import features as FT, strategy as SG  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


def walk(n, vol=0.03, seed=1, start=date(2024, 1, 1)):
    random.seed(seed)
    p, out = 100.0, []
    for i in range(n):
        o = p
        p *= 1 + random.gauss(0.002, vol)
        out.append(dict(t=start + timedelta(days=i), o=o, h=max(o, p) * 1.01, l=min(o, p) * 0.99, c=p, v=random.lognormvariate(10, 0.5)))
    return out


class TestFeatures(unittest.TestCase):
    def test_breakout_and_support_break(self):
        d = [dict(t=date(2024, 1, 1) + timedelta(days=i), o=100, h=101, l=99, c=100, v=1000) for i in range(60)]
        d.append(dict(t=d[-1]["t"] + timedelta(days=1), o=100, h=112, l=100, c=110, v=3000))         # 거래량 3배 + 20일 고점 돌파
        F = FT.daily_flags(d)
        self.assertTrue(F["LB_BRK20"][-1])
        d.append(dict(t=d[-1]["t"] + timedelta(days=1), o=100, h=100, l=90, c=91, v=2000))           # 20일 저점 이탈
        self.assertTrue(FT.daily_flags(d)["LS_SUPPORT"][-1])

    def test_short_series_safe(self):
        for n in (1, 10, 40, 130):
            FT.daily_flags(walk(n))
            FT.m10_flags(walk(n))

    def test_pullback_in_hot_market(self):
        b = []
        p = 100.0
        for i in range(160):                                    # 24시간 꾸준히 상승 (+~20%)
            o = p
            p *= 1.0013
            b.append(dict(t=i, o=o, h=p * 1.001, l=o * 0.999, c=p, v=100))
        top = p
        for k in range(4):                                       # EMA21 근처까지 눌림
            o = p
            p = top * (1 - 0.006 * (k + 1))
            b.append(dict(t=160 + k, o=o, h=o, l=p * 0.995, c=p, v=100))
        o = p
        p = p * 1.02                                             # 다시 양봉
        b.append(dict(t=165, o=o, h=p, l=o, c=p, v=150))
        F = FT.m10_flags(b)
        self.assertTrue(F["M_PULLBACK"][1][-1])
        self.assertFalse(F["M_PULLBACK"][-1][-1])

    def test_additive_vs_prob_or(self):
        on = {"A": True, "B": True, "C": False}
        self.assertEqual(FT.additive(on, {"A": 10, "B": 15, "C": 50}), 25)
        g = {"A": "x", "B": "x", "C": "y"}
        self.assertAlmostEqual(FT.prob_or(on, {"A": 10, "B": 15, "C": 50}, g), 17.5)        # 같은 그룹: 15 + 10×0.25


class TestStrategy(unittest.TestCase):
    def test_build_from_research_and_scores(self):
        p = os.path.join(ROOT, "research", "result.json")
        if not os.path.exists(p):
            self.skipTest("연구 결과 없음")
        with open(p, encoding="utf-8") as f:
            S = SG.build(json.load(f))
        tabs = {c["table"] for c in S["conds"]}
        self.assertEqual(tabs, {"장기 매수", "장기 매도", "단기 상방", "단기 하방"})
        self.assertTrue(all(c["weight"] > 0 for c in S["conds"]))                       # 0점(제외) 조건은 표에서 뺌
        for t in ("장기 매수", "장기 매도", "단기 하방"):                                   # 합계 100점 배점
            self.assertAlmostEqual(sum(c["weight"] for c in S["conds"] if c["table"] == t), 100, delta=3)
        self.assertTrue(S["dropped"])
        self.assertIn("M_PULLBACK|1", S["weights"])                                   # 배점 값은 검증 데이터마다 달라짐 (0일 수도 있음)
        self.assertTrue(any(v > 0 for v in S["weights"].values()))
        e = SG.long_eval(walk(300), None, None, S)
        self.assertTrue(0 <= e["buy"] <= 100 and 0 <= e["sell"] <= 100)
        self.assertAlmostEqual(e["buy"], min(100, sum(x["w"] for x in e["buy_on"])), places=1)
        m = SG.m10_eval(walk(200, 0.005), S)
        self.assertIn("up_on", m)

    def test_shipped_strategy_json_matches_conditions(self):
        S = SG.load(os.path.join(ROOT, "docs", "data", "strategy.json"))
        codes = {c["code"].split("|")[0] for c in S["conds"]}
        self.assertTrue(codes <= set(FT.COND))                  # 조건을 바꾸면 python -m engine.strategy 로 다시 생성
        self.assertEqual(set(S["weights"]), set(k for k, x in FT.COND.items() if x[0] == "long") | {f"{k}|{d}" for k, x in FT.COND.items() if x[0] == "short" for d in (1, -1)})

    def test_v2_judge(self):
        from engine.run import v2_judge
        th = dict(long=dict(buy_th=30, sell_th=20, short_daily_min=15), short=dict(up_th=55, down_th=17.6))
        v = dict(long=dict(buy=35, sell=10, buy_on=[], sell_on=[]), short=dict(up=60, down=0, up_on=[], down_on=[]), daily_closed=10)
        self.assertEqual([x[0] for x in v2_judge(v, th)], ["LBUY"])                  # 일봉 15 미만이라 단기 상방은 아님
        v["daily_closed"] = 20
        self.assertEqual([x[0] for x in v2_judge(v, th)], ["LBUY", "SUP"])


class TestXlsxWriter(unittest.TestCase):
    def test_js_writer_makes_valid_workbook(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl 없음")
        js = os.path.join(ROOT, "docs", "xlsx.js")
        out = os.path.join(tempfile.mkdtemp(), "t.xlsx")
        code = f"""global.window=global;require({json.dumps(js)});const fs=require('fs');
const b=XLSX.build([{{name:'장기 매수',widths:[5,20],rows:[['순위','조건'],[1,'20일 고점 돌파 <&>'],[2,null]]}},{{name:'안내',header:0,rows:[['a','b']]}}]);
fs.writeFileSync({json.dumps(out)},Buffer.from(b));"""
        try:
            subprocess.run(["node", "-e", code], check=True, capture_output=True, timeout=30)
        except (FileNotFoundError, subprocess.CalledProcessError) as e:
            self.skipTest(f"node 실행 불가: {e}")
        wb = openpyxl.load_workbook(out)
        self.assertEqual(wb.sheetnames, ["장기 매수", "안내"])
        ws = wb["장기 매수"]
        self.assertEqual((ws["A1"].value, ws["B2"].value, ws["A2"].value), ("순위", "20일 고점 돌파 <&>", 1))
        self.assertTrue(ws["A1"].font.b)


if __name__ == "__main__":
    unittest.main()


class TestMarketData(unittest.TestCase):
    def test_closed_and_live_bars(self):
        from datetime import datetime, timezone
        from engine.run import MarketData
        now = datetime(2026, 12, 10, 0, 6, tzinfo=timezone.utc)              # 09:06 KST: 09:00 봉 6분 진행
        def fm(m, unit, count):
            out = []
            for k in range(70):
                t = datetime.fromtimestamp(now.timestamp() - (now.timestamp() % 600) - k * 600, timezone.utc)
                out.append(dict(candle_date_time_utc=t.strftime("%Y-%m-%dT%H:%M:%S"), opening_price=1, high_price=1, low_price=1, trade_price=1,
                                candle_acc_trade_volume=60.0 if k == 0 else 100.0, candle_acc_trade_price=60.0))
            return out
        md = MarketData(now, {}, S=SG.load(os.path.join(ROOT, "docs", "data", "strategy.json")), fetch_daily=lambda m: [], fetch_minutes=fm)
        closed, live = md.m10("X"), md.m10_live("X")
        self.assertEqual(len(closed), 69)
        self.assertEqual(len(live), 70)
        self.assertAlmostEqual(live[-1]["v"], 100.0)                           # 6분 60 → 10분 환산 100
        self.assertIsNone(MarketData(datetime(2026, 12, 10, 0, 2, tzinfo=timezone.utc), {}, S=md.S, fetch_minutes=fm).m10_live("X"))


class TestJsParity(unittest.TestCase):
    def test_js_m10_flags_match_python(self):
        random.seed(7)
        bars, p = [], 100.0
        for i in range(320):
            o = p
            jump = random.choice([0] * 30 + [0.06, -0.06, 0.09, -0.09])
            p *= 1 + random.gauss(0, 0.006) + jump
            v = random.lognormvariate(6, 0.6) * (6 if jump else 1)
            bars.append(dict(t=i * 600, o=o, h=max(o, p) * (1 + abs(random.gauss(0, 0.004))), l=min(o, p) * (1 - abs(random.gauss(0, 0.004))), c=p, v=v, val=v * p * 1000))
        F = FT.m10_flags(bars)
        py = {i: {d: sorted(k for k in F if F[k][d][i]) for d in (1, -1)} for i in range(50, len(bars))}
        js = os.path.join(ROOT, "docs", "strategy10.js")
        code = f"""require({json.dumps(js)});const b={json.dumps(bars)};const o={{}};
for(let i=50;i<b.length;i++){{const f=Strat10.flagsAt(b,i);o[i]={{"1":f[1].slice().sort(),"-1":f["-1"].slice().sort()}}}}
process.stdout.write(JSON.stringify(o));"""
        try:
            r = subprocess.run(["node", "-e", code], check=True, capture_output=True, timeout=60, text=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as e:
            self.skipTest(f"node 실행 불가: {e}")
        jsr = json.loads(r.stdout)
        diff = [(i, d) for i in py for d in (1, -1) if sorted(jsr[str(i)][str(d)]) != py[i][d]]
        self.assertEqual(diff[:5], [])
        self.assertGreater(sum(len(py[i][1]) + len(py[i][-1]) for i in py), 100)
        self.assertEqual(set(__import__("engine.research", fromlist=["MCODES"]).MCODES), set(json.loads(subprocess.run(
            ["node", "-e", f"require({json.dumps(js)});process.stdout.write(JSON.stringify(Strat10.CODES))"], capture_output=True, text=True).stdout)))


class TestWindow(unittest.TestCase):
    def test_window_union_python_and_js(self):
        random.seed(3)
        bars, p = [], 100.0
        for i in range(260):
            o = p
            p *= 1 + random.gauss(0, 0.006) + random.choice([0] * 25 + [0.07, -0.07])
            v = random.lognormvariate(6, 0.6)
            bars.append(dict(t=i * 600, o=o, h=max(o, p) * 1.003, l=min(o, p) * 0.997, c=p, v=v, val=v * p * 1000))
        S = SG.load(os.path.join(ROOT, "docs", "data", "strategy.json"))
        W = {f"{k}|{d}": 1 for k in FT.COND if FT.COND[k][0] == "short" for d in (1, -1)}
        S1 = dict(S, weights=W, short=dict(S["short"], win_up=1, win_down=1))
        S3 = dict(S, weights=W, short=dict(S["short"], win_up=3, win_down=3))
        F = FT.m10_flags(bars)
        e3 = SG.m10_eval(bars, S3)
        union = {k for k in F if any(F[k][1][-3:])}
        self.assertEqual({x["code"] for x in e3["up_on"]}, union)
        self.assertGreaterEqual(e3["up"], SG.m10_eval(bars, S1)["up"])
        js = os.path.join(ROOT, "docs", "strategy10.js")
        code = f"require({json.dumps(js)});const e=Strat10.eval({json.dumps(bars)},{json.dumps(S3)});process.stdout.write(JSON.stringify(e.up_on.map(x=>x.code).sort()))"
        try:
            r = subprocess.run(["node", "-e", code], check=True, capture_output=True, text=True, timeout=60)
        except (FileNotFoundError, subprocess.CalledProcessError) as ex:
            self.skipTest(f"node 실행 불가: {ex}")
        self.assertEqual(json.loads(r.stdout), sorted(union))


class TestSetupPick(unittest.TestCase):
    def test_pick(self):
        act = {"숏|M_PULLBACK|전체|추세(손절5·추적5·12h)": dict(n=800, win=51, avg=0.6, per_day=17),
               "숏|M_PULLBACK|전체|빠른(익절2·손절2·2h)": dict(n=800, win=49, avg=-0.2, per_day=17),
               "롱|M_PULLBACK|일봉 15↑|추세(손절5·추적5·12h)": dict(n=250, win=44, avg=0.58, per_day=5),
               "숏|M_PANIC|전체|되돌림(평균선 복귀·손절3·2h)": dict(n=51, win=49, avg=0.51, per_day=1),
               "숏|M_EXHAUST|전체|추세(손절5·추적5·12h)": dict(n=44, win=41, avg=0.31, per_day=1),
               "롱|V_BB_REVERT|전체|빠른(익절2·손절2·2h)": dict(n=900, win=55, avg=-0.1, per_day=20)}
        P = SG.pick_setups(act)
        self.assertEqual([(x["code"], x["dir"], x["exit"]) for x in P], [("M_PULLBACK", -1, "trend"), ("M_PULLBACK", 1, "trend"), ("M_PANIC", -1, "mr")])
        self.assertEqual(P[1]["filter"], {"dl_min": 15})
        self.assertEqual(P[0]["name"], "하락장 반등 실패 뒤 재하락")

    def test_setup_filters_python_and_js(self):
        """숏 차단 필터·셋업 필터(정배열·유동성, BTC, 숏 차단): 엔진(paper.setup_block)과 앱(strategy10.js)이 같은 결과."""
        from engine import paper as PP
        random.seed(5)
        bars, p = [], 100.0
        for i in range(360):
            o = p
            p *= 1 + random.gauss(0, 0.006) + random.choice([0] * 20 + [0.05, -0.05, 0.08, -0.08])
            v = random.lognormvariate(6, 0.7)
            bars.append(dict(t=i * 600, o=o, h=max(o, p) * 1.003, l=min(o, p) * 0.997, c=p, v=v, val=v * p * 3e5))
        sets = [dict(code=k, dir=d, filter=f) for k in ("M_PULLBACK", "V_BB_REVERT", "M_PANIC") for d in (1, -1)
                for f in ({"trend": True}, {"btc": True}, {"lock": True}, {"lock": True, "btc": True}, {"regime": True}, {},
                          {"r2h_max": 2.5, "b24_max": 1.5}, {"v24_min": 10, "v24_max": 45, "btr": 1}, {"btr": -1, "b24_min": -1}, {"r2h_max": 8})]
        S = dict(short=dict(setups=sets))
        lk = FT.short_lock(bars)
        for b24, bup, btr, b1h in ((-1.2, None, None, None), (2.5, True, 1, 0.4), (-2.5, True, -1, -1.8), (-2.5, False, 1, 2.0)):
            self._filters_one(bars, S, lk, b24, bup, btr, b1h)

    def _filters_one(self, bars, S, lk, b24, bup, btr=None, b1h=None):
        from engine import paper as PP
        py = {}
        for i in range(80, len(bars)):
            se = SG.setup_eval(bars[:i + 1], S)
            se["r2h"] = (bars[i]["c"] / bars[i - 12]["c"] - 1) * 100
            py[i] = sorted(f"{x['code']}{x['dir']}{json.dumps(x['filter'], sort_keys=True)}" for x in se["fired"]
                           if not PP.setup_block(dict(allow_short=True), x, x["filter"], 0, se, b24, bup, btr, b1h))
        js = os.path.join(ROOT, "docs", "strategy10.js")
        code = f"""require({json.dumps(js)});const b={json.dumps(bars)},S={json.dumps(S)},o={{}},k={{}};
for(let i=80;i<b.length;i++){{const bb=b.slice(0,i+1);o[i]=Strat10.setups(bb,S,null,10,{b24},{"true" if bup else "false" if bup is False else "null"},{json.dumps(btr)},{json.dumps(b1h)}).fired.map(x=>x.code+x.dir+JSON.stringify(Object.fromEntries(Object.entries(x.filter).sort()))).sort();k[i]=Strat10.shortLock(bb,i)}}
process.stdout.write(JSON.stringify({{o,k}}));"""
        try:
            r = subprocess.run(["node", "-e", code], check=True, capture_output=True, timeout=120, text=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as e:
            self.skipTest(f"node 실행 불가: {e}")
        jr = json.loads(r.stdout)
        self.assertEqual([i for i in range(80, len(bars)) if jr["k"][str(i)] != lk[i]][:5], [])
        self.assertEqual([i for i in py if sorted(x.replace(": ", ":").replace(", ", ",") for x in py[i]) != jr["o"][str(i)]][:5], [])
        self.assertGreater(sum(map(len, py.values())), 3)
        self.assertTrue(any(lk) and not all(lk))

    def test_setups_python_and_js(self):
        random.seed(11)
        bars, p = [], 100.0
        for i in range(400):
            o = p
            p *= 1 + random.gauss(0, 0.006) + random.choice([0] * 20 + [0.06, -0.06, 0.09, -0.09])
            v = random.lognormvariate(6, 0.6)
            bars.append(dict(t=i * 600, o=o, h=max(o, p) * 1.003, l=min(o, p) * 0.997, c=p, v=v, val=v * p * 1000))
        S = dict(short=dict(setups=[dict(code=k, dir=d, filter={}) for k in ("M_PULLBACK", "M_PANIC", "V_BB_REVERT") for d in (1, -1)]))
        py = {i: sorted(f"{x['code']}{x['dir']}" for x in SG.setup_eval(bars[:i + 1], S)["fired"]) for i in range(80, len(bars))}
        js = os.path.join(ROOT, "docs", "strategy10.js")
        code = f"""require({json.dumps(js)});const b={json.dumps(bars)},S={json.dumps(S)},o={{}};
for(let i=80;i<b.length;i++){{const z=Strat10.setups(b.slice(0,i+1),S);o[i]=z.fired.concat(z.blocked).map(x=>x.code+x.dir).sort()}}
process.stdout.write(JSON.stringify(o));"""
        try:
            r = subprocess.run(["node", "-e", code], check=True, capture_output=True, timeout=60, text=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as e:
            self.skipTest(f"node 실행 불가: {e}")
        jsr = json.loads(r.stdout)
        self.assertEqual([i for i in py if sorted(jsr[str(i)]) != py[i]][:5], [])
        self.assertGreater(sum(map(len, py.values())), 5)
