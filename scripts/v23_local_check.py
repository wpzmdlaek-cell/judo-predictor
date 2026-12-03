# -*- coding: utf-8 -*-
"""v23 로컬 화면 검증 — 로컬 서버 390×844.
 1) 버전 v23
 2) 2026 제주컵(529) 남자중학부 -55kg 박준현 → '내 선수 필승 서포트' 64강~결승 6라운드 경로·최대 고비·공략 칩
 3) 서포트 경기 줄 클릭 → 1:1 상세 분석 이동(내 선수가 A) · 뒤로 대진표 복귀 시 선택 유지
 4) 529 남자고등부 -73kg(80명·128강) 장한승 → 128강~결승 7라운드 전부 표시(64강 고정 아님)
 5) 6:4 기준: 80:20 명재진 = 좌측 주력 · 30:70 서준범 = 우측 주력(7:3도 같은 규칙)
 6) 콘솔/페이지 에러 0 · 가로 오버플로 0px
 7) 스크린샷 downloads/judo_v23_support.png(화면) · _card(카드 전체) · _128(128강 카드) ·
    judo_v23_bracket_mine.png(대진표 하이라이트) · judo_v23_6040.png(80:20·30:70 성향)

사용: python3 scripts/v23_local_check.py [--port 8792]
"""
import argparse
import asyncio
import os
import subprocess
import sys
import time

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT_SUPPORT = '/workspace/downloads/judo_v23_support.png'
SHOT_SUPPORT_CARD = '/workspace/downloads/judo_v23_support_card.png'
SHOT_SUPPORT_128 = '/workspace/downloads/judo_v23_support_128.png'
SHOT_BRACKET = '/workspace/downloads/judo_v23_bracket_mine.png'
SHOT_6040 = '/workspace/downloads/judo_v23_6040.png'


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8792)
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
            await page.wait_for_timeout(900)
            ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
            print('로컬 버전:', ver)
            if ver.strip() != 'v23':
                fails.append(f'버전이 v23이 아님({ver})')

            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1200)
            await page.select_option('#selTournament', '529')
            await page.wait_for_timeout(900)

            async def pick_div(part):
                dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
                await page.select_option('#selDivision', next(o for o in dv if part in o['t'])['v'])
                await page.wait_for_timeout(1100)

            async def pick_level(part):
                lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
                o = next(x for x in lv if x['t'].startswith(part + 'kg'))
                await page.select_option('#selLevel', o['v'])
                await page.wait_for_timeout(3200)          # 저장 데이터 + 백그라운드 전산망 동기화

            async def sup_rows():
                return await page.evaluate("""() => Array.from(document.querySelectorAll('#supBody .sup-row')).map((r) => ({
                    round: (r.querySelector('.sr-r')?.innerText || '').trim(),
                    nm: (r.querySelector('.sr-opp .nm')?.innerText || '').trim(),
                    tm: (r.querySelector('.sr-opp .tm')?.innerText || '').trim(),
                    pct: (r.querySelector('.sr-p b')?.innerText || '').trim(),
                    st: (r.querySelector('.sr-p span')?.innerText || '').trim(),
                    chips: Array.from(r.querySelectorAll('.sr-chips .chip')).map((c) => c.innerText.trim()),
                    cls: r.className}))""")

            # ---------- 1) 남자중학부 -55kg : 박준현 ----------
            await pick_div('남자중학부')
            await pick_level('-55')
            hint = await page.eval_on_selector('#supHint', 'e=>e.textContent')
            print('\n[529 남중 -55kg] 서포트 힌트:', hint)
            await page.fill('#supInput', '박준현')
            await page.wait_for_timeout(700)
            rows = await sup_rows()
            print('  내 선수:', await page.eval_on_selector('#supBody .sup-who b', 'e=>e.innerText'),
                  '·', await page.eval_on_selector('#supBody .sup-who span', 'e=>e.innerText'))
            print('  상태:', await page.eval_on_selector('#supBody .sup-state', 'e=>e.innerText'))
            hurdle = await page.eval_on_selector('#supBody .sup-hurdle', 'e=>e.innerText') \
                if await page.query_selector('#supBody .sup-hurdle') else ''
            print('  최대 고비:', hurdle.replace('\n', ' '))
            for r in rows:
                print(f"   - {r['round']:<4} {r['nm']:<6} {r['tm']:<14} {r['pct']:<5} {r['st']:<5} | {' · '.join(r['chips'])}")
            rounds = [r['round'] for r in rows]
            if rounds != ['64강', '32강', '16강', '8강', '4강', '결승']:
                fails.append(f'남중 -55kg 라운드 경로가 64강~결승이 아님({rounds})')
            if not (rows and rows[-1]['nm'] == '안우영'):
                fails.append('결승 상대가 안우영이 아님')
            if not (rows and '확정' in rows[-1]['st']):
                fails.append('결승이 확정 결과로 표시되지 않음')
            if '최대 고비' not in hurdle:
                fails.append('최대 고비 줄이 없음')
            chipsn = sum(len(r['chips']) for r in rows)
            if chipsn < 8:
                fails.append(f'공략 칩이 너무 적음({chipsn})')
            # 대진표 하이라이트
            hl = await page.evaluate("""() => ({
                cards: document.querySelectorAll('#bracket .match.mine').length,
                names: document.querySelectorAll('#bracket .mrow.mine').length,
                title: document.querySelector('#bracket .match.mine .nm.mine')?.innerText || ''})""")
            print('  대진표 하이라이트: 카드', hl['cards'], '· 이름', hl['names'], '·', hl['title'])
            if hl['cards'] < 6 or hl['names'] < 6:
                fails.append(f'대진표 하이라이트가 부족함({hl})')

            # 서포트 카드 스크린샷
            os.makedirs(os.path.dirname(SHOT_SUPPORT), exist_ok=True)
            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                const y = w.getBoundingClientRect().top + window.scrollY - 104; window.scrollTo(0, y); }""")
            await page.wait_for_timeout(500)
            await page.screenshot(path=SHOT_SUPPORT)
            await page.locator('#supportCard').screenshot(path=SHOT_SUPPORT_CARD)   # 카드 전체(스크롤 밖 포함)
            print('  스크린샷:', SHOT_SUPPORT, '·', SHOT_SUPPORT_CARD)
            # 대진표에서 내 경기 하이라이트
            await page.evaluate("""() => { const c = document.querySelectorAll('#bracket .match.mine')[4];
                if (c) window.scrollTo(0, c.getBoundingClientRect().top + window.scrollY - 150); }""")
            await page.wait_for_timeout(500)
            await page.screenshot(path=SHOT_BRACKET)
            print('  대진표 하이라이트 스크린샷:', SHOT_BRACKET)

            # ---------- 2) 서포트 줄 클릭 → 1:1 ----------
            target = None
            for i, r in enumerate(rows):
                if r['nm'] and r['nm'] not in ('부전 진출', '상대 미정'):
                    target = i
                    break
            clicked = await page.evaluate("""(i) => {
                const rows = document.querySelectorAll('#supBody .sup-row');
                const r = rows[i]; if (!r) return null;
                const nm = r.querySelector('.sr-opp .nm').innerText;
                r.click(); return nm; }""", target)
            await page.wait_for_timeout(1800)
            onm = await page.evaluate("""() => ({
                tab: document.querySelector('#tab-matchup').classList.contains('active'),
                a: document.querySelector('#pickAName')?.innerText || '',
                b: document.querySelector('#pickBName')?.innerText || '',
                pct: document.querySelector('#pctA')?.innerText || '',
                asof: !document.querySelector('#asofBar')?.classList.contains('hidden'),
                tac: document.querySelector('#tacTabs .tac-tab.on')?.innerText || ''})""")
            print(f"\n[서포트 줄 클릭 → 1:1] 상대 {clicked} | A {onm['a']} vs B {onm['b']} · A 승률 {onm['pct']} · 대회 전 기준 {onm['asof']} · 공략 탭 {onm['tac']}")
            if not onm['tab'] or '박준현' not in onm['a'] or clicked not in onm['b']:
                fails.append(f'서포트 줄 클릭이 1:1(내 선수 A)로 이어지지 않음({onm})')
            if not onm['asof']:
                fails.append('1:1로 넘어갈 때 대회 전 기준이 켜지지 않음')

            # 뒤로 → 대진표 복귀(선택 유지)
            await page.go_back()
            await page.wait_for_timeout(2200)
            back = await page.evaluate("""() => ({
                tab: document.querySelector('#tab-bracket').classList.contains('active'),
                input: document.querySelector('#supInput').value,
                rows: document.querySelectorAll('#supBody .sup-row').length,
                mine: document.querySelectorAll('#bracket .match.mine').length})""")
            print('  뒤로가기 복귀:', back)
            if not back['tab'] or back['input'] != '박준현' or back['rows'] != 6:
                fails.append(f'뒤로가기 후 서포트 선택이 유지되지 않음({back})')

            # ---------- 3) 남자고등부 -73kg (80명·128강) ----------
            await pick_div('남자고등부')
            await pick_level('-73')
            await page.fill('#supInput', '장한승')
            await page.wait_for_timeout(900)
            rows7 = await sup_rows()
            print('\n[529 남고 -73kg · 128강] 내 선수:',
                  await page.eval_on_selector('#supBody .sup-who b', 'e=>e.innerText'),
                  '·', await page.eval_on_selector('#supBody .sup-who span', 'e=>e.innerText'))
            print('  상태:', await page.eval_on_selector('#supBody .sup-state', 'e=>e.innerText'))
            for r in rows7:
                print(f"   - {r['round']:<4} {r['nm']:<6} {r['tm']:<14} {r['pct']:<5} {r['st']:<5} | {' · '.join(r['chips'])}")
            if len(rows7) != 7 or [r['round'] for r in rows7] != ['128강', '64강', '32강', '16강', '8강', '4강', '결승']:
                fails.append(f'128강 체급 라운드가 7개(128강~결승)가 아님({[r["round"] for r in rows7]})')
            if not (rows7 and '우승' in await page.eval_on_selector('#supBody .sup-state', 'e=>e.innerText')):
                fails.append('128강 체급 우승 확정 표시가 없음')

            # 128강 체급에서도 가로 넘침 없음
            of = await page.evaluate("""() => ({
                doc: document.documentElement.scrollWidth, win: window.innerWidth,
                card: document.querySelector('#supportCard').scrollWidth,
                cardW: document.querySelector('#supportCard').clientWidth})""")
            print('  가로 폭: 문서', of['doc'], '/ 화면', of['win'], '· 서포트 카드', of['card'], '/', of['cardW'])
            if of['doc'] > of['win']:
                fails.append(f'가로 오버플로 {of["doc"] - of["win"]}px')
            if of['card'] > of['cardW']:
                fails.append(f'서포트 카드 내부 가로 넘침 {of["card"] - of["cardW"]}px')
            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                const y = w.getBoundingClientRect().top + window.scrollY - 104; window.scrollTo(0, y); }""")
            await page.wait_for_timeout(400)
            await page.locator('#supportCard').screenshot(path=SHOT_SUPPORT_128)
            print('  128강 카드 스크린샷:', SHOT_SUPPORT_128)
            # 동명이인 후보 칩(안지후 2명)
            await page.fill('#supInput', '안지후')
            await page.wait_for_timeout(500)
            chips = await page.evaluate("""() => Array.from(document.querySelectorAll('#supCands .sup-cand')).map((b) => b.innerText.replace(/\\s+/g,' ').trim())""")
            print('  동명이인 후보:', chips)
            if len(chips) < 2:
                fails.append(f'동명이인 후보 칩이 갈라지지 않음({chips})')

            # ---------- 4) 6:4 기준 표시 (70:30 → 좌측 주력) ----------
            await page.click('.tabbtn[data-tab="matchup"]')
            await page.wait_for_timeout(600)
            async def pick_player(side_sel, name):
                await page.click(side_sel)
                await page.wait_for_timeout(400)
                await page.fill('#pickerInput', name)
                await page.wait_for_timeout(500)
                await page.click('#pickerResults .pk')
                await page.wait_for_timeout(700)
            await pick_player('#pickA', '명재진')      # 좌 12 · 우 3 = 80:20
            await pick_player('#pickB', '서준범')      # 좌 16 · 우 37 = 30:70
            await page.wait_for_timeout(1500)
            lr = await page.evaluate("""() => {
                const it = document.querySelectorAll('#lrSum .lr-item');
                return Array.from(it).map((x) => ({
                    who: (x.querySelector('.who')?.innerText || '').trim(),
                    badge: (x.querySelector('.lr-badge')?.innerText || '').trim(),
                    basis: (x.querySelector('.lr-basis')?.innerText || '').trim(),
                    bar: (x.querySelector('.lr-bar')?.getAttribute('title') || '')}));}""")
            print('\n[6:4 좌우 성향 80:20 · 30:70]', lr)
            if not any(x['who'] == '명재진' and x['badge'] == '좌측 주력' for x in lr):
                fails.append(f'80:20 선수가 좌측 주력으로 표시되지 않음({lr})')
            if not any(x['who'] == '서준범' and x['badge'] == '우측 주력' for x in lr):
                fails.append(f'30:70 선수가 우측 주력으로 표시되지 않음({lr})')
            await page.evaluate("""() => { const w = document.querySelector('#lrSum');
                if (w) window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 60); }""")
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_6040)
            print('  스크린샷:', SHOT_6040)

            # 저장 데이터 기준 6:4 판정(80:20 · 70:30 · 3:7)
            verdicts = await page.evaluate("""async () => {
                const out = [];
                for (const [idx, nm] of [['60387','명재진'],['56885','박규민'],['51972','서준범']]) {
                    const d = await getDetail(idx);
                    const t = lrTendency(d);
                    out.push({nm, label: t && t.label, lp: t && t.lp, rp: t && t.rp, basis: t && t.basis});
                }
                return out; }""")
            print('  저장 데이터 판정:', verdicts)
            expect = {'명재진': '좌측 주력', '박규민': '좌측 주력', '서준범': '우측 주력'}
            for v in verdicts:
                if v['label'] != expect[v['nm']]:
                    fails.append(f"{v['nm']} 판정이 {expect[v['nm']]}가 아님({v['label']})")

            ov = await page.evaluate('() => document.documentElement.scrollWidth - window.innerWidth')
            print('\n가로 오버플로(1:1 화면):', ov, 'px')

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
