# -*- coding: utf-8 -*-
"""v22 라이브 검증 — https://wpzmdlaek-cell.github.io/judo-predictor/ (390×844)
 1) 버전 v22
 2) 제주컵 529 남자중학부 -81kg 32강: 105 황제율 vs 107 조영환 / 109 이상엽 vs 111 최희찬 → '전산망 확정'
 3) -73kg 32강 '자리표시자 vs 최윤' → '부전 진출' 유지
 4) 콘솔/페이지 에러 0 · 스크린샷 downloads/judo_v22_bye_fix.png

사용: python3 scripts/v22_live_check.py
"""
import asyncio
import os
import sys

from playwright.async_api import async_playwright

LIVE = 'https://wpzmdlaek-cell.github.io/judo-predictor/'
SHOT = '/workspace/downloads/judo_v22_bye_fix.png'


async def main():
    fails = []
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        ctx = await b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = await ctx.new_page()
        errs = []
        page.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)))
        page.on('console', lambda m: errs.append('console: ' + m.text) if m.type == 'error' else None)
        await page.goto(LIVE, wait_until='networkidle')
        await page.wait_for_timeout(900)
        ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
        print('라이브 버전:', ver)
        if ver.strip() != 'v22':
            fails.append(f'라이브 버전이 v22가 아님({ver})')

        await page.click('.tabbtn[data-tab="bracket"]')
        await page.wait_for_timeout(1500)
        await page.select_option('#selTournament', '529')
        await page.wait_for_timeout(900)
        dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
        await page.select_option('#selDivision', next(o for o in dv if '남자중학부' in o['t'])['v'])
        await page.wait_for_timeout(1000)

        async def pick(part):
            lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            o = next(x for x in lv if x['t'].startswith(part + 'kg'))
            await page.select_option('#selLevel', o['v'])
            await page.wait_for_timeout(3200)      # 저장 데이터 + 백그라운드 전산망 동기화

        async def cols():
            return await page.evaluate("""() => Array.from(document.querySelectorAll('#bracket .round-col')).map((c) => ({
                head: (c.querySelector('.round-head')?.innerText || '').replace(/\\s+/g,' ').trim(),
                cards: Array.from(c.querySelectorAll('.match')).map((m) => ({
                  txt: m.innerText.replace(/\\s+/g,' ').trim(),
                  badge: (m.querySelector('.pred')?.innerText || '').trim(),
                  done: m.classList.contains('done')}))}))""")

        await pick('-81')
        c81 = await cols()
        print('\n[529 남중 -81kg] 32강 머리:', c81[1]['head'])
        for c in c81[1]['cards']:
            if '황제율' in c['txt'] or '이상엽' in c['txt']:
                print('  카드:', c['txt'], '| 배지:', c['badge'], '| done:', c['done'])
        if not any('황제율' in c['txt'] and '조영환' in c['txt'] and c['badge'] == '전산망 확정' for c in c81[1]['cards']):
            fails.append('라이브 -81kg 32강 황제율 vs 조영환 이 전산망 확정이 아님')
        if not any('이상엽' in c['txt'] and '최희찬' in c['txt'] and c['badge'] == '전산망 확정' for c in c81[1]['cards']):
            fails.append('라이브 -81kg 32강 이상엽 vs 최희찬 이 전산망 확정이 아님')

        # 32강 열을 화면에 두고 스크린샷
        await page.evaluate("""() => { const e = document.querySelectorAll('#bracket .round-col')[1];
            if (e) e.scrollIntoView({inline:'start', block:'start'}); }""")
        await page.wait_for_timeout(600)
        os.makedirs(os.path.dirname(SHOT), exist_ok=True)
        await page.screenshot(path=SHOT)
        print('스크린샷:', SHOT)

        await pick('-73')
        c73 = await cols()
        print('\n[529 남중 -73kg] 32강 머리:', c73[1]['head'])
        ph = [c for c in c73[1]['cards'] if '최윤' in c['txt']]
        for c in ph:
            print('  카드:', c['txt'], '| 배지:', c['badge'])
        if not ph or ph[0]['badge'] != '부전 진출':
            fails.append('라이브 -73kg 32강 자리표시자 부전 카드가 부전 진출이 아님')

        bad_err = [e for e in errs if 'favicon' not in e.lower()]
        print('\n콘솔/페이지 에러:', len(bad_err))
        for e in bad_err[:8]:
            print('  ', e)
        if bad_err:
            fails.append(f'콘솔 에러 {len(bad_err)}건')
        await b.close()
    print('\n결과:', '전체 통과' if not fails else '실패 — ' + '; '.join(fails))
    sys.exit(0 if not fails else 1)


if __name__ == '__main__':
    asyncio.run(main())
