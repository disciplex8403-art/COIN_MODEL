// 공용 도우미: 업비트 캔들 변환 · 상장 공지(7일 이내 거래지원 개시)
//  (특이 코인 판별은 strategy10.js — 단기 전략표 조건. 예전 급등·급락 점수표·4구간은 전략표로 옮겨 검증·배점함)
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

root.CoinScan = { BARMIN, BAR, MIN, mean, std, pct, won, toBars, isListing, parseStart, tickersOf, stripTags };
})(typeof window !== "undefined" ? window : globalThis);
