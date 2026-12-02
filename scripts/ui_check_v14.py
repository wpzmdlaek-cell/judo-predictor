# -*- coding: utf-8 -*-
"""v14 UI 검증 — 390×844 모바일에서
  1) 2024년(과거) 전국 엘리트 대회 입상이 흐림 없이 점수에 반영되는지
  2) 1:1·선수 상세에서 좌/우 기술 성향(배지·비율 바·기술별 좌우)이 보이는지
  3) 상대 공략법 카드에 좌우 전술이 나오는지

  python3 scripts/ui_check_v14.py            # 로컬 정적 서버
  python3 scripts/ui_check_v14.py --live     # 라이브 URL
"""
import asyncio, functools, http.server, os, socketserver, sys, threading
from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8794
LIVE = "https://wpzmdlaek-cell.github.io/judo-predictor/"
SHOT = "/workspace/downloads"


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
    await page.wait_for_timeout(400)
    rows = page.locator("#pickerResults .pk")
    n = await rows.count()
    for i in range(n):
        txt = (await rows.nth(i).inner_text()).replace("\n", " ")
        if must in txt:
            await rows.nth(i).click()
            await page.wait_for_timeout(900)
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
        await page.wait_for_timeout(900)
        out.append(("버전", (await page.inner_text("#appVer")).strip()))
        out.append(("동기화", (await page.inner_text("#syncline")).strip()))

        # 1) 이유찬(도개중) vs 김민수(동지중) — 2024 전국 엘리트 반영
        a = await pick(page, "A", "이유찬", "도개중학교")
        bb = await pick(page, "B", "김민수", "동지중학교")
        await page.wait_for_timeout(1800)
        out.append(("A", a))
        out.append(("B", bb))
        out.append(("승률", f"A {await page.inner_text('#pctA')} / B {await page.inner_text('#pctB')}"))
        out.append(("판정", (await page.inner_text("#verdictLine")).strip()))

        rec_b = (await page.inner_text("#recentB")).replace("\n", " | ")
        off_b = await page.locator("#recentB .rec-item.off").count()
        tag_b = await page.locator("#recentB .tag-off").count()
        out.append(("김민수 최근성적", rec_b[:320]))
        out.append(("김민수 흐림/미반영 배지", f"{off_b}건 / {tag_b}개"))
        r24 = await page.locator("#recentB .rec-item", has_text="2024 회장기").count()
        out.append(("2024 회장기 행", f"{r24}건"))
        # 점수 반영 여부를 문구로도 확인 (산출 근거 form 노트)
        form_note = await page.evaluate(
            "() => { const n = window.__lastPred; const c = n.comp.find(x=>x.key==='form'); return c ? c.note : ''; }")
        out.append(("입상 점수 노트", form_note))
        await page.locator("#recentB").scroll_into_view_if_needed()
        await page.wait_for_timeout(400)
        await page.screenshot(path=f"{SHOT}/judo_v14_2024_elite.png")

        # 2) 주특기 카드 — 좌/우 성향 요약 + 기술별 좌/우
        lr_vis = await page.locator("#lrSum").is_visible()
        lr_txt = (await page.inner_text("#lrSum")).replace("\n", " | ") if lr_vis else "(숨김)"
        out.append(("좌우 요약", lr_txt[:400]))
        bars = await page.locator("#lrSum .lr-bar").count()
        badges = await page.locator("#lrSum .lr-badge").count()
        out.append(("비율바/배지", f"{bars}개 / {badges}개"))
        tech = (await page.inner_text("#techCols")).replace("\n", " | ")
        out.append(("기술별 좌우", tech[:420]))
        await page.locator("#lrSum").scroll_into_view_if_needed()
        await page.wait_for_timeout(400)
        await page.screenshot(path=f"{SHOT}/judo_v14_lr_skills.png")
        await page.screenshot(path=f"{SHOT}/judo_v14_lr_skills_full.png", full_page=True)

        # 3) 상대 공략법 — 좌우 기술 전술
        tac = (await page.inner_text("#tacBody")).replace("\n", " | ")
        out.append(("공략법", tac[:700]))
        has_lr_block = await page.locator("#tacBody h4", has_text="좌우 기술 전술").count()
        out.append(("좌우 전술 블록", f"{has_lr_block}개"))
        await page.locator("#tacticsCard").scroll_into_view_if_needed()
        await page.wait_for_timeout(400)
        await page.screenshot(path=f"{SHOT}/judo_v14_tactics_lr.png")

        # 4) 선수 상세 — 좌/우 성향 카드
        await page.click('.tabbtn[data-tab="db"]')
        await page.wait_for_timeout(900)
        await page.fill("#dbSearch", "김민수")
        await page.wait_for_timeout(700)
        row = page.locator(".p-row", has_text="동지중학교").first
        await row.click()
        await page.wait_for_timeout(1200)
        detail = (await page.inner_text("#dbDetail")).replace("\n", " | ")
        out.append(("상세(김민수)", detail[:300]))
        has_lr_detail = await page.locator("#dbDetail .lr-detail").count()
        out.append(("상세 좌우 성향", f"{has_lr_detail}개"))
        out.append(("상세 기술 좌우", (await page.inner_text("#dbDetail .skill-bars")).replace("\n", " | ")[:300]))
        await page.locator("#dbDetail .lr-detail").scroll_into_view_if_needed()
        await page.wait_for_timeout(400)
        await page.screenshot(path=f"{SHOT}/judo_v14_player_detail_lr.png")

        out.append(("콘솔 에러", f"{len(errs)}건 " + ("; ".join(errs[:5]) if errs else "")))
        await b.close()
    if srv:
        srv.shutdown()
    for k, v in out:
        print(f"[{k}] {v}")
    print("\n에러 " + ("없음" if not errs else "있음"))
    return 0 if not errs else 1


sys.exit(asyncio.run(main()))
