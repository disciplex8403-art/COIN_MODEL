"""docs/rules.html 의 '매수·매도 신호표' 부분을 catalog.py 에서 다시 만든다.
사용: python -m engine.catalog_doc   (catalog 를 고치면 실행 → 설명 페이지와 항상 일치)"""
from __future__ import annotations
import html
import os
import re

from . import catalog as C

BEGIN, END = "<!-- SIGNALS:BEGIN (python -m engine.catalog_doc 로 생성) -->", "<!-- SIGNALS:END -->"
TF = {"1d": "일봉", "10m": "10분봉", "pos": "내 매수가"}
SOURCES = [
    ("Gerritsen 외 (2020), Finance Research Letters", "비트코인 2010~2019: 고점 돌파(trading range breakout) 규칙이 가장 유효, 추세가 강한 장에서 특히"),
    ("Corbet 외 (2019), Finance Research Letters", "이동평균·돌파 규칙 유효, 매수 신호가 매도 신호보다 수익이 큼"),
    ("Hudson & Urquhart (2021), Annals of Operations Research", "약 1만 5천 개 기술적 규칙: 암호화폐에서 유의한 예측력, 하락 구간 방어"),
    ("Liu & Tsyvinski (2021), Review of Financial Studies", "암호화폐에는 강한 시계열 모멘텀(추세 지속)이 있음"),
    ("Han·Kang·Ryu (2024), 시계열·횡단면 모멘텀 연구", "현실적 비용을 넣어도 시계열 모멘텀 근거는 강하고 횡단면은 약함"),
    ("EdgeTools (2025), RSI 대규모 검증", "RSI 과매수·과매도 규칙은 다중검정 보정 후 통계적 우위 없음"),
    ("Jamaloodeen 외 (2018), 캔들 패턴 연구", "망치형·유성형은 종가 기준으로는 예측력이 낮음"),
    ("Garfinkel 외, 암호화폐 비정상 거래량 연구", "비정상적으로 거래량이 큰 코인은 이후 수익률이 낮은 경향"),
    ("CoinPaprika (2026), 비트코인 200일선 검증", "200일선 상향 돌파 36번 중 25번은 30일 안에 다시 아래로"),
    ("Kraken·CryptoQuant 자료", "극단적 펀딩비(롱·숏 쏠림)는 되돌림에 앞선 경우가 많지만 시점은 불확실"),
]


def _row(r):
    emp = f"{r['hit']:.0f}% <span class='k'>(기준선 대비 {r['lift']:+.1f}%p · {r['n']:,}건)</span>" if r["hit"] is not None else "<span class='k'>없음</span>"
    stars = "★" * r["evidence"] + "☆" * (5 - r["evidence"])
    return (f"<tr><td><b>{html.escape(r['name'])}</b><div class='k'>{html.escape(r['cond'])}</div></td>"
            f"<td>{TF[r['tf']]}<div class='k'>{'추세' if r['type'] == 'trend' else '역추세'}</div></td>"
            f"<td><span title='{html.escape(r['why'])}'>{stars}</span><div class='k'>{html.escape(r['why'])}</div></td>"
            f"<td class='num'>{emp}</td><td class='num'><b>{r['base']}</b></td></tr>")


def build():
    rows = C.table()
    out = [BEGIN, '<h2 id="sig">매수·매도 신호표</h2>',
           '<div class="card"><p class="k" style="margin:0 0 6px">원래 12개 전략과 10분봉 특이 코인 조건에서 겹치는 것을 하나로 합쳤습니다. '
           '각 신호는 <b>매수 또는 매도 한쪽</b>으로만 쓰이고, 비슷한 신호는 같은 그룹으로 묶여 점수를 두 번 세지 않습니다.</p>'
           f'<p class="k" style="margin:0">기본 점수 = 근거 등급(논문·자료) + 실측 적중률(기준선 대비 초과분) + 중요도. 실측: {html.escape(C.EMPIRICAL_NOTE)}.</p></div>']
    for side, title in (("BUY", "매수 신호"), ("SELL", "매도 신호")):
        rs = sorted([r for r in rows if r["side"] == side], key=lambda r: -r["base"])
        out.append(f"<h2>{title} <span class='k'>기본 점수 높은 순</span></h2><div class='card' style='overflow-x:auto'>"
                   "<table><tr><th>신호 (조건)</th><th>기간</th><th>근거</th><th>실측 7일 적중</th><th>점수</th></tr>")
        out += [_row(r) for r in rs]
        out.append("</table></div>")
    tfw = C.TF_W
    out.append(f'''<h2 id="judge">매수점수·매도점수 판정 방법</h2>
<div class="card"><ul>
<li><b>기간별 가중치</b>: 일봉 마감 확정 ×{tfw[("1d", "close")]:g} · 일봉 장중(미확정) ×{tfw[("1d", "live")]:g} · 10분봉 확정 ×{tfw[("10m", "close")]:g} · 10분봉 진행 중 ×{tfw[("10m", "live")]:g}. 오래 확정된 신호일수록 믿을 만하다고 봅니다.</li>
<li><b>최근성</b>: 일봉 신호는 오늘 ×1 · 1일 전 ×{C.DAY_DECAY[1]} · 2일 전 ×{C.DAY_DECAY[2]} · 3일 전부터 0. 10분봉 신호는 {C.TENMIN_HALF}분마다 절반으로 줄어듭니다.</li>
<li><b>추세 국면</b>: 종가가 150일 지수이동평균 위이고 20일선 &gt; 100일선이면 <b>상승</b>, 둘 다 반대면 <b>하락</b>, 그 외 횡보.
 상승장: 추세 매수 ×{C.REGIME_W[("up", "BUY", "trend")]} · 역추세 매수 ×{C.REGIME_W[("up", "BUY", "counter")]} · 추세 매도 ×{C.REGIME_W[("up", "SELL", "trend")]} · 역추세 매도 ×{C.REGIME_W[("up", "SELL", "counter")]}.
 하락장은 반대(역추세 매수 ×{C.REGIME_W[("down", "BUY", "counter")]}). 추세를 거스르는 신호는 실측에서도 약했습니다.</li>
<li><b>겹침 제거</b>: 같은 그룹(예: '지지선·직전 저점 이탈'과 '돌파 실패')은 가장 높은 점수 + 나머지의 25%만 더합니다.</li>
<li><b>합산</b>: 그룹끼리는 100 × (1 − Π(1 − 그룹점수/100)). 근거가 여러 개 겹칠수록 오르지만 100을 넘지 않습니다.</li>
<li><b>판정</b>: 둘 다 {C.WEAK}점 미만이면 <b>신호 약함</b>, 차이가 {C.GAP}점 이상이면 <b>매수 우위 / 매도 우위</b>, 그 사이는 <b>혼조(관망)</b>.
 일봉과 10분봉이 서로 반대를 가리키면 <b>기간 충돌</b>로 따로 표시합니다 (예: 일봉은 매수, 단기는 매도 → 단기 조정 가능성).</li>
</ul></div>
<h2 id="refs">근거 자료</h2>
<div class="card"><ul>''')
    out += [f"<li><b>{html.escape(a)}</b> — {html.escape(b)}</li>" for a, b in SOURCES]
    out.append("<li><b>이 앱의 실측</b> — " + html.escape(C.EMPIRICAL_NOTE) + ". 3년 중 하락 구간이 길어 매도 신호는 우연히 맞을 확률이 높았으므로 기준선 대비로 평가했습니다.</li>")
    out.append("</ul></div>")
    out.append(END)
    return "\n".join(out)


def apply(path="docs/rules.html"):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    block = build()
    if BEGIN in s:
        s = re.sub(re.escape(BEGIN) + ".*?" + re.escape(END), lambda m: block, s, flags=re.S)
    else:
        raise SystemExit("rules.html 에 SIGNALS 표시가 없습니다")
    with open(path, "w", encoding="utf-8") as f:
        f.write(s)
    return s


if __name__ == "__main__":
    apply(os.environ.get("RULES_HTML", "docs/rules.html"))
    print("rules.html 신호표 갱신")
