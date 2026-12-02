# -*- coding: utf-8 -*-
"""로컬 정적 서버(GitHub Pages와 같은 파일)로 앱 UI를 390×844에서 검증한다.

  python3 scripts/ui_check.py            # 로컬 검사 + 스크린샷
  python3 scripts/ui_check.py --live     # 라이브 URL 검사
"""
import asyncio, functools, http.server, os, socketserver, sys, threading, json
from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8793
LIVE = "https://wpzmdlaek-cell.github.io/judo-predictor/"


def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
    handler.log_message = lambda *a, **k: None
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def pick(page, side, query, must):
    await page.click(f"#pick{side}")
    await page.wait_for_selector("#pickerOverlay:not(.hidden)")
    await page.fill("#pickerInput", query)
    await page.wait_for_timeout(350)
    rows = page.locator("#pickerResults .pk")
    n = await rows.count()
    for i in range(n):
        txt = (await rows.nth(i).inner_text()).replace("\n", " ")
        if must in txt:
            await rows.nth(i).click()
            await page.wait_for_timeout(700)
            return txt
    raise RuntimeError(f"{query}/{must} 없음. 후보: " + " | ".join(
        [(await rows.nth(i).inner_text()).replace("\n", " ") for i in range(n)]))


async def main():
    live = "--live" in sys.argv
    srv = None if live else serve()
    base = LIVE if live else f"http://127.0.0.1:{PORT}/index.html"
    out = []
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
        out.append(("동기화", (await page.inner_text("#syncline")).strip()))

        # 1) 이유찬(도개중) vs 백대겸
        a = await pick(page, "A", "이유찬", "도개중학교")
        bb = await pick(page, "B", "백대겸", "삼정중학교")
        await page.wait_for_timeout(1500)
        pctA = await page.inner_text("#pctA")
        pctB = await page.inner_text("#pctB")
        verdict = (await page.inner_text("#verdictLine")).strip()
        sub = (await page.inner_text("#verdictSub")).strip()
        bd = (await page.inner_text("#breakdown")).replace("\n", " | ")
        out.append(("A 선택", a))
        out.append(("B 선택", bb))
        out.append(("승률", f"A {pctA} / B {pctB}"))
        out.append(("판정", verdict))
        out.append(("부제", sub))
        out.append(("산출근거", bd[:900]))
        tech = (await page.inner_text("#techCols")).replace("\n", " | ")
        out.append(("기술 득실점", tech[:500]))
        recA = (await page.inner_text("#recentA")).replace("\n", " | ")
        recB = (await page.inner_text("#recentB")).replace("\n", " | ")
        out.append(("최근성적 A", recA[:260]))
        out.append(("최근성적 B", recB[:260]))
        await page.screenshot(path="/workspace/downloads/judo_v3_fixed_check.png", full_page=False)
        await page.screenshot(path="/workspace/downloads/judo_v3_fixed_full.png", full_page=True)

        # 2) 최우주(물금동아중) vs 이유찬 — 기술 기록 표시 확인
        await pick(page, "A", "최우주", "물금동아중학교")
        await pick(page, "B", "이유찬", "도개중학교")
        await page.wait_for_timeout(1500)
        out.append(("최우주 vs 이유찬", f"{await page.inner_text('#pctA')} / {await page.inner_text('#pctB')} · {(await page.inner_text('#verdictLine')).strip()}"))
        out.append(("최우주 기술", (await page.inner_text("#techCols")).replace("\n", " | ")[:400]))
        out.append(("최우주 최근성적", (await page.inner_text("#recentA")).replace("\n", " | ")[:260]))
        await page.screenshot(path="/workspace/downloads/judo_v3_choiwoojoo.png", full_page=True)

        # 3) 대진표 탭
        await page.click('.tabbtn[data-tab="bracket"]')
        await page.wait_for_timeout(2500)
        out.append(("대진표", (await page.inner_text("#levelInfo")).replace("\n", " ") + " / 카드 " +
                    str(await page.locator(".match").count())))
        out.append(("메달", (await page.inner_text("#medalRow")).replace("\n", " ")[:200]))
        await page.screenshot(path="/workspace/downloads/judo_v3_bracket.png", full_page=False)

        # 4) 선수 DB 탭
        await page.click('.tabbtn[data-tab="db"]')
        await page.wait_for_timeout(700)
        out.append(("DB 목록", str(await page.locator(".p-row").count()) + "행"))
        await page.screenshot(path="/workspace/downloads/judo_v3_db.png", full_page=False)

        out.append(("콘솔 에러", f"{len(errs)}건 " + ("; ".join(errs[:5]) if errs else "")))
        await b.close()
    if srv:
        srv.shutdown()
    for k, v in out:
        print(f"[{k}] {v}")
    print("\n에러 " + ("없음" if not errs else "있음"))
    return 0 if not errs else 1


sys.exit(asyncio.run(main()))
