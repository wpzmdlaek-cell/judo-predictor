# -*- coding: utf-8 -*-
"""v20 UI 검증 — 로컬 정적 서버에서 대진표(시합 전 예상 메달) 표시·콘솔 에러 확인.
  python3 scripts/ui_check_v20.py           # 로컬
  python3 scripts/ui_check_v20.py --live    # 라이브
"""
import asyncio, functools, http.server, os, socketserver, sys, threading
from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8798
LIVE = "https://wpzmdlaek-cell.github.io/judo-predictor/"
SHOT = "/workspace/downloads"


def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
    handler.log_message = lambda *a, **k: None
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def pick(page, sel, label_part):
    opts = await page.evaluate("(s)=>[...document.querySelectorAll(s+' option')].map(o=>[o.value,o.textContent])", sel)
    hit = [v for v, t in opts if label_part in t]
    if not hit:
        print(f"  ! {sel} 에 '{label_part}' 없음:", [t for _, t in opts][:10])
        return False
    await page.select_option(sel, hit[0])
    await page.wait_for_timeout(1800)
    return True


async def medals(page, sel):
    return await page.evaluate("""(s)=>[...document.querySelectorAll(s+' .medal-chip')]
        .map(c=>{const n=c.querySelector('.nm'); const t=c.querySelector('.tm');
                 const h=c.querySelector('.hit'), m=c.querySelector('.miss');
                 return (n?n.textContent:'')+(t&&t.textContent?' ('+t.textContent+')':'')
                        +(h?' [적중]':'')+(m?' [빗나감]':'');})""", sel)


async def main():
    live = "--live" in sys.argv
    srv = None if live else serve()
    base = LIVE if live else f"http://127.0.0.1:{PORT}/index.html"
    tag = "live" if live else "local"
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={"width": 390, "height": 844},
                                  device_scale_factor=2, is_mobile=True, has_touch=True)
        page = await ctx.new_page()
        errs = []
        page.on("console", lambda m: errs.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(800)
        print("버전:", (await page.inner_text("#appVer")).strip())
        await page.click(".tabbar .tabbtn[data-tab='bracket']")
        await page.wait_for_timeout(1500)
        await pick(page, "#selTournament", "제주컵")
        ok = await pick(page, "#selDivision", "남자중학부")
        print("종별 선택:", ok)
        for lv in ("-55kg", "-73kg"):
            if not await pick(page, "#selLevel", lv):
                continue
            await page.wait_for_timeout(2500)
            pre = await medals(page, "#medalRowPre")
            act = await medals(page, "#medalRowActual")
            basis = (await page.inner_text("#medalActualBasis")).strip()
            print(f"[{lv}] 시합 전 예상:", " | ".join(pre))
            print(f"[{lv}] 확정:", " | ".join(act), "·", basis)
            el = await page.query_selector("#medalSecPre")
            if el:
                await el.screenshot(path=f"{SHOT}/judo_v20_{tag}_{lv.replace('+','p').replace('-','')}.png")
        # 가로 넘침
        geo = await page.evaluate("({dw:document.documentElement.scrollWidth, ww:window.innerWidth})")
        print("가로 오버플로:", geo["dw"] - geo["ww"])
        print("콘솔 에러:", len(errs))
        for e in errs[:8]:
            print("  err", e)
        await page.screenshot(path=f"{SHOT}/judo_v20_{tag}_bracket.png", full_page=False)
        await b.close()
    if srv:
        srv.shutdown()


asyncio.run(main())
