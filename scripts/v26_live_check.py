# -*- coding: utf-8 -*-
"""v26 라이브 검증 — https://wpzmdlaek-cell.github.io/judo-predictor/ (390×844).

 1) 라이브 버전 v26 · sw.js 캐시 judo-predictor-v26
 2) 🏆 우리 팀(529 제주컵 '도개'): '도개중학교' 선택 → 21명
 3) 상단 체급 변경(change) → 팀 입력창·결과 비워짐 + 바꾼 체급 메달리스트·대진표 표시
    → downloads/judo_v26_clear_on_level.png
 4) 예외: 우리 팀 선수 줄 클릭(내부 체급 이동) → 검색어·결과 유지
 5) 콘솔/페이지 에러 0 · 가로 오버플로 0px

사용: LD_LIBRARY_PATH=… python3 scripts/v26_live_check.py [--url ...]
"""
import argparse
import asyncio
import os
import sys
import time

from playwright.async_api import async_playwright

URL = 'https://wpzmdlaek-cell.github.io/judo-predictor/'
SHOT = '/workspace/downloads/judo_v26_clear_on_level.png'


async def wait_rows(page, n=21, timeout=35000):
    end = time.time() + timeout / 1000
    while time.time() < end:
        c = await page.evaluate("() => document.querySelectorAll('.school-row').length")
        if c >= n:
            return c
        await page.wait_for_timeout(300)
    return await page.evaluate("() => document.querySelectorAll('.school-row').length")


async def school_state(page):
    return await page.evaluate("""() => ({
        val: document.querySelector('#schoolInput').value,
        rows: document.querySelectorAll('.school-row').length,
        note: (document.querySelector('#schoolBody')?.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 90),
        clearHidden: document.querySelector('#schoolClear').classList.contains('hidden'),
        menuHidden: document.querySelector('#schoolMenu').classList.contains('hidden')})""")


async def level_state(page):
    return await page.evaluate("""() => ({
        lv: document.querySelector('#selLevel').selectedOptions[0]?.textContent || '',
        dv: document.querySelector('#selDivision').selectedOptions[0]?.textContent || '',
        bracketHidden: document.querySelector('#bracketBody').classList.contains('hidden'),
        medalPre: document.querySelectorAll('#medalRowPre .medal-chip').length,
        medalActual: document.querySelectorAll('#medalRowActual .medal-chip').length,
        cards: document.querySelectorAll('#bracketScroll .match').length})""")


async def pick_school(page):
    await page.click('#schoolInput')
    for _ in range(40):
        hint = await page.eval_on_selector('#schoolHint', 'e=>e.textContent')
        if '개 학교' in hint:
            break
        await page.wait_for_timeout(300)
    await page.fill('#schoolInput', '도개')
    await page.wait_for_timeout(500)
    texts = await page.evaluate("""() => Array.from(document.querySelectorAll('#schoolMenu .combo-item'))
        .map((b) => b.innerText.replace(/\\s+/g, ' ').trim())""")
    hit = next((i for i, t in enumerate(texts) if t.startswith('도개중학교')), None)
    if hit is None:
        return None, texts
    await page.click('#schoolMenu .combo-item:nth-child(%d)' % (hit + 1))
    await page.wait_for_timeout(700)
    return hit, texts


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default=URL)
    args = ap.parse_args()
    url = args.url + ('&' if '?' in args.url else '?') + 't=' + str(int(time.time()))
    fails = []
    try:
        async with async_playwright() as pw:
            b = await pw.chromium.launch()
            ctx = await b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2,
                                      is_mobile=True, has_touch=True)
            page = await ctx.new_page()
            errs = []
            page.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)))
            page.on('console', lambda m: errs.append('console: ' + m.text) if m.type == 'error' else None)
            await page.goto(url, wait_until='networkidle')
            await page.wait_for_timeout(1600)
            ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
            print('라이브 버전:', ver)
            if ver.strip() != 'v26':
                fails.append(f'라이브 버전이 v26이 아님({ver})')
            sw = await page.evaluate("async () => (await (await fetch('./sw.js?t=' + Date.now())).text()).match(/judo-predictor-v\\d+/)[0]")
            print('sw 캐시:', sw)
            if sw != 'judo-predictor-v26':
                fails.append(f'sw 캐시가 v26이 아님({sw})')

            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1500)
            await page.select_option('#selTournament', '529')
            await page.wait_for_timeout(1200)
            dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selDivision', next(o for o in dv if '남자중학부' in o['t'])['v'])
            await page.wait_for_timeout(1000)
            lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selLevel', next(o for o in lv if o['t'].startswith('-55kg'))['v'])
            await page.wait_for_timeout(3000)

            # ---------- 1) 팀 검색 ----------
            print('\n[1] 우리 팀 검색')
            hit, texts = await pick_school(page)
            print('  후보:', texts[:3], '| 선택:', hit)
            if hit is None:
                fails.append(f'도개중학교 후보가 없음({texts[:4]})')
            n = await wait_rows(page, 21, 35000)
            st0 = await school_state(page)
            print('  검색 후:', st0['val'], '| 줄', n)
            if n != 21 or st0['val'] != '도개중학교':
                fails.append(f'검색 결과가 21명/도개중학교가 아님({n}, {st0["val"]})')

            # ---------- 2) 예외: 선수 줄 클릭 → 목록 유지 ----------
            print('\n[2] 예외 — 선수 줄 클릭(내부 체급 이동)')
            before = (await level_state(page))['lv']
            await page.click('.school-row:nth-of-type(4)')
            await page.wait_for_timeout(2600)
            lsa = await level_state(page)
            st1 = await school_state(page)
            print('  체급:', before, '→', lsa['lv'], '| 검색어:', st1['val'], '| 줄', st1['rows'])
            if st1['val'] != '도개중학교' or st1['rows'] < 1:
                fails.append(f'선수 줄 클릭인데 팀 검색이 초기화됨({st1["val"]}, {st1["rows"]})')

            # ---------- 3) 상단 체급 변경 → 초기화 ----------
            print('\n[3] 상단 체급 변경 → 자동 초기화')
            await page.select_option('#selLevel', next(o for o in lv if o['t'].startswith('-55kg'))['v'])
            await page.wait_for_timeout(2200)
            hit, _ = await pick_school(page)
            n = await wait_rows(page, 21, 35000)
            print('  (55kg 재검색) 줄:', n)
            if n != 21:
                fails.append(f'재검색 결과가 21명이 아님({n})')
            other = next(o for o in lv if not o['t'].startswith('-55kg') and 'kg' in o['t'])
            await page.select_option('#selLevel', other['v'])
            await page.wait_for_timeout(2800)
            st2 = await school_state(page)
            lv2 = await level_state(page)
            print('  바꾼 체급:', lv2['lv'])
            print('  팀 상태:', st2)
            print('  대진표:', {k: lv2[k] for k in ('bracketHidden', 'medalPre', 'medalActual', 'cards')})
            if st2['val'] or st2['rows']:
                fails.append(f'체급 변경 후 팀 검색이 남아 있음({st2})')
            if not st2['clearHidden']:
                fails.append('체급 변경 후 ✕ 버튼이 남아 있음')
            if not st2['menuHidden']:
                fails.append('체급 변경 후 후보 목록이 열려 있음')
            if '이름을 넣' not in st2['note']:
                fails.append(f'초기화 안내 문구가 아님({st2["note"]})')
            if lv2['bracketHidden'] or not (lv2['medalPre'] or lv2['medalActual']):
                fails.append(f'바꾼 체급의 메달·대진이 없음({lv2})')
            if other['t'].split(' ')[0] not in lv2['lv']:
                fails.append(f'체급이 실제로 바뀌지 않음({lv2["lv"]})')

            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 70); }""")
            await page.wait_for_timeout(400)
            os.makedirs(os.path.dirname(SHOT), exist_ok=True)
            await page.screenshot(path=SHOT)
            print('  스크린샷:', SHOT)

            ov = await page.evaluate('() => document.documentElement.scrollWidth - window.innerWidth')
            print('\n가로 오버플로:', ov, 'px')
            if ov > 0:
                fails.append(f'가로 오버플로 {ov}px')
            bad = [e for e in errs if 'favicon' not in e.lower()]
            print('콘솔/페이지 에러:', len(bad))
            for e in bad[:8]:
                print('  ', e)
            if bad:
                fails.append(f'콘솔 에러 {len(bad)}건')
            await b.close()
    except Exception as e:
        fails.append(f'예외: {e}')
    print('\n결과:', '전체 통과' if not fails else '실패 — ' + '; '.join(fails))
    sys.exit(0 if not fails else 1)


if __name__ == '__main__':
    asyncio.run(main())
