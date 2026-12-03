# -*- coding: utf-8 -*-
"""v21 체급 전환 지연 계측 — '체급 변경 → 화면 반영'까지의 벽시계 시간과
   그 안의 JS 계산(buildTree/predict/renderMedals)·네트워크(fetch) 시간을 나눠 잰다.

사용:
  python3 scratch/v21_measure.py [--live] [--div 남자중학부] [--levels -55,-66,-73] [--gid 529]
  --live 를 주면 전산망(sportsdiary) 호출을 실제로 허용한다. 없으면 차단(로컬만).
"""
import asyncio, sys, json
from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8765/index.html"
ARGS = sys.argv[1:]
LIVE = "--live" in ARGS
DIVNAME = "남자중학부"
LEVELS = ["-55", "-66", "-73"]
GID = "529"
for i, a in enumerate(ARGS):
    if a == "--div":
        DIVNAME = ARGS[i + 1]
    if a == "--levels":
        LEVELS = ARGS[i + 1].split(",")
    if a == "--gid":
        GID = ARGS[i + 1]
    if a.startswith("http"):
        BASE = a

INSTRUMENT = r"""
() => {
  const P = window.__perf = { buildTree: [], predict: [], renderBracket: [], renderMedals: [],
                              actualMedals: [], renders: 0 };
  const wrapSync = (name, key) => {
    const f = window[name];
    if (!f || f.__wrapped) return;
    const w = function (...a) {
      const t0 = performance.now();
      try { return f.apply(this, a); }
      finally { P[key].push(performance.now() - t0); if (name === 'renderBracket') P.renders += 1; }
    };
    w.__wrapped = 1;
    window[name] = w;
  };
  ['buildTree', 'predict', 'renderBracket', 'renderMedals', 'actualMedals'].forEach((n) => wrapSync(n, n));
  const of = window.fetch;
  window.fetch = function (u, o) {
    const url = typeof u === 'string' ? u : (u && u.url) || '';
    const rec = { url, t0: performance.now(), ms: null };
    (window.__net || (window.__net = [])).push(rec);
    return of.call(this, u, o).then((r) => { rec.ms = performance.now() - rec.t0; rec.status = r.status; return r; },
      (e) => { rec.ms = performance.now() - rec.t0; rec.err = String(e && e.message || e); throw e; });
  };
  window.__reset = () => {
    P.buildTree = []; P.predict = []; P.renderBracket = []; P.renderMedals = []; P.actualMedals = [];
    P.renders = 0; window.__net = [];
  };
  window.__switch = (code, settleMs) => new Promise((resolve) => {
    const sel = document.querySelector('#selLevel');
    const before = P.renders;
    const t0 = performance.now();
    sel.value = code;
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    const tick = () => {
      if (P.renders > before) { resolve({ ms: performance.now() - t0, rendered: P.renders - before }); return; }
      if (performance.now() - t0 > (settleMs || 20000)) { resolve({ ms: -1, rendered: 0 }); return; }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}
"""


async def setup(page, gid, divname, levelpart):
    await page.click('.tabbtn[data-tab="bracket"]')
    await page.wait_for_timeout(400)
    await page.select_option("#selTournament", gid)
    await page.wait_for_timeout(800)
    dv = await page.eval_on_selector_all("#selDivision option", "a=>a.map(o=>({v:o.value,t:o.textContent}))")
    await page.select_option("#selDivision", next(o for o in dv if divname in o["t"])["v"])
    await page.wait_for_timeout(800)
    lv = await page.eval_on_selector_all("#selLevel option", "a=>a.map(o=>({v:o.value,t:o.textContent}))")
    code = next(o for o in lv if levelpart in o["t"])["v"]
    await page.select_option("#selLevel", code)
    await page.wait_for_timeout(1500)


async def level_codes(page, part):
    lv = await page.eval_on_selector_all("#selLevel option", "a=>a.map(o=>({v:o.value,t:o.textContent}))")
    return next(o for o in lv if part in o["t"])


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = await ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
        if not LIVE:
            await page.route("**://judo.sportsdiary.co.kr/**", lambda route: route.abort())
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(500)
        print("version:", await page.eval_on_selector("#appVer", "e=>e.textContent"))
        await page.evaluate(INSTRUMENT)
        await setup(page, GID, DIVNAME, LEVELS[0])

        rows = []
        seq = LEVELS + LEVELS
        for i, part in enumerate(seq):
            lv = await level_codes(page, part)
            await page.evaluate("() => window.__reset()")
            res = await page.evaluate("(c) => window.__switch(c, 20000)", lv["v"])
            await page.wait_for_timeout(2500)   # 백그라운드 전산망 동기화까지 자리 잡을 시간
            perf = await page.evaluate("() => window.__perf")
            net = await page.evaluate("() => window.__net")
            api = [n for n in net if "sportsdiary" in n["url"]]
            det = [n for n in net if "/data/player/" in n["url"]]
            det_ok = [n for n in det if n.get("status") == 200]
            row = {
                "level": part, "name": lv["t"], "switch_ms": round(res["ms"], 1), "renders": res.get("rendered"),
                "buildTree_n": len(perf["buildTree"]), "buildTree_ms": round(sum(perf["buildTree"]), 1),
                "predict_n": len(perf["predict"]), "predict_ms": round(sum(perf["predict"]), 1),
                "renderBracket_ms": round(sum(perf["renderBracket"]), 1),
                "renderMedals_ms": round(sum(perf["renderMedals"]), 1),
                "api_n": len(api), "api_ms": round(sum((n["ms"] or 0) for n in api), 1),
                "detail_n": len(det), "detail_ok": len(det_ok),
                "detail_ms": round(sum((n["ms"] or 0) for n in det_ok), 1),
            }
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False))

        print("\nerrors:", errs[:6])
        with open("/workspace/work/judo-predictor/scratch/v21_measure_result.json", "w") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        await ctx.close()
        await b.close()


asyncio.run(main())
