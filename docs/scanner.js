// 특이 코인 스캐너 v3
//  - 파일2: 급등·급락 점수표(100점) → 80점 이상
//  - 파일3: 4구간 판별(SURGE_START / SHORT_TOP / CRASH_START / PANIC_BOTTOM)
//  기준 봉: 10분봉. 봉 개수(48·12·20봉 등)와 4구간 수치는 엑셀 그대로, 점수표 가격 기준만 10분에 맞게 약 1/2로 낮춤
//  - 업비트 상장 공지(7일 이내 거래지원 개시)
// 순수 계산 함수는 CoinScan 객체로 노출 (node 테스트 가능)
(function (root) {
"use strict";
const MIN = 60e3, BARMIN = 10, BAR = BARMIN * MIN;

const mean = a => a.length ? a.reduce((s, x) => s + x, 0) / a.length : 0;
const std = a => { const m = mean(a); return Math.sqrt(mean(a.map(x => (x - m) ** 2))); };
const pct = x => x == null || !isFinite(x) ? "-" : (x >= 0 ? "+" : "") + x.toFixed(2) + "%";
const pf = p => p >= 1000 ? Math.round(p).toLocaleString("ko-KR") : p >= 100 ? p.toFixed(1) : p >= 1 ? p.toFixed(2) : p.toFixed(4);
const won = v => v >= 1e8 ? (v / 1e8).toFixed(1) + "억" : v >= 1e4 ? Math.round(v / 1e4).toLocaleString("ko-KR") + "만" : Math.round(v) + "";

// 업비트 캔들 → {t(시작 ms), o,h,l,c, v(수량), val(거래대금)} 시간순
const toBars = arr => arr.map(c => ({ t: Date.parse(c.candle_date_time_utc + "Z"), o: c.opening_price, h: c.high_price, l: c.low_price, c: c.trade_price, v: c.candle_acc_trade_volume, val: c.candle_acc_trade_price })).sort((a, b) => a.t - b.t);

// 1분봉에서 시각 t 시점의 가격(그 시각까지 끝난 마지막 1분봉 종가)
function priceAtFn(b1, now, price) {
  return t => {
    if (t >= now - 1000) return price;
    let p = null;
    for (const b of b1) { if (b.t + MIN <= t) p = b.c; else break; }
    return p;
  };
}
const ret = (a, b) => (a == null || b == null || !b) ? null : (a / b - 1) * 100;

// ---------- 파일2: 점수표
function zScore(v, hist) {
  const L = hist.map(x => Math.log1p(x)), s = std(L);
  return s > 0 ? (Math.log1p(v) - mean(L)) / s : 0;
}
function score2(x, minVal) {
  const out = {};
  for (const dir of [1, -1]) {
    const items = []; let s = 0;
    const add = (name, pts, max, txt) => { s += pts; items.push({ name, pts, max, txt }); };
    const r10 = x.r10 ?? 0, r5 = x.r5 ?? 0, r10p = x.r10p ?? 0;
    add("거래량 배율", x.rvol >= 5 ? 25 : x.rvol >= 3 ? 20 : x.rvol >= 2 ? 10 : 0, 25, x.rvol.toFixed(1) + "배");
    add("거래량 Z-score", x.z >= 3 ? 15 : x.z >= 2 ? 10 : x.z >= 1.5 ? 5 : 0, 15, x.z.toFixed(1));
    const a10 = dir * r10;
    add("10분 변동률", a10 >= 2 ? 25 : a10 >= 1.5 ? 20 : a10 >= 1 ? 15 : a10 >= 0.5 ? 5 : 0, 25, pct(x.r10));
    const a5 = dir * r5;
    add("5분 변동률", a5 >= 0.75 ? 15 : a5 >= 0.5 ? 10 : a5 >= 0.25 ? 5 : 0, 15, pct(x.r5));
    const acc = r10 - r10p;
    add("가격 가속도", Math.round(Math.max(0, Math.min(10, dir * acc * 10))), 10, (acc >= 0 ? "+" : "") + acc.toFixed(2) + "%p");
    add("10분 거래대금", x.val >= minVal ? 10 : 0, 10, won(x.val) + "원");
    out[dir] = { score: s, items, hot: x.r40 != null && dir * x.r40 >= 4 };
  }
  return out;
}
// 진행 중 봉(잠정)과 마지막 완성봉(확정) 각각 점수 계산
function evalScore(bb, b1, price, now, minVal) {
  const cs = Math.floor(now / BAR) * BAR;
  const done = bb.filter(b => b.t < cs), cur = bb.find(b => b.t === cs);
  const P = priceAtFn(b1, now, price), res = [];
  if (done.length < 30) return res;
  // 잠정: 봉 시작 3분 경과 후, 같은 경과시간 기준선(평균 × 경과/10)과 비교
  const el = (now - cs) / MIN;
  if (cur && el >= 3) {
    const k = el / BARMIN, p10 = P(now - BAR);
    res.push({ stage: "live", barT: cs, rvol: cur.v / (mean(done.slice(-20).map(b => b.v)) * k || 1), z: zScore(cur.v / k, done.slice(-48).map(b => b.v)),
      r10: ret(price, p10), r5: ret(price, P(now - 5 * MIN)), r10p: ret(p10, P(now - 2 * BAR)), r40: ret(price, P(now - 4 * BAR)), val: cur.val });
  }
  // 확정: 마지막 완성 10분봉
  const last = done[done.length - 1], prior = done.slice(0, -1), e = last.t + BAR;
  if (prior.length >= 20) {
    const q = i => prior[prior.length - i];
    res.push({ stage: "close", barT: last.t, rvol: last.v / (mean(prior.slice(-20).map(b => b.v)) || 1), z: zScore(last.v, prior.slice(-48).map(b => b.v)),
      r10: ret(last.c, q(1).c), r5: ret(last.c, P(e - 5 * MIN)), r10p: ret(q(1).c, q(2).c), r40: ret(last.c, q(4).c), val: last.val });
  }
  const hits = [];
  for (const x of res) {
    const sc = score2(x, minVal);
    const dir = sc[1].score >= sc[-1].score ? 1 : -1, r = sc[dir];
    hits.push({ kind: "score", stage: x.stage, barT: x.barT, dir, score: r.score, items: r.items, hot: r.hot, label: dir > 0 ? "급등 후보" : "급락 후보", raw: x });
  }
  return hits;
}

// ---------- 파일3: 4구간 판별 (마감 확정 봉 기준)
function rsi14(closes) {
  if (closes.length < 15) return null;
  let g = 0, l = 0;
  for (let i = 1; i <= 14; i++) { const d = closes[i] - closes[i - 1]; if (d > 0) g += d; else l -= d; }
  g /= 14; l /= 14;
  for (let i = 15; i < closes.length; i++) { const d = closes[i] - closes[i - 1]; g = (g * 13 + Math.max(d, 0)) / 14; l = (l * 13 + Math.max(-d, 0)) / 14; }
  return l === 0 ? 100 : 100 - 100 / (1 + g / l);
}
function bbWidth(done, k) { const cl = done.slice(k - 47, k + 1).map(b => b.c), m = mean(cl); return m ? 4 * std(cl) / m : 0; }
function squeeze(done, j) {
  if (j - 143 - 47 < 0) return null; // 데이터 부족
  const ws = []; for (let k = j - 143; k <= j; k++) ws.push(bbWidth(done, k));
  const sorted = [...ws].sort((a, b) => a - b), q25 = sorted[Math.floor(0.25 * (sorted.length - 1))];
  return { on: ws[ws.length - 1] <= q25, w: ws[ws.length - 1], q25 };
}
function evalPattern(bb, now, minVal24) {
  const cs = Math.floor(now / BAR) * BAR, done = bb.filter(b => b.t < cs), n = done.length, i = n - 1;
  if (n < 62) return [];
  const c = done[i], p = done[i - 1];
  const win = end => done.slice(end - 48, end);
  const avgV = end => mean(win(end).map(b => b.v));
  const avgVal = mean(win(i).map(b => b.val));
  if (avgVal < minVal24) return [];
  const rng = b => (b.h - b.l) || 1e-12;
  const body = b => Math.abs(b.c - b.o) / rng(b), uw = b => (b.h - Math.max(b.o, b.c)) / rng(b), lw = b => (Math.min(b.o, b.c) - b.l) / rng(b);
  const r6 = k => (done[k].c / done[k - 12].c - 1) * 100;
  const hi = Math.max(...win(i).map(b => b.h)), lo = Math.min(...win(i).map(b => b.l));
  const vr = c.v / (avgV(i) || 1), rsi = rsi14(done.map(b => b.c)), sq = squeeze(done, i - 1);
  const f2 = x => x.toFixed(2), out = [];
  const add = (label, name, dir, conds) => out.push({ kind: "pattern", stage: "close", barT: c.t, dir, label, name, conds });

  if (sq && sq.on && c.c > hi && r6(i) < 15 && vr >= 3 && c.c > c.o && body(c) >= 0.65)
    add("SURGE_START", "급등 초입", 1, [`변동성 수축(BB폭 하위25%)`, `48봉(8시간) 최고가 돌파 (${pf(hi)} → ${pf(c.c)})`, `12봉(2시간) 상승률 ${pct(r6(i))} (<15%)`, `거래량 ${vr.toFixed(1)}배 (≥3.0)`, `양봉 몸통비율 ${f2(body(c))} (≥0.65)`]);
  if (r6(i) >= 8 && vr >= 3.5 && (uw(c) >= 0.55 || (rsi != null && rsi >= 78)))
    add("SHORT_TOP", "단기 고점", -1, [`12봉(2시간) 상승률 ${pct(r6(i))} (≥8%)`, `거래량 ${vr.toFixed(1)}배 (≥3.5)`, uw(c) >= 0.55 ? `윗꼬리 비율 ${f2(uw(c))} (≥0.55)` : `RSI ${rsi.toFixed(1)} (≥78)`]);
  if (c.c < lo && vr >= 3 && c.c < c.o && body(c) >= 0.65)
    add("CRASH_START", "급락 초입", -1, [`48봉(8시간) 최저가 이탈 (${pf(lo)} → ${pf(c.c)})`, `거래량 ${vr.toFixed(1)}배 (≥3.0)`, `음봉 몸통비율 ${f2(body(c))} (≥0.65)`]);
  const pvr = p.v / (avgV(i - 1) || 1);
  if (r6(i - 1) <= -8 && c.l >= p.l && pvr >= 3.5 && c.v <= 0.45 * p.v && (c.c >= c.o || lw(c) >= 0.45))
    add("PANIC_BOTTOM", "투매 마무리", 1, [`직전 봉 기준 12봉(2시간) 하락률 ${pct(r6(i - 1))} (≤-8%)`, `신저가 방어 (저가 ${pf(c.l)} ≥ 직전 ${pf(p.l)})`, `직전 봉 거래량 ${pvr.toFixed(1)}배 (≥3.5)`, `현재 거래량 직전의 ${Math.round(c.v / p.v * 100)}% (≤45%)`, c.c >= c.o ? "양봉" : `아랫꼬리 ${f2(lw(c))} (≥0.45)`]);
  return out;
}

// ---------- 상장 공지
const LIST_RE = /(신규\s*거래\s*지원|디지털\s*자산\s*추가|마켓\s*추가|거래\s*지원\s*안내|거래지원\s*개시)/;
const EXCL_RE = /(종료|유의|경고|입출금|에어드랍|이벤트|점검)/;
const isListing = t => LIST_RE.test(t || "") && !EXCL_RE.test(t || "");
const stripTags = s => String(s || "").replace(/<[^>]+>/g, " ").replace(/&nbsp;/g, " ").replace(/\s+/g, " ");
const D_PART = "(?:(\\d{4})\\s*[년.\\-/]\\s*)?(\\d{1,2})\\s*[월.\\-/]\\s*(\\d{1,2})\\s*일?(?:\\s*\\([^)]{1,3}\\))?";
const DATE_TIME_RE = new RegExp(D_PART + "[^\\d]{0,12}?(?:(오전|오후)\\s*)?(\\d{1,2})\\s*(?::|시)\\s*(\\d{2})?");
const DATE_RE = new RegExp(D_PART);
function parseStart(body, posted) {
  const text = stripTags(body);
  const k = text.search(/거래\s*(?:지원\s*)?(?:개시|시작)|개시\s*시점|오픈\s*시점/);
  const seg = k >= 0 ? text.slice(k, k + 160) : "";
  const m = seg.match(DATE_TIME_RE) || seg.match(DATE_RE);
  if (!m) return null;
  const py = posted ? new Date(Date.parse(posted)).getUTCFullYear() : new Date().getUTCFullYear();
  const y = m[1] ? +m[1] : py, mo = +m[2], d = +m[3];
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  let h = m[5] != null ? +m[5] : 0; const mi = m[6] != null ? +m[6] : 0;
  if (m[4] === "오후" && h < 12) h += 12;
  if (m[4] === "오전" && h === 12) h = 0;
  return { t: Date.UTC(y, mo - 1, d, h - 9, mi), timeKnown: m[5] != null };
}
const tickersOf = t => [...String(t).matchAll(/\(([A-Z0-9]{2,12})\)/g)].map(x => x[1]);

root.CoinScan = { BARMIN, BAR, MIN, mean, std, pct, won, toBars, priceAtFn, zScore, score2, evalScore, rsi14, squeeze, evalPattern, isListing, parseStart, tickersOf, stripTags };
})(typeof window !== "undefined" ? window : globalThis);
