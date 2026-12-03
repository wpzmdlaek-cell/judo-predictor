# -*- coding: utf-8 -*-
"""v21 체급 전환 검증 (로컬)
 1) 끝난 체급(-55kg)  : 전산망 API 0건 · 배지 '이미 끝난 체급 · 저장 데이터' · 전환 시간
 2) 진행 중(-66kg)     : 자동 동기화 5건 1회 · 60초 안 재방문은 0건
 3) 수동 ⟳ (끝난 체급) : 강제로 5건 조회
 4) 콘솔 에러 0 · 가로 넘침 0 · 스크린샷
사용: python3 scratch/v21_local_check.py [--live]
"""
import asyncio, sys, json
from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8765/index.html"
LIVE = "--live" in sys.argv
for a in sys.argv[1:]:
    if a.startswith("http"):
        BASE = a

INSTR = r"""
() => {
  window.__api = [];
  const of = window.fetch;
  window.fetch = function (u, o) {
    const url = typeof u === 'string' ? u : (u && u.url) || '';
    if (url.indexOf('sportsdiary') >= 0) window.__api.push(url.split('/ajax/')[1] || url);
    return of.call(this, u, o);
  };
  window.__mark = () => { window.__api.length = 0; };
  window.__badge = () => {
    const b = document.getElementById('liveSyncBadge');
    return b ? b.innerText.trim() : '(없음)';
  };
  window.__pickLevel = (part) => {
    const sel = document.querySelector('#selLevel');
    const o = Array.from(sel.options).find((x) => x.textContent.startsWith(part + 'kg'));
    if (!o) return null;
    sel.value = o.value;
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    return o.textContent;
  };
}
"""


async def open_case(page, gid, div, part, wait=3000):
    await page.select_option("#selTournament", gid)
    await page.wait_for_timeout(700)
    dv = await page.eval_on_selector_all("#selDivision option", "a=>a.map(o=>({v:o.value,t:o.textContent}))")
    await page.select_option("#selDivision", next(o for o in dv if div in o["t"])["v"])
    await page.wait_for_timeout(900)
    await page.evaluate("() => window.__mark()")
    name = await page.evaluate("(p) => window.__pickLevel(p)", part)
    await page.wait_for_timeout(wait)
    return name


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
            await page.route("**://judo.sportsdiary.co.kr/**", lambda r: r.abort())
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(500)
        print("version:", await page.eval_on_selector("#appVer", "e=>e.textContent"))
        await page.evaluate(INSTR)
        await page.click('.tabbtn[data-tab="bracket"]')
        await page.wait_for_timeout(1200)

        # 1) 끝난 체급
        name = await open_case(page, "529", "남자중학부", "-55")
        await page.evaluate("() => window.__mark()")
        t0 = await page.evaluate("() => performance.now()")
        await page.evaluate("() => window.__pickLevel('-45')")
        await page.wait_for_timeout(600)
        spin = await page.evaluate("() => { const b=document.getElementById('liveSyncBadge'); return b? b.className : ''; }")
        await page.wait_for_timeout(2000)
        api = await page.evaluate("() => window.__api.slice()")
        print(f"[끝난 체급 -45] {name} → API {len(api)}건 {api[:6]} · 배지 '{await page.evaluate('() => window.__badge()')}' · class={spin}")

        # 2) 진행 중 체급 (미진행 경기가 남은 -66)
        name = await open_case(page, "529", "남자중학부", "-66", wait=4000)
        api1 = await page.evaluate("() => window.__api.slice()")
        st = await page.inner_text("#levelStatus")
        print(f"[진행 중 -66] {name} → API {len(api1)}건 · 상태 '{st}' · 배지 '{await page.evaluate('() => window.__badge()')}'")

        # 색인을 다시 낡은 상태로 되돌린 뒤 60초 안 재방문 → 추가 요청 없음(신선도)
        await page.evaluate("""() => {
          const t = DATA.tIndex[state.gid], dv = t.divisions[state.divisionIdx];
          const m = dv.levels.find((l) => l.code === state.levelCode);
          m.completed = false; m.matches = 6;
        }""")
        await page.evaluate("() => window.__mark()")
        await page.evaluate("() => window.__pickLevel('-60')")
        await page.wait_for_timeout(2000)
        apiMid = await page.evaluate("() => window.__api.slice()")
        await page.evaluate("() => window.__mark()")
        await page.evaluate("() => window.__pickLevel('-66')")
        await page.wait_for_timeout(2500)
        api2 = await page.evaluate("() => window.__api.slice()")
        print(f"[-60 이동] API {len(apiMid)}건 / [재방문 -66(색인 낡음·60초 이내)] API {len(api2)}건 · 배지 '{await page.evaluate('() => window.__badge()')}'")

        # 3) 수동 ⟳ — 끝난 체급에서도 강제 조회
        await page.evaluate("() => window.__pickLevel('-55')")
        await page.wait_for_timeout(1500)
        await page.evaluate("() => window.__mark()")
        await page.click("#btnRefresh")
        await page.wait_for_timeout(6000)
        api3 = await page.evaluate("() => window.__api.slice()")
        toast = await page.evaluate("() => (document.getElementById('toast') || {}).innerText || ''")
        shown = await page.evaluate("() => { const t=document.getElementById('toast'); return !!(t && !t.classList.contains('hidden')); }")
        print(f"[수동 ⟳ -55] API {len(api3)}건 · 배지 '{await page.evaluate('() => window.__badge()')}' · 토스트 '{toast}' (보임={shown})")

        over = await page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
        print("가로 넘침:", over)
        print("errors:", errs[:6])
        await page.evaluate("() => window.scrollTo(0,0)")
        await page.wait_for_timeout(300)
        await page.screenshot(path="/workspace/downloads/judo_v21_local_switch.png")
        await ctx.close()
        await b.close()


asyncio.run(main())
