# -*- coding: utf-8 -*-
"""v22 로컬 화면 검증 — 로컬 서버 390×844.
 1) 제주컵 529 남자중학부 -81kg 32강: 황제율 vs 조영환 / 이상엽 vs 최희찬 이 '전산망 확정'
 2) -73kg: '불참자 vs 최윤' 1·2회전 자리표시자 부전은 '부전 진출'
 3) 콘솔/페이지 에러 0

사용: python3 scripts/v22_local_check.py [--port 8791] [--shot /workspace/downloads/judo_v22_local.png]
"""
import argparse
import asyncio
import os
import subprocess
import sys
import time

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8791)
    ap.add_argument('--shot', default='')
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
            await page.wait_for_timeout(800)
            ver = await page.eval_on_selector('#appVer', 'e=>e.textContent')
            print('로컬 버전:', ver)
            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1200)
            await page.select_option('#selTournament', '529')
            await page.wait_for_timeout(800)
            dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
            await page.select_option('#selDivision', next(o for o in dv if '남자중학부' in o['t'])['v'])
            await page.wait_for_timeout(900)

            async def pick(part):
                lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
                o = next(x for x in lv if x['t'].startswith(part + 'kg'))
                await page.select_option('#selLevel', o['v'])
                await page.wait_for_timeout(2600)

            async def cards():
                return await page.evaluate("""() => Array.from(document.querySelectorAll('#bracket .round-col')).map((c) => ({
                    head: (c.querySelector('.round-head')?.innerText || '').replace(/\\s+/g,' ').trim(),
                    cards: Array.from(c.querySelectorAll('.match')).map((m) => ({
                      txt: m.innerText.replace(/\\s+/g,' ').trim(),
                      badge: (m.querySelector('.pred')?.innerText || '').trim(),
                      done: m.classList.contains('done')
                    }))
                }))""")

            await pick('-81')
            cols = await cards()
            r2 = cols[1]
            print('\n[529 남중 -81kg] 32강 머리:', r2['head'])
            hits = [c for c in r2['cards'] if '황제율' in c['txt'] or '이상엽' in c['txt']]
            for c in hits:
                print('  카드:', c['txt'], '| 배지:', c['badge'], '| done:', c['done'])
            if not any('황제율' in c['txt'] and '조영환' in c['txt'] and c['badge'] == '전산망 확정' for c in hits):
                fails.append('-81kg 32강 황제율 vs 조영환 이 전산망 확정이 아님')
            if not any('이상엽' in c['txt'] and '최희찬' in c['txt'] and c['badge'] == '전산망 확정' for c in hits):
                fails.append('-81kg 32강 이상엽 vs 최희찬 이 전산망 확정이 아님')

            await pick('-73')
            cols73 = await cards()
            print('\n[529 남중 -73kg] 1회전 머리:', cols73[0]['head'], '· 32강 머리:', cols73[1]['head'])
            # 32강 '불참자(#0) vs 최윤' — 자리표시자 부전은 그대로 부전 진출
            # 자리표시자 쪽은 대진표에서 '– 부전'으로 비고, 실제 선수 쪽 카드에 '부전 진출' 배지가 붙는다
            ph = [c for c in cols73[1]['cards'] if '최윤' in c['txt']]
            for c in ph:
                print('  카드:', c['txt'], '| 배지:', c['badge'])
            if not ph:
                fails.append('-73kg 32강 불참자 vs 최윤 행 없음')
            for c in ph:
                if c['badge'] != '부전 진출':
                    fails.append(f'-73kg 32강 자리표시자 부전 카드 배지가 부전 진출이 아님({c["badge"]})')
            # 1회전 양쪽 불참(이우주 vs 유현진) — 승자가 없는 행은 부전·불참
            bb = [c for c in cols73[0]['cards'] if '이우주' in c['txt']]
            for c in bb:
                print('  카드:', c['txt'], '| 배지:', c['badge'])
            if not bb:
                fails.append('-73kg 1회전 양쪽 불참 행 없음')
            for c in bb:
                if c['badge'] not in ('부전·불참', '부전 진출'):
                    fails.append(f'-73kg 1회전 양쪽 불참 카드 배지({c["badge"]})')
            await page.evaluate("""() => { const e=document.querySelectorAll('#bracket .round-col')[1]; if(e) e.scrollIntoView(); }""")

            if args.shot:
                await pick('-81')
                await page.evaluate("""() => { const e=document.querySelectorAll('#bracket .round-col')[1];
                    if (e) e.scrollIntoView({inline:'start', block:'nearest'}); }""")
                await page.wait_for_timeout(500)
                await page.screenshot(path=args.shot, full_page=False)
                print('스크린샷:', args.shot)

            bad_err = [e for e in errs if 'favicon' not in e.lower()]
            print('\n콘솔/페이지 에러:', len(bad_err))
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
