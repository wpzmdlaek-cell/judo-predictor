# -*- coding: utf-8 -*-
"""v20 vs v21 화면 동일성 회귀 — 같은 데이터로 대진표·3단 메달·경기 카드 텍스트를 비교한다.
   (캐시를 넣어도 계산 결과가 그대로인지 확인)

사용: python3 scratch/v21_regress.py
"""
import asyncio, json, sys
from playwright.async_api import async_playwright

V20 = "http://127.0.0.1:8766/index.html"
V21 = "http://127.0.0.1:8765/index.html"
CASES = [("529", "남자중학부", ["-45", "-48", "-55", "-66", "-73"]),
         ("529", "남자고등부", ["-55", "-60", "-73"]),
         ("512", "남자중학부", ["-55", "-66"])]

GRAB = r"""
() => {
  const t = (sel) => (document.querySelector(sel)?.innerText || '').replace(/\s+/g, ' ').trim();
  const secs = ['medalSecPre', 'medalSecLive', 'medalSecActual'].map((id) => {
    const el = document.getElementById(id);
    if (!el) return { id, hidden: true, txt: '' };
    return { id, hidden: el.classList.contains('hidden'), txt: el.innerText.replace(/\s+/g, ' ').trim() };
  });
  const cols = Array.from(document.querySelectorAll('#bracket .round-col')).map((c) => c.innerText.replace(/\s+/g, ' ').trim());
  return {
    info: t('#levelInfo'), status: t('#levelStatus'), secs, cols,
    cards: document.querySelectorAll('#bracket .match').length,
    badges: Array.from(document.querySelectorAll('#bracket .pred')).map((b) => b.innerText.trim()),
  };
}
"""


async def switch(page, gid, divname, part, pause=2200):
    await page.select_option("#selTournament", gid)
    await page.wait_for_timeout(700)
    dv = await page.eval_on_selector_all("#selDivision option", "a=>a.map(o=>({v:o.value,t:o.textContent}))")
    await page.select_option("#selDivision", next(o for o in dv if divname in o["t"])["v"])
    await page.wait_for_timeout(700)
    lv = await page.eval_on_selector_all("#selLevel option", "a=>a.map(o=>({v:o.value,t:o.textContent}))")
    hit = [o for o in lv if o["t"].startswith(part + "kg")] or [o for o in lv if part in o["t"]]
    await page.select_option("#selLevel", hit[0]["v"])
    await page.wait_for_timeout(pause)


async def grab_all(base, tag):
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        page = await ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
        await page.route("**://judo.sportsdiary.co.kr/**", lambda r: r.abort())
        await page.goto(base, wait_until="networkidle")
        await page.click('.tabbtn[data-tab="bracket"]')
        await page.wait_for_timeout(1200)
        out = {}
        for gid, div, parts in CASES:
            for part in parts:
                await switch(page, gid, div, part)
                out[f"{gid}/{div}/{part}"] = await page.evaluate(GRAB)
        print(tag, "errors:", errs[:4])
        await ctx.close()
        await b.close()
        return out


async def main():
    a, b = await asyncio.gather(grab_all(V20, "v20"), grab_all(V21, "v21"))
    keys = sorted(set(a) | set(b))
    diffs = 0
    for k in keys:
        if json.dumps(a.get(k), ensure_ascii=False, sort_keys=True) != json.dumps(b.get(k), ensure_ascii=False, sort_keys=True):
            diffs += 1
            print("DIFF", k)
            for field in ["info", "status", "cards", "secs", "badges", "cols"]:
                if json.dumps(a[k].get(field), ensure_ascii=False) != json.dumps(b[k].get(field), ensure_ascii=False):
                    print("  field", field)
                    print("   v20:", json.dumps(a[k].get(field), ensure_ascii=False)[:600])
                    print("   v21:", json.dumps(b[k].get(field), ensure_ascii=False)[:600])
    print(f"\n{len(keys)}개 체급 비교 · 불일치 {diffs}건")
    with open("/workspace/work/judo-predictor/scratch/v21_regress_result.json", "w") as f:
        json.dump({"v20": a, "v21": b, "diffs": diffs}, f, ensure_ascii=False, indent=1)


asyncio.run(main())
