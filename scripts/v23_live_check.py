# -*- coding: utf-8 -*-
"""v23 라이브 검증 — https://wpzmdlaek-cell.github.io/judo-predictor/ (390×844)
 1) 버전 v23
 2) 2026 제주컵(529) 남자중학부 -55kg 박준현 → 필승 서포트 64강~결승 6라운드 · 최대 고비 · 공략 칩 · 대진표 하이라이트
 3) 서포트 줄 클릭 → 1:1 상세(내 선수 A·대회 전 기준) · 뒤로 대진표 복귀 시 선택 유지
 4) 529 남자고등부 -73kg(80명·128강) 장한승 → 128강~결승 7라운드 전 라운드 표시
 5) 6:4 기준: 80:20 명재진 = 좌측 주력 · 30:70 서준범 = 우측 주력
 6) 콘솔/페이지 에러 0 · 가로 오버플로 0px
 7) 스크린샷 downloads/judo_v23_support.png · judo_v23_support_128.png · judo_v23_bracket_mine.png · judo_v23_6040.png

사용: python3 scripts/v23_live_check.py
"""
import asyncio
import os
import sys

from playwright.async_api import async_playwright

LIVE = 'https://wpzmdlaek-cell.github.io/judo-predictor/'
SHOT_SUPPORT = '/workspace/downloads/judo_v23_support.png'
SHOT_SUPPORT_128 = '/workspace/downloads/judo_v23_support_128.png'
SHOT_BRACKET = '/workspace/downloads/judo_v23_bracket_mine.png'
SHOT_6040 = '/workspace/downloads/judo_v23_6040.png'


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
        await page.wait_for_timeout(1200)
        ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
        print('라이브 버전:', ver)
        if ver.strip() != 'v23':
            fails.append(f'라이브 버전이 v23가 아님({ver})')

        await page.click('.tabbtn[data-tab="bracket"]')
        await page.wait_for_timeout(1500)
        await page.select_option('#selTournament', '529')
        await page.wait_for_timeout(1000)

        async def pick_div(part):
            dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selDivision', next(o for o in dv if part in o['t'])['v'])
            await page.wait_for_timeout(1200)

        async def pick_level(part):
            lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            o = next(x for x in lv if x['t'].startswith(part + 'kg'))
            await page.select_option('#selLevel', o['v'])
            await page.wait_for_timeout(3400)

        async def sup_rows():
            return await page.evaluate("""() => Array.from(document.querySelectorAll('#supBody .sup-row')).map((r) => ({
                round: (r.querySelector('.sr-r')?.innerText || '').trim(),
                nm: (r.querySelector('.sr-opp .nm')?.innerText || '').trim(),
                tm: (r.querySelector('.sr-opp .tm')?.innerText || '').trim(),
                pct: (r.querySelector('.sr-p b')?.innerText || '').trim(),
                st: (r.querySelector('.sr-p span')?.innerText || '').trim(),
                chips: Array.from(r.querySelectorAll('.sr-chips .chip')).map((c) => c.innerText.trim())}))""")

        await pick_div('남자중학부')
        await pick_level('-55')
        await page.fill('#supInput', '박준현')
        await page.wait_for_timeout(800)
        rows = await sup_rows()
        print('\n[529 남중 -55kg] 내 선수:',
              await page.eval_on_selector('#supBody .sup-who b', 'e=>e.innerText'), '·',
              await page.eval_on_selector('#supBody .sup-who span', 'e=>e.innerText'),
              '·', await page.eval_on_selector('#supBody .sup-state', 'e=>e.innerText'))
        if await page.query_selector('#supBody .sup-hurdle'):
            print('  최대 고비:', (await page.eval_on_selector('#supBody .sup-hurdle', 'e=>e.innerText')).replace('\n', ' '))
        for r in rows:
            print(f"   - {r['round']:<4} {r['nm']:<6} {r['tm']:<14} {r['pct']:<5} {r['st']:<5} | {' · '.join(r['chips'])}")
        if [r['round'] for r in rows] != ['64강', '32강', '16강', '8강', '4강', '결승']:
            fails.append(f"남중 -55kg 라운드 경로({[r['round'] for r in rows]})")
        if not (rows and rows[-1]['nm'] == '안우영' and '확정' in rows[-1]['st']):
            fails.append('결승 확정 상대가 안우영이 아님')
        hl = await page.evaluate("""() => ({cards: document.querySelectorAll('#bracket .match.mine').length,
            names: document.querySelectorAll('#bracket .mrow.mine').length})""")
        print('  대진표 하이라이트: 카드', hl['cards'], '· 이름', hl['names'])
        if hl['cards'] < 6 or hl['names'] < 6:
            fails.append(f'대진표 하이라이트 부족({hl})')
        of = await page.evaluate('() => document.documentElement.scrollWidth - window.innerWidth')
        print('  가로 오버플로:', of, 'px')
        if of > 0:
            fails.append(f'가로 오버플로 {of}px')

        os.makedirs(os.path.dirname(SHOT_SUPPORT), exist_ok=True)
        await page.evaluate("""() => { const w = document.querySelector('#supportCard');
            window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 104); }""")
        await page.wait_for_timeout(500)
        await page.screenshot(path=SHOT_SUPPORT)
        print('  스크린샷:', SHOT_SUPPORT)
        await page.evaluate("""() => { const c = document.querySelectorAll('#bracket .match.mine')[3];
            if (c) window.scrollTo(0, c.getBoundingClientRect().top + window.scrollY - 150); }""")
        await page.wait_for_timeout(500)
        await page.screenshot(path=SHOT_BRACKET)
        print('  대진표 하이라이트 스크린샷:', SHOT_BRACKET)

        # 줄 클릭 → 1:1
        first = next((i for i, r in enumerate(rows) if r['nm'] not in ('부전 진출', '상대 미정')), 0)
        clicked = await page.evaluate("""(i) => { const r = document.querySelectorAll('#supBody .sup-row')[i];
            if (!r) return null; const nm = r.querySelector('.sr-opp .nm').innerText; r.click(); return nm; }""", first)
        await page.wait_for_timeout(2000)
        onm = await page.evaluate("""() => ({tab: document.querySelector('#tab-matchup').classList.contains('active'),
            a: document.querySelector('#pickAName')?.innerText || '',
            b: document.querySelector('#pickBName')?.innerText || '',
            pct: document.querySelector('#pctA')?.innerText || '',
            asof: !document.querySelector('#asofBar')?.classList.contains('hidden')})""")
        print(f"\n[서포트 줄 클릭 → 1:1] 상대 {clicked} | A {onm['a']} vs B {onm['b']} · A 승률 {onm['pct']} · 대회 전 기준 {onm['asof']}")
        if not onm['tab'] or '박준현' not in onm['a'] or clicked not in onm['b'] or not onm['asof']:
            fails.append(f'1:1 연동 실패({onm})')

        await page.go_back()
        await page.wait_for_timeout(2400)
        back = await page.evaluate("""() => ({tab: document.querySelector('#tab-bracket').classList.contains('active'),
            input: document.querySelector('#supInput').value,
            rows: document.querySelectorAll('#supBody .sup-row').length,
            mine: document.querySelectorAll('#bracket .match.mine').length})""")
        print('  뒤로가기 복귀:', back)
        if not back['tab'] or back['input'] != '박준현' or back['rows'] != 6:
            fails.append(f'뒤로가기 복귀 실패({back})')

        # 128강 체급
        await pick_div('남자고등부')
        await pick_level('-73')
        await page.fill('#supInput', '장한승')
        await page.wait_for_timeout(900)
        rows7 = await sup_rows()
        print('\n[529 남고 -73kg · 128강] 내 선수:',
              await page.eval_on_selector('#supBody .sup-who b', 'e=>e.innerText'),
              '·', await page.eval_on_selector('#supBody .sup-state', 'e=>e.innerText'))
        for r in rows7:
            print(f"   - {r['round']:<4} {r['nm']:<6} {r['tm']:<14} {r['pct']:<5} {r['st']:<5} | {' · '.join(r['chips'])}")
        if [r['round'] for r in rows7] != ['128강', '64강', '32강', '16강', '8강', '4강', '결승']:
            fails.append(f"128강 라운드({[r['round'] for r in rows7]})")
        of2 = await page.evaluate("""() => ({doc: document.documentElement.scrollWidth, win: window.innerWidth,
            card: document.querySelector('#supportCard').scrollWidth, cardW: document.querySelector('#supportCard').clientWidth})""")
        print('  가로 폭:', of2)
        if of2['doc'] > of2['win'] or of2['card'] > of2['cardW']:
            fails.append(f'128강 가로 넘침({of2})')
        await page.evaluate("""() => { const w = document.querySelector('#supportCard');
            window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 104); }""")
        await page.wait_for_timeout(400)
        await page.locator('#supportCard').screenshot(path=SHOT_SUPPORT_128)
        print('  128강 카드 스크린샷:', SHOT_SUPPORT_128)

        # 6:4 성향 표시
        await page.click('.tabbtn[data-tab="matchup"]')
        await page.wait_for_timeout(700)

        async def pick_player(side_sel, name):
            await page.click(side_sel)
            await page.wait_for_timeout(500)
            await page.fill('#pickerInput', name)
            await page.wait_for_timeout(600)
            await page.click('#pickerResults .pk')
            await page.wait_for_timeout(800)

        await pick_player('#pickA', '명재진')
        await pick_player('#pickB', '서준범')
        await page.wait_for_timeout(1800)
        lr = await page.evaluate("""() => Array.from(document.querySelectorAll('#lrSum .lr-item')).map((x) => ({
            who: (x.querySelector('.who')?.innerText || '').trim(),
            badge: (x.querySelector('.lr-badge')?.innerText || '').trim(),
            bar: (x.querySelector('.lr-bar')?.getAttribute('title') || '')}))""")
        print('\n[6:4 좌우 성향]', lr)
        if not any(x['who'] == '명재진' and x['badge'] == '좌측 주력' for x in lr):
            fails.append(f'80:20이 좌측 주력이 아님({lr})')
        if not any(x['who'] == '서준범' and x['badge'] == '우측 주력' for x in lr):
            fails.append(f'30:70이 우측 주력이 아님({lr})')
        await page.evaluate("""() => { const w = document.querySelector('#lrSum');
            if (w) window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 60); }""")
        await page.wait_for_timeout(400)
        await page.screenshot(path=SHOT_6040)
        print('  스크린샷:', SHOT_6040)
        of3 = await page.evaluate('() => document.documentElement.scrollWidth - window.innerWidth')
        print('  가로 오버플로(1:1):', of3, 'px')
        if of3 > 0:
            fails.append(f'1:1 가로 오버플로 {of3}px')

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
