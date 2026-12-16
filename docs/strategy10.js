// 단기(10분봉) 전략 조건 — engine/features.py 의 m10_flags 를 그대로 옮긴 것 (tests/test_strategy.py 가 결과가 같은지 확인).
// Strat10.eval(bars, S, i) -> {up, down, up_on:[{code,name,w}], down_on, r2h, r24}
// bars: 시간순 [{t,o,h,l,c,v,val}], S: docs/data/strategy.json (weights, conds 이름)
(function (g) {
  const sma = (v, n) => { const o = Array(v.length).fill(null); let s = 0; for (let i = 0; i < v.length; i++) { s += v[i]; if (i >= n) s -= v[i - n]; if (i >= n - 1) o[i] = s / n } return o };
  const ema = (v, n) => { const o = Array(v.length).fill(null); if (v.length < n) return o; let s = 0; for (let i = 0; i < n; i++) s += v[i]; o[n - 1] = s / n; const k = 2 / (n + 1); for (let i = n; i < v.length; i++) o[i] = v[i] * k + o[i - 1] * (1 - k); return o };
  function rsi(c, n = 14) {
    const o = Array(c.length).fill(null); if (c.length <= n) return o;
    let gs = 0, ls = 0; for (let i = 1; i <= n; i++) { const d = c[i] - c[i - 1]; gs += Math.max(d, 0); ls += Math.max(-d, 0) }
    let ag = gs / n, al = ls / n; const val = (a, b) => b === 0 ? (a > 0 ? 100 : 50) : 100 - 100 / (1 + a / b);
    o[n] = val(ag, al);
    for (let i = n + 1; i < c.length; i++) { const d = c[i] - c[i - 1]; ag = (ag * (n - 1) + Math.max(d, 0)) / n; al = (al * (n - 1) + Math.max(-d, 0)) / n; o[i] = val(ag, al) }
    return o;
  }
  function atr(h, l, c, n = 14) {
    const o = Array(c.length).fill(null); if (c.length <= n) return o;
    const tr = [h[0] - l[0]]; for (let i = 1; i < c.length; i++) tr.push(Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1])));
    let a = 0; for (let i = 1; i <= n; i++) a += tr[i]; a /= n; o[n] = a;
    for (let i = n + 1; i < c.length; i++) { a = (a * (n - 1) + tr[i]) / n; o[i] = a }
    return o;
  }
  function adx(h, l, c, n = 14) { // ADX (Wilder) — engine/indicators.py adx 와 같은 계산
    const N = c.length, out = Array(N).fill(null); if (N < 2 * n + 1) return out;
    const tr = Array(N).fill(0), pdm = Array(N).fill(0), mdm = Array(N).fill(0);
    for (let i = 1; i < N; i++) { const up = h[i] - h[i - 1], dn = l[i - 1] - l[i]; pdm[i] = up > dn && up > 0 ? up : 0; mdm[i] = dn > up && dn > 0 ? dn : 0; tr[i] = Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1])) }
    const dx = (a, p, m) => { if (a === 0) return 0; const pd = 100 * p / a, md = 100 * m / a; return pd + md === 0 ? 0 : 100 * Math.abs(pd - md) / (pd + md) };
    let a = 0, p = 0, m = 0; for (let i = 1; i <= n; i++) { a += tr[i]; p += pdm[i]; m += mdm[i] }
    const d = Array(N).fill(0); d[n] = dx(a, p, m);
    for (let i = n + 1; i < N; i++) { a = a - a / n + tr[i]; p = p - p / n + pdm[i]; m = m - m / n + mdm[i]; d[i] = dx(a, p, m) }
    let x = 0; for (let i = n; i < 2 * n; i++) x += d[i]; x /= n; out[2 * n - 1] = x;
    for (let i = 2 * n; i < N; i++) { x = (x * (n - 1) + d[i]) / n; out[i] = x }
    return out;
  }
  function macd(c) {
    const ef = ema(c, 12), es = ema(c, 26), m = ef.map((a, i) => a == null || es[i] == null ? null : a - es[i]);
    const first = m.findIndex(x => x != null), sg = Array(c.length).fill(null);
    if (first >= 0) { const e = ema(m.slice(first), 9); for (let i = 0; i < e.length; i++) sg[first + i] = e[i] }
    return [m, sg, m.map((a, i) => a == null || sg[i] == null ? null : a - sg[i])];
  }
  const cu = (a, b, i) => { const p = a[i - 1], q = b[i - 1], r = a[i], s = b[i]; return !(p == null || q == null || r == null || s == null) && p <= q && r > s };
  const cd = (a, b, i) => { const p = a[i - 1], q = b[i - 1], r = a[i], s = b[i]; return !(p == null || q == null || r == null || s == null) && p >= q && r < s };
  const bround = x => { const f = Math.floor(x), d = x - f; return d > 0.5 ? f + 1 : d < 0.5 ? f : (f % 2 === 0 ? f : f + 1) }; // 파이썬 round 와 같게
  const mean = a => a.reduce((s, x) => s + x, 0) / a.length;
  function bb(c, n = 20, k = 2) { // 볼린저 상단·하단·폭(4σ/중앙)
    const up = Array(c.length).fill(null), lo = Array(c.length).fill(null), w = Array(c.length).fill(null);
    for (let i = n - 1; i < c.length; i++) { const seg = c.slice(i - n + 1, i + 1), m = mean(seg), sd = Math.sqrt(seg.reduce((s, x) => s + (x - m) ** 2, 0) / n); up[i] = m + k * sd; lo[i] = m - k * sd; w[i] = m ? 4 * sd / m : 0 }
    return [up, lo, w];
  }
  const CODES = ["V_BB_REVERT", "V_RSI_EXT", "V_STRETCH", "V_RETEST", "X_VOLSPIKE", "X_BOXBRK", "X_WICK", "X_TREND", "X_SQZ", "X_NOTFAR", "M_RET", "M_EMA", "M_RVOL", "M_BRKVOL", "M_RSI", "M_MACD", "M_BRK", "M_ATRBRK", "M_FLOW", "M_PULLBACK", "M_SCORE80", "M_SQZ_BRK", "M_EXHAUST", "M_HOT_RSI", "M_PANIC", "M_TURN", "M_PB5", "M_SQZ2", "V_RSI30", "M_ADXPB", "M_SQZ2_C", "M_SQZ_BRK_C", "M_BRKVOL_C", "M_TURN_C", "M_HOT_RSI_C"];
  const CONF_BASE = ["M_SQZ2", "M_SQZ_BRK", "M_BRKVOL", "M_TURN", "M_HOT_RSI"];

  function flagsAt(b, i, dayBars = 144, barMin = 10, noConf = false) {
    const out = { 1: [], "-1": [] }, n = b.length;
    if (i < 50 || i >= n) return out;
    const o = b.map(x => x.o), h = b.map(x => x.h), l = b.map(x => x.l), c = b.map(x => x.c), v = b.map(x => x.v);
    const e9 = ema(c, 9), e21 = ema(c, 21), r = rsi(c), [m, sg, hist] = macd(c), at = atr(h, l, c), va20 = sma(v, 20);
    const ret = [0]; for (let k = 1; k < n; k++) ret.push(c[k - 1] ? (c[k] / c[k - 1] - 1) * 100 : 0);
    const val = b.map(x => x.val || x.c * x.v), minval = 3e7 * barMin / 10;
    const e20 = ema(c, 20), e60 = ema(c, 60), [bu, bl, bw20] = bb(c), ax = adx(h, l, c);
    let val144 = 0; for (let k = Math.max(0, i - dayBars + 1); k <= i; k++) val144 += val[k];
    const bbw = Array(n).fill(null);
    for (let k = Math.max(47, i - 150); k <= i; k++) { const seg = c.slice(k - 47, k + 1), mu = mean(seg); bbw[k] = mu ? 4 * Math.sqrt(seg.reduce((s, x) => s + (x - mu) ** 2, 0) / 48) / mu : 0 }
    const seg = ret.slice(i - 48, i), mu = mean(seg), sd = Math.sqrt(seg.reduce((s, x) => s + (x - mu) ** 2, 0) / 48);
    const rng = (h[i] - l[i]) || 1e-12, clv = (c[i] - l[i]) / rng, body = Math.abs(c[i] - o[i]) / rng;
    const hi20 = Math.max(...h.slice(i - 20, i)), lo20 = Math.min(...l.slice(i - 20, i));
    const av = va20[i - 1] || 1e-12, vr = v[i] / av, vr3 = (v[i - 2] + v[i - 1] + v[i]) / 3 / av;
    for (const d of [1, -1]) {
      const F = out[d], on = k => F.push(k);
      if (d * ret[i] > 0 && Math.abs(ret[i]) > 1.5 * sd && sd > 0) on("M_RET");
      if (e21[i] != null && e21[i - 1] != null && d * (e9[i] - e21[i]) > 0 && d * (e9[i] - e9[i - 1]) > 0 && d * (e21[i] - e21[i - 1]) > 0) on("M_EMA");
      if (d * (c[i] - o[i]) > 0 && (vr >= 1.5 || vr3 >= 1.5)) on("M_RVOL");
      if (d > 0 ? c[i] > hi20 : c[i] < lo20) {
        on("M_BRK"); if (vr >= 2) on("M_BRKVOL");
        if (at[i] && (d > 0 ? c[i] - hi20 : lo20 - c[i]) >= 0.3 * at[i]) on("M_ATRBRK");
      }
      if (r[i] != null && r[i - 1] != null) {
        if (d > 0 && ((r[i - 1] < 50 && 50 <= r[i]) || (55 <= r[i] && r[i] <= 75 && r[i] > r[i - 1]))) on("M_RSI");
        if (d < 0 && ((r[i - 1] > 50 && 50 >= r[i]) || (25 <= r[i] && r[i] <= 45 && r[i] < r[i - 1]))) on("M_RSI");
      }
      if (hist[i] != null && hist[i - 1] != null && ((d > 0 && cu(m, sg, i)) || (d < 0 && cd(m, sg, i)) || (d * hist[i] > 0 && Math.abs(hist[i]) > Math.abs(hist[i - 1])))) on("M_MACD");
      if (body >= 0.5 && ((d > 0 && clv >= 0.75 && c[i] > o[i]) || (d < 0 && clv <= 0.25 && c[i] < o[i]))) on("M_FLOW");
      if (i >= dayBars && e21[i] != null && e9[i] != null) {
        const r24 = (c[i] / c[i - dayBars] - 1) * 100;
        if (d * r24 >= 8 && d * (c[i] - e9[i]) > 0 && d * (c[i] - o[i]) > 0)
          for (let k = i - 3; k < i; k++) if (e21[k] != null && ((d > 0 && l[k] <= e21[k]) || (d < 0 && h[k] >= e21[k]))) { on("M_PULLBACK"); break }
      }
      // 변동성 되돌림·재시험
      if (bl[i - 1] != null && bl[i] != null) {
        if (d > 0 && c[i - 1] < bl[i - 1] && c[i] > bl[i] && c[i] > o[i]) on("V_BB_REVERT");
        if (d < 0 && c[i - 1] > bu[i - 1] && c[i] < bu[i] && c[i] < o[i]) on("V_BB_REVERT");
      }
      if (r[i] != null && r[i - 1] != null) {
        if (d > 0 && r[i - 1] <= 25 && r[i] > r[i - 1] && c[i] > o[i]) on("V_RSI_EXT");
        if (d < 0 && r[i - 1] >= 75 && r[i] < r[i - 1] && c[i] < o[i]) on("V_RSI_EXT");
      }
      if (at[i - 1] && e20[i - 1] != null && d * (c[i] - o[i]) > 0 && d * (e20[i - 1] - c[i - 1]) >= 2.5 * at[i - 1]) on("V_STRETCH");
      if (i >= 30 && at[i]) {
        for (let k = i - 6; k < i; k++) {
          const lvl = d > 0 ? Math.max(...h.slice(k - 20, k)) : Math.min(...l.slice(k - 20, k));
          if ((d > 0 && c[k] > lvl) || (d < 0 && c[k] < lvl)) {
            let touched = false; for (let j = k + 1; j <= i; j++) if ((d > 0 && l[j] <= lvl + 0.5 * at[i]) || (d < 0 && h[j] >= lvl - 0.5 * at[i])) { touched = true; break }
            if (touched && d * (c[i] - lvl) > 0 && d * (c[i] - o[i]) > 0) on("V_RETEST");
            break;
          }
        }
      }
      // 로직표 v2 (엑셀)
      if (d * (c[i] - o[i]) > 0 && v[i] >= 2.5 * av) on("X_VOLSPIKE");
      if (bu[i] != null && i >= 12 && ((d > 0 && c[i] > Math.max(...h.slice(i - 12, i)) && c[i] > bu[i]) || (d < 0 && c[i] < Math.min(...l.slice(i - 12, i)) && c[i] < bl[i]))) on("X_BOXBRK");
      if (d * (c[i] - o[i]) > 0 && (d > 0 ? (h[i] - c[i]) / rng : (c[i] - l[i]) / rng) <= 0.35) on("X_WICK");
      if (e60[i] != null && d * (e20[i] - e60[i]) > 0 && val144 >= 1e10) on("X_TREND");
      if (i >= 140 && bw20[i] != null && bw20[i - 1] != null && d * (c[i] - o[i]) > 0 && bw20[i] > bw20[i - 1]) {
        const ws = bw20.slice(i - 130, i - 10).filter(x => x != null).sort((a, b) => a - b), rec = bw20.slice(i - 10, i).filter(x => x != null);
        if (ws.length && Math.min(...rec) <= ws[Math.floor(0.25 * (ws.length - 1))]) on("X_SQZ");
      }
      if (e20[i] != null) { const gap = d * (c[i] / e20[i] - 1) * 100; if (gap > 0 && gap <= 4.5) on("X_NOTFAR") }
      { const w = v.slice(i - 48, i), wm = mean(w), z = (v[i] - wm) / (Math.sqrt(w.reduce((s, x) => s + (x - wm) ** 2, 0) / 48) || 1e-12);
        const a10 = d * ret[i], a5 = d * ret[i] / 2, ap = d * (ret[i] - ret[i - 1]);
        const pts = (vr >= 5 ? 25 : vr >= 3 ? 20 : vr >= 2 ? 10 : 0) + (z >= 3 ? 15 : z >= 2 ? 10 : z >= 1.5 ? 5 : 0) + (a10 >= 2 ? 25 : a10 >= 1.5 ? 20 : a10 >= 1 ? 15 : a10 >= 0.5 ? 5 : 0)
          + (a5 >= 0.75 ? 15 : a5 >= 0.5 ? 10 : a5 >= 0.25 ? 5 : 0) + bround(Math.max(0, Math.min(10, ap * 10))) + (val[i] >= minval ? 10 : 0);
        if (pts >= 80) on("M_SCORE80") }
      if (i >= 62) {
        const hi48 = Math.max(...h.slice(i - 48, i)), lo48 = Math.min(...l.slice(i - 48, i)), v48r = v[i] / (mean(v.slice(i - 48, i)) || 1e-12);
        if (d > 0 && c[i] > hi48 && v48r >= 3 && c[i] > o[i] && body >= 0.65 && (c[i] / c[i - 12] - 1) * 100 < 15 && i - 1 - 143 - 47 >= 0 && bbw[i - 1] != null) {
          const ws = bbw.slice(i - 144, i).filter(x => x != null).sort((a, b) => a - b);
          if (ws.length && bbw[i - 1] <= ws[Math.floor(0.25 * (ws.length - 1))]) on("M_SQZ_BRK");
        }
        if (d < 0 && c[i] < lo48 && v48r >= 3 && c[i] < o[i] && body >= 0.65) on("M_SQZ_BRK");
      }
      // 로직표 12-16: ADX 추세 눌림목
      if (i >= 61 && e60[i] != null && ax[i] != null && ax[i] >= 25) {
        if (d > 0 && e20[i] > e60[i] && Math.min(l[i], l[i - 1]) <= e20[i] * 1.003 && c[i] > e20[i] && c[i] > h[i - 1] && c[i] > o[i]) on("M_ADXPB");
        if (d < 0 && e20[i] < e60[i] && Math.max(h[i], h[i - 1]) >= e20[i] * 0.997 && c[i] < e20[i] && c[i] < l[i - 1] && c[i] < o[i]) on("M_ADXPB");
      }
      // 로직표 v2: 추세 전환 초입 · 5% 눌림 · 수축 돌파 · RSI 30 재돌파 (engine/features.py 와 같음)
      if (i >= 61 && e60[i - 1] != null && r[i] != null) {
        if (d > 0 && e20[i - 1] <= e60[i - 1] && c[i] > e20[i] && c[i] > Math.max(...h.slice(i - 12, i)) && r[i] < 70 && c[i] > o[i]) on("M_TURN");
        if (d < 0 && e20[i - 1] >= e60[i - 1] && c[i] < e20[i] && c[i] < Math.min(...l.slice(i - 12, i)) && r[i] > 30 && c[i] < o[i]) on("M_TURN");
      }
      if (i >= dayBars && e20[i] != null && r[i] != null) {
        const r24 = (c[i] / c[i - dayBars] - 1) * 100;
        if (d > 0 && r24 >= 5 && l[i] <= e20[i] * 1.005 && c[i] > e20[i] && c[i] > h[i - 1] && r[i] >= 40 && r[i] <= 65) on("M_PB5");
        if (d < 0 && r24 <= -5 && h[i] >= e20[i] * 0.995 && c[i] < e20[i] && c[i] < l[i - 1] && r[i] >= 35 && r[i] <= 60) on("M_PB5");
      }
      if (i >= 70 && bw20[i - 1] != null && r[i] != null && d * (c[i] - o[i]) > 0 && v[i] >= 2.5 * av) {
        const ws = bw20.slice(i - 50, i).filter(x => x != null).sort((a, b) => a - b), bd = Math.abs(c[i] - o[i]), wick = d > 0 ? h[i] - c[i] : c[i] - l[i];
        if (ws.length && bw20[i - 1] <= ws[Math.floor(0.25 * (ws.length - 1))] && wick <= 0.5 * bd &&
            ((d > 0 && c[i] > Math.max(...h.slice(i - 36, i)) && r[i] < 70) || (d < 0 && c[i] < Math.min(...l.slice(i - 36, i)) && r[i] > 30))) on("M_SQZ2");
      }
      if (i >= 20 && r[i] != null && r[i - 1] != null && r.slice(i - 5, i).every(x => x != null)) {
        const w5 = r.slice(i - 5, i);
        if (d > 0 && Math.min(...w5) <= 25 && r[i - 1] < 30 && 30 <= r[i] && c[i] > h[i - 1]) on("V_RSI30");
        if (d < 0 && Math.max(...w5) >= 75 && r[i - 1] > 70 && 70 >= r[i] && c[i] < l[i - 1]) on("V_RSI30");
      }
      if (i >= 12) {
        const r12 = (c[i] / c[i - 12] - 1) * 100, uw = (h[i] - Math.max(o[i], c[i])) / rng, lw = (Math.min(o[i], c[i]) - l[i]) / rng, v48 = mean(v.slice(i - 48, i)) || 1e-12;
        if (d < 0 && r12 >= 8 && v[i] / v48 >= 3.5 && uw >= 0.55) on("M_EXHAUST");
        if (d > 0 && r12 <= -8 && v[i] / v48 >= 3.5 && lw >= 0.55) on("M_EXHAUST");
        if (r[i] != null && v[i] / v48 >= 3.5) { if (d < 0 && r12 >= 8 && r[i] >= 78) on("M_HOT_RSI"); if (d > 0 && r12 <= -8 && r[i] <= 22) on("M_HOT_RSI") }
        const p12 = (c[i - 1] / c[i - 13] - 1) * 100, pv = v[i - 1] / (mean(v.slice(i - 49, i - 1)) || 1e-12);
        if (pv >= 3.5 && v[i] <= 0.45 * v[i - 1]) {
          if (d > 0 && p12 <= -8 && l[i] >= l[i - 1] && (c[i] >= o[i] || lw >= 0.45)) on("M_PANIC");
          if (d < 0 && p12 >= 8 && h[i] <= h[i - 1] && (c[i] <= o[i] || uw >= 0.45)) on("M_PANIC");
        }
      }
    }
    if (!noConf) { // 확인 진입: 셋업이 켜진 봉(가장 최근 1~2봉 전) 뒤 봉들이 그 봉 중간값 너머에서 버티고 이번 봉이 같은 방향 마감 (engine/features.py 와 같음)
      const prev = [flagsAt(b, i - 1, dayBars, barMin, true), flagsAt(b, i - 2, dayBars, barMin, true)];
      for (const d of [1, -1]) for (const k of CONF_BASE) {
        for (let q = 0; q < 2; q++) {
          const j = i - 1 - q;
          if (!prev[q][d].includes(k)) continue;
          const mid = (o[j] + c[j]) / 2;
          let ok = d * (c[i] - o[i]) > 0;
          for (let t = j + 1; t <= i && ok; t++) if (!(d * (c[t] - mid) > 0)) ok = false;
          if (ok) out[d].push(k + "_C");
          break;
        }
      }
    }
    return out;
  }
  function evalBars(bars, S, i, barMin = 10) {
    const n = bars.length; i = i == null ? n - 1 : i;
    const dayBars = 144 * (10 / barMin), W = (S && S.weights) || {}, names = {}, sh = (S && S.short) || {};
    // 평가 기간: 최근 w봉 안에 켜진 조건 (엔진 strategy.m10_eval 과 같음)
    const F = { 1: [], "-1": [] };
    for (const [d, w] of [[1, sh.win_up || 1], [-1, sh.win_down || 1]])
      for (let j = Math.max(50, i - w + 1); j <= i; j++) for (const k of flagsAt(bars, j, dayBars, barMin)[d]) if (!F[d].includes(k)) F[d].push(k);
    for (const c of (S && S.conds) || []) names[c.code] = c.name;
    const res = {};
    for (const [d, key] of [[1, "up"], [-1, "down"]]) {
      const on = F[d].map(k => ({ code: k, name: names[`${k}|${d}`] || k, w: W[`${k}|${d}`] || 0 })).sort((a, b) => b.w - a.w);
      res[key] = Math.min(100, Math.round(on.reduce((s, x) => s + x.w, 0) * 10) / 10); res[key + "_on"] = on;
    }
    res.r2h = i >= 12 ? (bars[i].c / bars[i - 12].c - 1) * 100 : null;
    res.r24 = i >= dayBars ? (bars[i].c / bars[i - dayBars].c - 1) * 100 : null;
    return res;
  }
  // 숏 차단 필터 (엔진 features.short_lock 과 같음): 종가 EMA20 위 / RSI 65↑ / 직전 3봉 안 거래량 20봉 평균 3배↑
  function shortLock(bars, i) {
    const c = bars.map(b => b.c), v = bars.map(b => b.v), e20 = ema(c, 20), r = rsi(c);
    if ((e20[i] != null && c[i] > e20[i]) || (r[i] != null && r[i] >= 65)) return true;
    for (let k = Math.max(20, i - 2); k <= i; k++) { let s = 0; for (let j = k - 20; j < k; j++) s += v[j]; if (s && v[k] >= 3 * s / 20) return true }
    return false;
  }
  // 셋업 필터 (엔진 paper.setup_block 과 같은 규칙). 진입 안 하면 이유, 하면 null. btc24 = BTC 24시간 등락(%) (모르면 null)
  const sgn = v => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
  function setupBlock(x, F, lock, v24, btc24, btcUp, r2h, btr, b1h) {
    const f = x.filter || {}, d = x.dir;
    if (d < 0 && (btc24 || 0) > 2 && btcUp) return `BTC 강세 중 숏 금지 (24시간 +${btc24.toFixed(1)}% · EMA20 상승)`;
    if (b1h != null && d * b1h < -1.5) return `BTC 1시간 ${sgn(b1h)} 급변 (진입 반대 방향)`;
    if (v24 != null && !(v24 >= 10 && v24 <= 70)) return `24시간 변동폭 ${v24.toFixed(1)}% (진입은 10~70%만)`;
    if (f.v24_max && v24 != null && v24 > f.v24_max) return `24시간 변동폭 ${v24.toFixed(1)}% > ${f.v24_max}%`;
    if (f.r2h_max != null && (r2h || 0) > f.r2h_max) return `2시간 등락 ${sgn(r2h || 0)} > +${f.r2h_max}% (추격·반등 진행 중)`;
    if (f.b24_min != null && (btc24 == null || btc24 < f.b24_min)) return `BTC 24시간 ${btc24 == null ? "확인 실패" : sgn(btc24)} < ${f.b24_min}%`;
    if (f.b24_max != null && (btc24 == null || btc24 > f.b24_max)) return `BTC 24시간 ${btc24 == null ? "확인 실패" : sgn(btc24)} > ${f.b24_max}%`;
    if (f.btr && btr !== f.btr) return f.btr > 0 ? "BTC 10분봉 정배열(EMA20>EMA60) 아님" : "BTC 10분봉 역배열(EMA20<EMA60) 아님";
    if (f.v24_min && v24 < f.v24_min) return `24시간 변동폭 ${v24.toFixed(1)}% < ${f.v24_min}%`;
    if (f.lock && x.dir < 0 && lock) return "숏 차단 필터";
    if (f.btc && (btc24 == null || x.dir * btc24 < 0)) return btc24 == null ? "BTC 흐름 확인 못 함" : `BTC 24시간 ${btc24 > 0 ? "+" : ""}${btc24.toFixed(1)}% (반대 방향)`;
    if (f.regime && !(btc24 != null && (x.dir > 0 ? (btc24 >= -2 || btcUp) : btc24 <= 2)))
      return (x.dir > 0 ? "BTC 레짐 미달 (롱: BTC 24시간 −2%↑ 또는 EMA20 상승)" : "BTC 레짐 미달 (숏: BTC 24시간 +2% 이하)") + (btc24 != null ? ` · 지금 ${btc24 > 0 ? "+" : ""}${btc24.toFixed(1)}%` : " · BTC 확인 실패");
    if (f.trend && !F[x.dir].includes("X_TREND")) return x.dir > 0 ? "10분봉 정배열·거래대금 100억 미달" : "10분봉 역배열·거래대금 100억 미달";
    return null;
  }
  // 단기 봇 셋업: 마지막 봉에서 켜진 셋업 (엔진 strategy.setup_eval 과 같음). fired = 필터까지 통과(봇이 들어갈 것), blocked = 켜졌지만 필터 미달
  function setupsAt(bars, S, i, barMin = 10, btc24 = null, btcUp = null, btr = null, b1h = null) {
    const sets = (S && S.short && S.short.setups) || [], n = bars.length; i = i == null ? n - 1 : i;
    if (!sets.length || n < 60) return { fired: [], blocked: [], v24: null };
    const dayBars = 144 * (10 / barMin), F = flagsAt(bars, i, dayBars, barMin), seg = bars.slice(Math.max(0, i - 144), i + 1);
    const lo = Math.min(...seg.map(b => b.l)), v24 = lo ? (Math.max(...seg.map(b => b.h)) / lo - 1) * 100 : 0;
    const on = sets.filter(x => F[x.dir].includes(x.code)), lock = on.some(x => x.dir < 0) ? shortLock(bars, i) : false;
    const k2 = 12 * (10 / barMin), r2h = i >= k2 ? (bars[i].c / bars[i - k2].c - 1) * 100 : null;
    const fired = [], blocked = [];
    for (const x of on) { const why = setupBlock(x, F, lock, Math.round(v24 * 10) / 10, btc24, btcUp, r2h, btr, b1h); if (why) blocked.push({ ...x, block: why }); else fired.push(x) }
    return { fired, blocked, v24 };
  }
  g.Strat10 = { flagsAt, eval: evalBars, setups: setupsAt, shortLock, CODES };
})(typeof window !== "undefined" ? window : globalThis);
