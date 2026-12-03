# -*- coding: utf-8 -*-
"""v25 라이브 검증 — https://wpzmdlaek-cell.github.io/judo-predictor/ (390×844).

 1) 라이브 버전 v25 · sw.js 캐시 judo-predictor-v25 · DOM에 datalist/input[list] 0개
 2) 🏅 우리 팀(529 제주컵 '도개'): 커스텀 다크 드롭다운 → '도개중학교 (21명)' 클릭 →
    목록 hidden+비움+blur, 21명 + 각 줄 4강확률 → downloads/judo_v25_school_dropdown.png · judo_v25_school_selected.png
 3) 🥋 내 선수: '박' → '박준현 (도개중학교 · 110번)' 클릭 → 목록 완전 닫힘 → downloads/judo_v25_support_*.png
 4) 이름이 바뀌는 제목: 끝난 대회=최종 성적, 남은 경기가 있으면=메달 예측
 5) 콘솔/페이지 에러 0 · 가로 오버플로 0px

사용: python3 scripts/v25_live_check.py [--url ...]
"""
import argparse
import asyncio
import os
import re
import sys
import time

from playwright.async_api import async_playwright

URL = 'https://wpzmdlaek-cell.github.io/judo-predictor/'
SHOT_SCHOOL_OPEN = '/workspace/downloads/judo_v25_school_dropdown.png'
SHOT_SCHOOL_DONE = '/workspace/downloads/judo_v25_school_selected.png'
SHOT_SUP_OPEN = '/workspace/downloads/judo_v25_support_dropdown.png'
SHOT_SUP_DONE = '/workspace/downloads/judo_v25_support_selected.png'


async def wait_rows(page, n=21, timeout=35000):
    end = time.time() + timeout / 1000
    while time.time() < end:
        c = await page.evaluate("() => document.querySelectorAll('.school-row').length")
        if c >= n:
            return c
        await page.wait_for_timeout(300)
    return await page.evaluate("() => document.querySelectorAll('.school-row').length")


async def menu_state(page, menu='#schoolMenu'):
    return await page.evaluate("""(sel) => { const m = document.querySelector(sel);
        const items = Array.from(m.querySelectorAll('.combo-item'));
        return { hidden: m.classList.contains('hidden'), empty: m.innerHTML.trim() === '',
                 count: items.length, texts: items.map((b) => b.innerText.replace(/\\s+/g, ' ').trim()) }; }""", menu)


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
            await page.wait_for_timeout(1500)
            ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
            print('라이브 버전:', ver)
            if ver.strip() != 'v25':
                fails.append(f'라이브 버전이 v25이 아님({ver})')
            sw = await page.evaluate("async () => (await (await fetch('./sw.js?t=' + Date.now())).text()).match(/judo-predictor-v\\d+/)[0]")
            print('sw 캐시:', sw)
            if sw != 'judo-predictor-v25':
                fails.append(f'sw 캐시가 v25가 아님({sw})')
            nat = await page.evaluate("""() => ({ datalists: document.querySelectorAll('datalist').length,
                listAttr: document.querySelectorAll('input[list]').length })""")
            print('datalist:', nat)
            if any(nat.values()):
                fails.append(f'datalist 잔여({nat})')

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

            # ---------- 1) 학교 드롭다운 ----------
            await page.click('#schoolInput')
            for _ in range(40):
                hint = await page.eval_on_selector('#schoolHint', 'e=>e.textContent')
                if '개 학교' in hint:
                    break
                await page.wait_for_timeout(300)
            print('\n힌트:', hint)
            await page.fill('#schoolInput', '도개')
            await page.wait_for_timeout(500)
            ms1 = await menu_state(page)
            print('"도개" 목록:', ms1['texts'])
            hit = next((i for i, t in enumerate(ms1['texts']) if t.startswith('도개중학교')), None)
            if hit is None or '21명' not in ms1['texts'][hit]:
                fails.append(f'"도개" 후보에 도개중학교 (21명)이 없음({ms1["texts"]})')
            os.makedirs(os.path.dirname(SHOT_SCHOOL_OPEN), exist_ok=True)
            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(300)
            await page.screenshot(path=SHOT_SCHOOL_OPEN)
            print('스크린샷:', SHOT_SCHOOL_OPEN)

            if hit is not None:
                await page.click('#schoolMenu .combo-item:nth-child(%d)' % (hit + 1))
                await page.wait_for_timeout(600)
            ms2 = await menu_state(page)
            after = await page.evaluate("""() => ({ val: document.querySelector('#schoolInput').value,
                aria: document.querySelector('#schoolInput').getAttribute('aria-expanded'),
                focused: document.activeElement === document.querySelector('#schoolInput') })""")
            print('선택 후:', {k: ms2[k] for k in ('hidden', 'empty', 'count')}, after)
            if not (ms2['hidden'] and ms2['empty']) or after['focused'] or after['val'] != '도개중학교':
                fails.append(f'선택 후 목록/입력 상태 이상({ms2} {after})')

            n = await wait_rows(page, 21, 35000)
            print('도개중학교 줄:', n)
            if n != 21:
                fails.append(f'도개중학교 선수가 21명이 아님({n})')
            title = await page.eval_on_selector('#schoolTitle', 'e=>e.textContent')
            print('제목:', title)
            if '우리 팀' not in title:
                fails.append(f'제목이 우리 팀…이 아님({title})')
            semi = await page.evaluate("""() => Array.from(document.querySelectorAll('.school-row')).map((r) => ({
                nm: (r.querySelector('.sl-nm')?.innerText || '').trim(),
                semi: (r.querySelector('.sl-semi')?.innerText || '').replace(/\\s+/g, ' ').trim()}))""")
            for r in semi[:5]:
                print(f"  - {r['nm']:<5} | {r['semi']}")
            missing = [r['nm'] for r in semi if not r['semi']]
            if missing:
                fails.append(f'4강확률 없는 줄 {len(missing)}개')
            pack = next((r for r in semi if r['nm'] == '박준현'), None)
            if not pack or '100%' not in pack['semi']:
                fails.append(f'박준현 4강확률 100% 아님({pack})')
            pcts = [int(m.group(1)) for r in semi for m in [re.search(r'(\d+)%', r['semi'])] if m]
            if not any(0 < v < 100 for v in pcts):
                fails.append('중간 확률 줄이 없음')
            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_SCHOOL_DONE)
            print('스크린샷:', SHOT_SCHOOL_DONE)

            # 제목 동적 확인 — 남은 경기를 하나 넣으면 메달 예측, 빼면 원래대로
            await page.evaluate("""() => { const lv = SCHOOL.levels[0].level; lv.matches = lv.matches || [];
                lv.matches.push({ round: 1, matchIndex: 0, left: { idx: '1', name: 'A' },
                    right: { idx: '2', name: 'B' }, winner: null }); renderSchool(); }""")
            await page.wait_for_timeout(400)
            t2 = await page.eval_on_selector('#schoolTitle', 'e=>e.textContent')
            print('진행 중으로 바꾼 제목:', t2)
            if '메달 예측' not in t2:
                fails.append(f'진행 중 제목이 메달 예측이 아님({t2})')
            await page.evaluate("""() => { const lv = SCHOOL.levels[0].level;
                lv.matches = lv.matches.filter((m) => String(m.left && m.left.name) !== 'A'); renderSchool(); }""")
            await page.wait_for_timeout(300)

            # ---------- 2) 내 선수 드롭다운 ----------
            await page.click('#supInput')
            await page.wait_for_timeout(400)
            await page.fill('#supInput', '박')
            await page.wait_for_timeout(500)
            ms4 = await menu_state(page, '#supMenu')
            print('\n"박" 목록:', ms4['texts'][:4])
            jh = next((i for i, t in enumerate(ms4['texts']) if t.startswith('박준현')), None)
            if jh is None or '도개중학교' not in ms4['texts'][jh] or '110번' not in ms4['texts'][jh]:
                fails.append(f'박준현 (도개중학교 · 110번) 후보 없음({ms4["texts"][:4]})')
            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(300)
            await page.click('#supInput')
            await page.fill('#supInput', '박')
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_SUP_OPEN)
            print('스크린샷:', SHOT_SUP_OPEN)
            if jh is not None:
                await page.click('#supMenu .combo-item:nth-child(%d)' % (jh + 1))
                await page.wait_for_timeout(800)
            ms5 = await menu_state(page, '#supMenu')
            sup = await page.evaluate("""() => ({ val: document.querySelector('#supInput').value,
                focused: document.activeElement === document.querySelector('#supInput'),
                who: document.querySelector('#supBody .sup-who b')?.innerText || '' })""")
            print('선택 후:', {k: ms5[k] for k in ('hidden', 'empty')}, sup)
            if not (ms5['hidden'] and ms5['empty']) or sup['focused'] or '박준현' not in sup['who']:
                fails.append(f'선수 선택 후 상태 이상({ms5} {sup})')
            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_SUP_DONE)
            print('스크린샷:', SHOT_SUP_DONE)

            ov = await page.evaluate('() => document.documentElement.scrollWidth - window.innerWidth')
            print('\n가로 오버플로:', ov, 'px')
            if ov > 0:
                fails.append(f'가로 오버플로 {ov}px')
            bad_err = [e for e in errs if 'favicon' not in e.lower()]
            print('콘솔/페이지 에러:', len(bad_err))
            for e in bad_err[:8]:
                print('  ', e)
            if bad_err:
                fails.append(f'콘솔 에러 {len(bad_err)}건')
            await b.close()
    except Exception as e:
        fails.append(f'예외: {e}')
    print('\n결과:', '전체 통과' if not fails else '실패 — ' + '; '.join(fails))
    sys.exit(0 if not fails else 1)


if __name__ == '__main__':
    asyncio.run(main())
