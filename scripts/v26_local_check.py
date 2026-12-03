# -*- coding: utf-8 -*-
"""v26 로컬 화면 검증 — 상단 종별·체급을 바꾸면 '우리 팀' 검색·결과 자동 초기화 (390×844).

 1) 버전 v26
 2) 🏆 우리 팀: '도개' → '도개중학교' 선택 → 21명 결과 표시
 3) 상단 체급(select) 변경 → 팀 입력창 비워짐 + 결과 목록 사라짐 + 바꾼 체급 메달리스트·대진표 표시
    → downloads/judo_v26_clear_on_level.png
 4) 예외: 우리 팀 결과에서 선수 줄 클릭(openSchoolPlayer) → 검색어·결과 유지
 5) 상단 종별(select) 변경 → 역시 초기화
 6) 콘솔/페이지 에러 0 · 가로 오버플로 0px

사용: python3 scripts/v26_local_check.py [--port 8796]
"""
import argparse
import asyncio
import os
import subprocess
import sys
import time

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT = '/workspace/downloads/judo_v26_clear_on_level.png'


async def wait_rows(page, n=21, timeout=25000):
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
        medalLive: document.querySelectorAll('#medalRowLive .medal-chip').length,
        medalActual: document.querySelectorAll('#medalRowActual .medal-chip').length,
        cols: document.querySelectorAll('#bracketScroll .round-col').length,
        cards: document.querySelectorAll('#bracketScroll .match').length,
        status: (document.querySelector('#levelStatus')?.innerText || '').trim()})""")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8796)
    args = ap.parse_args()

    srv = subprocess.Popen([sys.executable, '-m', 'http.server', str(args.port), '--bind', '127.0.0.1'],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    url = f'http://127.0.0.1:{args.port}/index.html'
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
            await page.wait_for_timeout(1200)
            ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
            print('로컬 버전:', ver)
            if ver.strip() != 'v26':
                fails.append(f'버전이 v26이 아님({ver})')

            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1200)
            await page.select_option('#selTournament', '529')
            await page.wait_for_timeout(1000)
            dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selDivision', next(o for o in dv if '남자중학부' in o['t'])['v'])
            await page.wait_for_timeout(1000)
            lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selLevel', next(o for o in lv if o['t'].startswith('-55kg'))['v'])
            await page.wait_for_timeout(2600)

            # ---------- 1) 팀 검색 ----------
            print('\n[1] 우리 팀 검색 — 도개중학교')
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
            print('  후보:', texts[:3], '| 선택:', hit)
            if hit is None:
                fails.append(f'도개중학교 후보가 없음({texts[:4]})')
            else:
                await page.click('#schoolMenu .combo-item:nth-child(%d)' % (hit + 1))
                await page.wait_for_timeout(600)
            n = await wait_rows(page, 21, 25000)
            st0 = await school_state(page)
            print('  검색 후:', st0['val'], '| 줄', n, '| ✕ 숨김', st0['clearHidden'])
            if n != 21 or st0['val'] != '도개중학교':
                fails.append(f'검색 결과가 21명/도개중학교가 아님({n}, {st0["val"]})')
            if st0['clearHidden']:
                fails.append('검색 중인데 ✕ 버튼이 숨겨져 있음')

            # ---------- 2) 예외: 선수 줄 클릭(코드로 체급 이동) → 목록 유지 ----------
            print('\n[2] 예외 — 우리 팀 선수 줄 클릭(openSchoolPlayer)')
            before_lv = (await level_state(page))['lv']
            row_lv = await page.evaluate("""() => (document.querySelectorAll('.school-row .sl-lv')[3] || {}).innerText || ''""")
            await page.click('.school-row:nth-of-type(4)')
            await page.wait_for_timeout(2500)
            lsa = await level_state(page)
            st1 = await school_state(page)
            print('  클릭 전 체급:', before_lv, '| 줄 체급:', row_lv, '→ 이동 후 체급:', lsa['lv'])
            print('  검색어:', st1['val'], '| 줄', st1['rows'])
            if st1['val'] != '도개중학교' or st1['rows'] < 1:
                fails.append(f'선수 줄 클릭(내부 체급 이동)인데 팀 검색이 초기화됨({st1["val"]}, {st1["rows"]})')

            # 다시 전 체급 55kg·도개중 21명 상태로 되돌린다
            await page.select_option('#selLevel', next(o for o in lv if o['t'].startswith('-55kg'))['v'])
            await page.wait_for_timeout(2200)
            # 위 select_option은 실제 change → 초기화된다(이것도 요구 동작). 다시 검색해 둔다
            stx = await school_state(page)
            print('  (55kg로 되돌린 뒤 — change이므로 초기화 기대):', stx['val'], '| 줄', stx['rows'])
            if stx['val'] or stx['rows']:
                fails.append(f'체급 변경 후에도 팀 검색이 남아 있음({stx})')

            await page.click('#schoolInput')
            await page.fill('#schoolInput', '도개')
            await page.wait_for_timeout(500)
            texts = await page.evaluate("""() => Array.from(document.querySelectorAll('#schoolMenu .combo-item'))
                .map((b) => b.innerText.replace(/\\s+/g, ' ').trim())""")
            hit = next((i for i, t in enumerate(texts) if t.startswith('도개중학교')), None)
            if hit is not None:
                await page.click('#schoolMenu .combo-item:nth-child(%d)' % (hit + 1))
                await page.wait_for_timeout(600)
            n = await wait_rows(page, 21, 25000)
            print('  재검색 줄:', n)
            if n != 21:
                fails.append(f'재검색 결과가 21명이 아님({n})')

            # ---------- 3) 상단 체급 변경 → 자동 초기화 ----------
            print('\n[3] 상단 체급 변경 → 팀 검색·결과 자동 초기화')
            cur_lv_text = (await level_state(page))['lv']
            other = next(o for o in lv if not o['t'].startswith('-55kg') and 'kg' in o['t'])
            await page.select_option('#selLevel', other['v'])
            await page.wait_for_timeout(2600)
            st2 = await school_state(page)
            lv2 = await level_state(page)
            print('  바꾼 체급:', cur_lv_text, '→', lv2['lv'])
            print('  팀 상태:', st2)
            print('  대진표:', {k: lv2[k] for k in ('bracketHidden', 'medalPre', 'medalLive', 'medalActual', 'cards', 'status')})
            if st2['val']:
                fails.append(f'체급 변경 후 입력창이 비워지지 않음({st2["val"]})')
            if st2['rows']:
                fails.append(f'체급 변경 후 결과 줄이 남아 있음({st2["rows"]})')
            if not st2['clearHidden']:
                fails.append('체급 변경 후 ✕ 버튼이 남아 있음')
            if not st2['menuHidden']:
                fails.append('체급 변경 후 후보 목록이 열려 있음')
            if '이름을 넣' not in st2['note']:
                fails.append(f'초기화 안내 문구가 아님({st2["note"]})')
            if lv2['bracketHidden']:
                fails.append('바꾼 체급의 대진표가 숨겨져 있음')
            if not (lv2['medalPre'] or lv2['medalActual'] or lv2['medalLive']):
                fails.append('바꾼 체급의 메달리스트 카드가 없음')
            if other['t'].split(' ')[0] not in lv2['lv']:
                fails.append(f'체급이 실제로 바뀌지 않음({lv2["lv"]})')

            # 스크린샷 — 체급 변경 직후 화면(팀 카드가 비고 새 체급 메달·대진표)
            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 70); }""")
            await page.wait_for_timeout(400)
            os.makedirs(os.path.dirname(SHOT), exist_ok=True)
            await page.screenshot(path=SHOT)
            print('  스크린샷:', SHOT)

            # ---------- 4) 상단 종별 변경 → 자동 초기화 ----------
            print('\n[4] 상단 종별 변경 → 자동 초기화')
            await page.click('#schoolInput')
            await page.fill('#schoolInput', '도개')
            await page.wait_for_timeout(500)
            texts = await page.evaluate("""() => Array.from(document.querySelectorAll('#schoolMenu .combo-item'))
                .map((b) => b.innerText.replace(/\\s+/g, ' ').trim())""")
            hit = next((i for i, t in enumerate(texts) if t.startswith('도개중학교')), None)
            if hit is not None:
                await page.click('#schoolMenu .combo-item:nth-child(%d)' % (hit + 1))
                await page.wait_for_timeout(700)
            n = await wait_rows(page, 5, 20000)
            print('  검색 줄:', n)
            other_dv = next(o for o in dv if '남자중학부' not in o['t'])
            await page.select_option('#selDivision', other_dv['v'])
            await page.wait_for_timeout(2600)
            st3 = await school_state(page)
            lv3 = await level_state(page)
            print('  종별 변경 후:', st3['val'], '| 줄', st3['rows'], '| 종별', lv3['dv'], '| 체급', lv3['lv'])
            if st3['val'] or st3['rows']:
                fails.append(f'종별 변경 후에도 팀 검색이 남아 있음({st3})')
            if lv3['bracketHidden'] and not lv3['medalPre']:
                fails.append('종별 변경 후 대진표가 비어 있음')

            # ---------- 5) 대회 변경 → 초기화 유지(v24 동작 회귀) ----------
            print('\n[5] 대회 변경 → 초기화 회귀 확인')
            tours = await page.eval_on_selector_all('#selTournament option', 'a=>a.map(o=>o.value)')
            if len(tours) > 1:
                await page.select_option('#selTournament', tours[1])
                await page.wait_for_timeout(2400)
                st4 = await school_state(page)
                print('  대회 변경 후:', st4['val'], '| 줄', st4['rows'])
                if st4['val'] or st4['rows']:
                    fails.append(f'대회 변경 후에도 팀 검색이 남아 있음({st4})')

            # ---------- 6) 오버플로·에러 ----------
            ov = await page.evaluate("""() => ({ doc: document.documentElement.scrollWidth, win: window.innerWidth })""")
            print('\n가로 폭:', ov, '→ 오버플로', ov['doc'] - ov['win'], 'px')
            if ov['doc'] > ov['win']:
                fails.append(f'가로 오버플로 {ov["doc"] - ov["win"]}px')
            bad = [e for e in errs if 'favicon' not in e.lower()]
            print('콘솔/페이지 에러:', len(bad))
            for e in bad[:8]:
                print('  ', e)
            if bad:
                fails.append(f'콘솔 에러 {len(bad)}건')
            await b.close()
    finally:
        srv.terminate()
    print('\n결과:', '전체 통과' if not fails else '실패 — ' + '; '.join(fails))
    sys.exit(0 if not fails else 1)


if __name__ == '__main__':
    asyncio.run(main())
