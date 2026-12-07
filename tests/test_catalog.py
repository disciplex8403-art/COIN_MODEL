"""매수·매도 신호표 / 점수 테스트."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import catalog as C  # noqa: E402


class TestCatalog(unittest.TestCase):
    def test_every_source_maps_to_one_side(self):
        for k, code in C.RULE_MAP.items():
            self.assertIn(code, C.SIGNALS)
        for code, v in C.SIGNALS.items():
            self.assertIn(v[0], ("BUY", "SELL"))
            self.assertTrue(code.startswith("B_") == (v[0] == "BUY"))      # 코드 접두어로도 방향이 보임
        self.assertEqual(C.code_of_signal(3, "3|stop|2026-01-01|1"), "S_BREAKDOWN")
        self.assertEqual(C.code_of_signal(6, "6|sellpl|x"), "S_BREAKDOWN")                  # 같은 '직전 저점 이탈'은 하나로
        self.assertEqual(C.code_of_hit(dict(kind="pattern", label="PANIC_BOTTOM")), "B_CAPITULATION_10M")
        self.assertEqual(C.code_of_hit(dict(kind="score", dir=-1)), "S_PLUNGE")

    def test_base_score_formula(self):
        b, how = C.base_score("B_BREAKOUT", {"B_BREAKOUT": (C.BASE_UP + 10, 30)})
        # 근거 5등급 80점 × 50% + 실측(+10%p) 75점 × 50% + 중요도 +8
        self.assertEqual(b, round(0.5 * 80 + 0.5 * 75 + 8))
        self.assertIn("기준선 대비 +10.0%p", how)
        self.assertEqual(C.base_score("B_SQUEEZE", {})[0], 20 + 12 * 3)        # 실측 없으면 근거 점수만
        s_lo, _ = C.base_score("S_MA50_DN", {"S_MA50_DN": (100 - C.BASE_UP, 1000)})
        self.assertEqual(s_lo, round(0.2 * 68 + 0.8 * 50))                     # 매도는 '아무 날 하락 비율'이 기준선, 비중 최대 80%

    def test_group_dedup_and_or_combine(self):
        one = C.coin_score([dict(code="S_BREAKDOWN", stage="close")])["sell"]
        dup = C.coin_score([dict(code="S_BREAKDOWN", stage="close"), dict(code="S_FAILED_BREAKOUT", stage="close")])["sell"]
        other = C.coin_score([dict(code="S_BREAKDOWN", stage="close"), dict(code="S_EMA150_DN", stage="close")])["sell"]
        self.assertLess(dup - one, other - one)                                # 같은 그룹은 25%만 더해짐
        self.assertLessEqual(other, 100)

    def test_verdict_and_gap(self):
        r = C.coin_score([dict(code="B_BREAKOUT", stage="close")])
        self.assertEqual((r["verdict"], r["sell"]), ("매수 우위", 0))
        r = C.coin_score([dict(code="B_BREAKOUT", stage="close"), dict(code="S_EMA150_DN", stage="close")])
        want = "매수 우위" if r["buy"] - r["sell"] >= C.GAP else "매도 우위" if r["sell"] - r["buy"] >= C.GAP else "혼조 (관망)"
        self.assertEqual(r["verdict"], want)
        self.assertGreater(r["buy"], 0)
        self.assertGreater(r["sell"], 0)
        self.assertEqual(C.coin_score([dict(code="B_OVERSOLD", stage="close", age_days=2)])["verdict"], "신호 약함")

    def test_weights_regime_time_and_conflict(self):
        f = lambda **k: C.effective("B_SUPPORT", "close", **k)[0]  # noqa: E731
        self.assertGreater(f(reg="up"), f(reg="down"))                         # 역추세 매수는 하락장에서 감점
        self.assertGreater(f(age_days=0), f(age_days=2))
        self.assertEqual(f(age_days=3), 0)
        t = lambda m: C.effective("B_SQUEEZE", "close", age_min=m)[0]  # noqa: E731
        self.assertAlmostEqual(t(90), t(0) / 2)                                # 10분봉 신호는 90분마다 절반
        self.assertLess(C.effective("B_BREAKOUT", "live")[0], C.effective("B_BREAKOUT", "close")[0])   # 장중 < 마감 확정
        r = C.coin_score([dict(code="B_BREAKOUT", stage="close"), dict(code="S_CRASH", stage="close", age_min=0)])
        self.assertTrue(r["conflict"])                                         # 일봉 매수 vs 10분봉 매도 → 기간 충돌 표시
        self.assertEqual(r["lean"], {"일봉": "BUY", "단기(10분)": "SELL"})

    def test_position_signal_capped_and_regime_free(self):
        self.assertEqual(C.effective("P_STOP", "price", reg="down")[0], C.effective("P_STOP", "price", reg="up")[0])
        self.assertLessEqual(max(C.effective(c, "close", reg=r)[0] for c in C.SIGNALS for r in ("up", "down", "flat")), 100)

    def test_regime(self):
        self.assertEqual(C.regime(dict(vs_ema150="위", cross_20_100="20일선>100일선")), "up")
        self.assertEqual(C.regime(dict(vs_ema150="아래", cross_20_100="20일선<100일선")), "down")
        self.assertEqual(C.regime(dict(vs_ema150="위", cross_20_100="20일선<100일선")), "flat")


class TestDocSync(unittest.TestCase):
    def test_rules_html_matches_catalog(self):
        from engine import catalog_doc
        path = os.path.join(os.path.dirname(__file__), "..", "docs", "rules.html")
        s = open(path, encoding="utf-8").read()
        self.assertIn(catalog_doc.build(), s, "catalog.py 를 고쳤다면 python -m engine.catalog_doc 를 실행하세요")


if __name__ == "__main__":
    unittest.main(verbosity=2)
