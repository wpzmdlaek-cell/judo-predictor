# -*- coding: utf-8 -*-
"""v20 라이브 검증 — GitHub Pages에서 390×844로 열어
   제주컵 남중 -55kg / 남중 -73kg 시합 전 예상 메달리스트·적중 수 캡처.
"""
import asyncio
from playwright.async_api import async_playwright

LIVE = "https://wpzmdlaek-cell.github.io/judo-predictor/"
SHOT = "/workspace/downloads"


async def pick(page, sel, part):
    opts = await page.evaluate("(s)=>[...document.querySelectorAll(s+' option')].map(o=>[o.value,o.textContent])", sel)
    hit = [v for v, t in opts if part in t]
    if not hit:
        print(f"! {sel} '{part}' 없음")
        return False
    await page.select_option(sel, hit[0])
    await page.wait_for_timeout(2500)
    return True


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844},
                                  device_scale_factor=2, is_mobile=True, has_touch=True)
        page = await ctx.new_page()
        errs = []
        page.on("console", lambda m: errs.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        await page.goto(LIVE, wait_until="networkidle")
        await page.wait_for_timeout(1200)
        print("버전:", (await page.inner_text("#appVer")).strip())
        print("SW 캐시:", await page.evaluate(
            "navigator.serviceWorker.getRegistration().then(r=>r?r.active.scriptURL:'none')"))
        await page.click(".tabbar .tabbtn[data-tab='bracket']")
        await page.wait_for_timeout(1500)
        await pick(page, "#selTournament", "제주컵")
        await pick(page, "#selDivision", "남자중학부")
        for lv, fname in (("-55kg", "judo_v20_55kg.png"), ("-73kg", "judo_v20_73kg.png")):
            if not await pick(page, "#selLevel", lv):
                continue
            await page.wait_for_timeout(3000)
            pre = await page.evaluate("""[...document.querySelectorAll('#medalRowPre .medal-chip')]
                .map(c=>c.innerText.replace(/\\n/g,' ').trim())""")
            act = await page.evaluate("""[...document.querySelectorAll('#medalRowActual .medal-chip')]
                .map(c=>c.innerText.replace(/\\n/g,' ').trim())""")
            basis = (await page.inner_text("#medalActualBasis")).strip()
            print(f"[{lv}] 시합 전 예상:", " | ".join(pre))
            print(f"[{lv}] 확정:", " | ".join(act), "·", basis)
            sec = await page.query_selector("#medalSecPre")
            await sec.screenshot(path=f"{SHOT}/{fname}")
            # 대진표 전체도 한 장
            await page.screenshot(path=f"{SHOT}/judo_v20_live_{lv.replace('-','')}_full.png")
        geo = await page.evaluate("({dw:document.documentElement.scrollWidth, ww:window.innerWidth})")
        print("가로 오버플로:", geo["dw"] - geo["ww"])
        print("콘솔 에러:", len(errs))
        for e in errs[:6]:
            print("  ", e)
        await b.close()


asyncio.run(main())
