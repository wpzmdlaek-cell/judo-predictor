# -*- coding: utf-8 -*-
"""v25 로컬 화면 검증 — 네이티브 datalist 제거 · 커스텀 다크 드롭다운 (390×844).

 1) 버전 v25 · DOM에 <datalist>·input[list] 0개
 2) 🏫 우리 학교 모아보기: '도개' 입력 → 입력창 아래 다크 후보 목록(최대 9개) →
    '도개중학교 (21명)' 항목 클릭 → 목록이 hidden + 비워짐 + blur, 입력값 적용, 21명 결과
 3) 🥋 내 선수 맞춤 필승 서포트: '박' 입력 → '박준현 (도개중학교 · 110번)' 항목 → 클릭 →
    목록 완전 닫힘, 서포트 카드 표시
 4) Escape · 바깥 터치 · ✕ — 모두 즉시 닫힘
 5) 콘솔/페이지 에러 0 · 가로 오버플로 0px
스크린샷: downloads/judo_v25_school_dropdown.png · judo_v25_school_selected.png
          downloads/judo_v25_support_dropdown.png · judo_v25_support_selected.png

사용: python3 scripts/v25_local_check.py [--port 8795]
"""
import argparse
import asyncio
import re
import os
import subprocess
import sys
import time

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT_SCHOOL_OPEN = '/workspace/downloads/judo_v25_school_dropdown.png'
SHOT_SCHOOL_DONE = '/workspace/downloads/judo_v25_school_selected.png'
SHOT_SUP_OPEN = '/workspace/downloads/judo_v25_support_dropdown.png'
SHOT_SUP_DONE = '/workspace/downloads/judo_v25_support_selected.png'


async def wait_rows(page, n=21, timeout=25000):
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
                 count: items.length,
                 texts: items.map((b) => b.innerText.replace(/\\s+/g, ' ').trim()),
                 box: (() => { const r = m.getBoundingClientRect();
                     return { top: Math.round(r.top), left: Math.round(r.left), w: Math.round(r.width),
                              h: Math.round(r.height), scroll: m.scrollHeight, client: m.clientHeight }; })(),
                 bg: getComputedStyle(m).backgroundImage + '|' + getComputedStyle(m).backgroundColor,
                 z: getComputedStyle(m).zIndex }; }""", menu)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8795)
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
            await page.evaluate("""() => { window.__clicks = [];
                document.addEventListener('click', (e) => window.__clicks.push([e.clientX, e.clientY,
                    e.target.tagName + '.' + e.target.className, (e.target.innerText || '').replace(/\\s+/g, ' ').slice(0, 40)]), true); }""")
            await page.wait_for_timeout(900)
            ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
            print('로컬 버전:', ver)
            if ver.strip() != 'v25':
                fails.append(f'버전이 v25이 아님({ver})')

            # ---------- 0) 네이티브 datalist 완전 제거 ----------
            nat = await page.evaluate("""() => ({
                datalists: document.querySelectorAll('datalist').length,
                listAttr: document.querySelectorAll('input[list]').length,
                schoolList: document.querySelectorAll('[list="schoolList"], #schoolList').length,
                supList: document.querySelectorAll('[list="supList"], #supList').length})""")
            print('\n[datalist]', nat)
            if any(nat.values()):
                fails.append(f'datalist 잔여({nat})')

            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1200)
            await page.select_option('#selTournament', '529')
            await page.wait_for_timeout(900)
            dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selDivision', next(o for o in dv if '남자중학부' in o['t'])['v'])
            await page.wait_for_timeout(1000)
            lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selLevel', next(o for o in lv if o['t'].startswith('-55kg'))['v'])
            await page.wait_for_timeout(2600)

            # ---------- 1) 학교 드롭다운 ----------
            print('\n[우리 학교 모아보기]')
            ph = await page.eval_on_selector('#schoolInput', 'e=>e.placeholder')
            print('  placeholder:', ph)
            if '도개중' in ph or '예:' in ph:
                fails.append(f'학교 placeholder에 예시가 남음({ph})')

            await page.click('#schoolInput')
            # 학교 명단 로드(287개) 대기 — 처음 열면 안내 문구가 바뀐다
            for _ in range(40):
                hint = await page.eval_on_selector('#schoolHint', 'e=>e.textContent')
                if '개 학교' in hint:
                    break
                await page.wait_for_timeout(300)
            print('  힌트:', hint)
            ms0 = await menu_state(page)
            print('  포커스 직후 목록:', {k: ms0[k] for k in ('hidden', 'count', 'texts')})
            if ms0['hidden'] or ms0['count'] < 3:
                fails.append(f'포커스 시 후보 목록이 뜨지 않음({ms0["count"]})')
            if ms0['count'] > 10:
                fails.append(f'후보가 10개를 넘음({ms0["count"]})')

            await page.fill('#schoolInput', '도개')
            await page.wait_for_timeout(400)
            ms1 = await menu_state(page)
            print('  "도개" 목록:', ms1['texts'], '| box', ms1['box'], '| z', ms1['z'])
            if 'dark' in ms1['bg'].lower() or 'rgb(255, 255, 255)' in ms1['bg']:
                fails.append(f'후보 목록 배경이 밝음({ms1["bg"]})')
            hit = next((i for i, t in enumerate(ms1['texts']) if t.startswith('도개중학교')), None)
            if hit is None:
                fails.append(f'"도개" 후보에 도개중학교가 없음({ms1["texts"]})')
            elif '21명' not in ms1['texts'][hit]:
                fails.append(f'도개중학교 인원 표시가 없음({ms1["texts"][hit]})')
            # 입력창 바로 아래에 붙어 있는지
            ibox = await page.evaluate("""() => { const r = document.querySelector('#schoolInput').getBoundingClientRect();
                return {bottom: Math.round(r.bottom), left: Math.round(r.left), w: Math.round(r.width)}; }""")
            print('  입력창 box:', ibox)
            if not (0 <= ms1['box']['top'] - ibox['bottom'] <= 14):
                fails.append(f'목록이 입력창 바로 아래가 아님(간격 {ms1["box"]["top"] - ibox["bottom"]}px)')

            # 목록이 입력창 폭을 넘지 않는지(가로 넘침 0)
            if ms1['box']['w'] > ibox['w'] + 2:
                fails.append(f'후보 목록이 입력창보다 넓음({ms1["box"]["w"]} > {ibox["w"]})')

            os.makedirs(os.path.dirname(SHOT_SCHOOL_OPEN), exist_ok=True)
            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(300)
            await page.screenshot(path=SHOT_SCHOOL_OPEN)
            print('  스크린샷:', SHOT_SCHOOL_OPEN)

            # 항목 클릭 → 완전히 닫힘
            await page.click('#schoolMenu .combo-item:nth-child(%d)' % (hit + 1))
            await page.wait_for_timeout(500)
            ms2 = await menu_state(page)
            after = await page.evaluate("""() => ({ val: document.querySelector('#schoolInput').value,
                aria: document.querySelector('#schoolInput').getAttribute('aria-expanded'),
                focused: document.activeElement === document.querySelector('#schoolInput'),
                clear: !document.querySelector('#schoolClear').classList.contains('hidden') })""")
            print('  선택 후:', {k: ms2[k] for k in ('hidden', 'empty', 'count')}, after)
            if not (ms2['hidden'] and ms2['empty'] and ms2['count'] == 0):
                fails.append(f'선택 후 목록이 완전히 닫히지 않음({ms2})')
            if after['aria'] != 'false':
                fails.append(f'aria-expanded가 false가 아님({after["aria"]})')
            if after['focused']:
                fails.append('선택 후 입력창 포커스가 남아 있음')
            if after['val'] != '도개중학교':
                fails.append(f'선택 값이 적용되지 않음({after["val"]})')

            n = await wait_rows(page, 21, 25000)
            print('  도개중학교 줄:', n)
            if n != 21:
                fails.append(f'도개중학교 선수가 21명이 아님({n})')

            # 제목·4강확률
            title = await page.eval_on_selector('#schoolCard .card-h', 'e=>e.innerText.replace(/\\s+/g, " ").trim()')
            print('  제목:', title)
            if '우리 팀 최종 성적' not in title:
                fails.append(f'끝난 대회(529) 제목이 최종 성적이 아님({title})')
            # 진행 중(남은 경기 있음)으로 바꾸면 제목이 '메달 예측'으로 — 동적 제목 확인
            await page.evaluate("""() => { const lv = SCHOOL.levels[0].level;
                lv.matches = lv.matches || [];
                lv.matches.push({ round: 1, matchIndex: 0, left: { idx: '1', name: 'A' },
                    right: { idx: '2', name: 'B' }, winner: null }); renderSchool(); }""")
            await page.wait_for_timeout(400)
            t2 = await page.eval_on_selector('#schoolTitle', 'e=>e.textContent')
            print('  진행 중으로 바꿔 본 제목:', t2)
            if '메달 예측' not in t2:
                fails.append(f'진행 중 대회 제목이 메달 예측이 아님({t2})')
            await page.evaluate("""() => { const lv = SCHOOL.levels[0].level;
                lv.matches = lv.matches.filter((m) => String(m.left && m.left.name) !== 'A'); renderSchool(); }""")
            await page.wait_for_timeout(400)
            t3 = await page.eval_on_selector('#schoolTitle', 'e=>e.textContent')
            if '최종 성적' not in t3:
                fails.append(f'제목이 최종 성적으로 되돌아오지 않음({t3})')
            semi = await page.evaluate("""() => Array.from(document.querySelectorAll('.school-row')).map((r) => ({
                nm: (r.querySelector('.sl-nm')?.innerText || '').trim(),
                sub: (r.querySelector('.sl-sub')?.innerText || '').trim(),
                semi: (r.querySelector('.sl-semi')?.innerText || '').replace(/\\s+/g, ' ').trim()}))""")
            for r in semi[:6]:
                print(f"   - {r['nm']:<5} | {r['sub']} | {r['semi']}")
            missing = [r['nm'] for r in semi if not r['semi']]
            if missing:
                fails.append(f'4강확률이 없는 줄 {len(missing)}개: {missing[:4]}')
            pack = next((r for r in semi if r['nm'] == '박준현'), None)
            if not pack or '100%' not in pack['semi']:
                fails.append(f'박준현(준우승 확정) 4강확률이 100%가 아님({pack})')
            pcts = [int(m.group(1)) for r in semi for m in [re.search(r'(\d+)%', r['semi'])] if m]
            if not any(0 < v < 100 for v in pcts):
                fails.append('중간 확률(0~100% 사이) 줄이 하나도 없음')
            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_SCHOOL_DONE)
            print('  스크린샷:', SHOT_SCHOOL_DONE)

            # ---------- 2) Escape · 바깥 터치 · ✕ ----------
            print('\n[닫기 경로]')
            await page.click('#schoolInput')
            await page.wait_for_timeout(250)
            await page.keyboard.press('Escape')
            await page.wait_for_timeout(250)
            esc = await menu_state(page)
            print('  Escape:', esc['hidden'])
            if not esc['hidden']:
                fails.append('Escape로 닫히지 않음')

            await page.click('#schoolInput')
            await page.wait_for_timeout(250)
            await page.mouse.click(6, 520)              # 카드 바깥 왼쪽 여백 터치(탭바·줄 클릭 회피)
            await page.wait_for_timeout(250)
            out = await menu_state(page)
            print('  바깥 터치:', out['hidden'])
            if not out['hidden']:
                fails.append('바깥 터치로 닫히지 않음')

            await page.click('#schoolInput')
            await page.wait_for_timeout(200)
            await page.click('#schoolClear')
            await page.wait_for_timeout(300)
            clr = await page.evaluate("""() => ({ m: document.querySelector('#schoolMenu').classList.contains('hidden'),
                v: document.querySelector('#schoolInput').value })""")
            print('  ✕ 버튼:', clr)
            if not clr['m'] or clr['v']:
                fails.append(f'✕ 버튼 뒤 목록/값 정리 안 됨({clr})')

            # ---------- 3) 내 선수 드롭다운 ----------
            print('\n[내 선수 맞춤 필승 서포트]')
            dbg = await page.evaluate("""() => ({ lv: document.querySelector('#selLevel').selectedOptions[0].textContent,
                val: document.querySelector('#supInput').value, who: document.querySelector('#supBody .sup-who b')?.innerText || '' })""")
            print('  현재 체급/입력:', dbg)
            print('  CLICKS:', await page.evaluate('() => window.__clicks'))
            ph2 = await page.eval_on_selector('#supInput', 'e=>e.placeholder')
            print('  placeholder:', ph2)
            if '박준현' in ph2 or '예:' in ph2:
                fails.append(f'선수 placeholder에 예시가 남음({ph2})')

            await page.click('#supInput')
            await page.wait_for_timeout(400)
            ms3 = await menu_state(page, '#supMenu')
            print('  포커스 직후:', ms3['count'], ms3['texts'][:4])
            if ms3['hidden'] or ms3['count'] < 3:
                fails.append(f'선수 후보 목록이 뜨지 않음({ms3["count"]})')

            await page.fill('#supInput', '박')
            await page.wait_for_timeout(400)
            ms4 = await menu_state(page, '#supMenu')
            print('  "박" 목록:', ms4['texts'])
            jh = next((i for i, t in enumerate(ms4['texts']) if t.startswith('박준현')), None)
            if jh is None:
                fails.append(f'"박" 후보에 박준현이 없음({ms4["texts"]})')
            elif '도개중학교' not in ms4['texts'][jh] or '110번' not in ms4['texts'][jh]:
                fails.append(f'박준현 소속·번호 표시가 없음({ms4["texts"][jh]})')

            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(300)
            # 스크롤 뒤 목록은 입력창을 따라오는 absolute — 다시 열어 화면에 맞춘다
            await page.click('#supInput')
            await page.fill('#supInput', '박')
            await page.wait_for_timeout(350)
            await page.screenshot(path=SHOT_SUP_OPEN)
            print('  스크린샷:', SHOT_SUP_OPEN)

            if jh is None:
                fails.append('박준현 후보가 없어 선택 단계를 건너뜀')
            else:
                await page.click('#supMenu .combo-item:nth-child(%d)' % (jh + 1))
                await page.wait_for_timeout(700)
            ms5 = await menu_state(page, '#supMenu')
            sup = await page.evaluate("""() => ({ val: document.querySelector('#supInput').value,
                aria: document.querySelector('#supInput').getAttribute('aria-expanded'),
                focused: document.activeElement === document.querySelector('#supInput'),
                who: document.querySelector('#supBody .sup-who b')?.innerText || '' })""")
            print('  선택 후:', {k: ms5[k] for k in ('hidden', 'empty', 'count')}, sup)
            if not (ms5['hidden'] and ms5['empty']):
                fails.append(f'선수 선택 후 목록이 완전히 닫히지 않음({ms5})')
            if sup['focused'] or sup['aria'] != 'false':
                fails.append(f'선수 선택 후 포커스/aria 이상({sup})')
            if '박준현' not in sup['who']:
                fails.append(f'서포트 카드가 박준현으로 바뀌지 않음({sup["who"]})')
            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 78); }""")
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_SUP_DONE)
            print('  스크린샷:', SHOT_SUP_DONE)

            # ---------- 4) 가로 오버플로 · 에러 ----------
            ov = await page.evaluate("""() => ({ doc: document.documentElement.scrollWidth, win: window.innerWidth,
                school: (() => { const s = document.querySelector('#schoolCard'); return [s.scrollWidth, s.clientWidth]; })(),
                sup: (() => { const s = document.querySelector('#supportCard'); return [s.scrollWidth, s.clientWidth]; })() })""")
            print('\n가로 폭:', ov)
            if ov['doc'] > ov['win']:
                fails.append(f'가로 오버플로 {ov["doc"] - ov["win"]}px')
            if ov['school'][0] > ov['school'][1] or ov['sup'][0] > ov['sup'][1]:
                fails.append(f'카드 안쪽 가로 넘침({ov})')

            bad_err = [e for e in errs if 'favicon' not in e.lower()]
            print('콘솔/페이지 에러:', len(bad_err))
            for e in bad_err[:8]:
                print('  ', e)
            if bad_err:
                fails.append(f'콘솔 에러 {len(bad_err)}건')
            await b.close()
    finally:
        srv.terminate()
    print('\n결과:', '전체 통과' if not fails else '실패 — ' + '; '.join(fails))
    sys.exit(0 if not fails else 1)


if __name__ == '__main__':
    asyncio.run(main())
