# -*- coding: utf-8 -*-
"""v27 라이브 검증 — https://wpzmdlaek-cell.github.io/judo-predictor/ (390×844).

 1) 라이브 버전 v27 · sw.js 캐시 judo-predictor-v27
 2) 제주컵(529) 남중 -55kg 대진표 — `▶ 시합 영상` 배지가 실제 영상 경기에만, href는 `watch?v=…&t=<초>s`
 3) 유튜브 일반 검색(`results?search_query=`) 링크 0개 · 영상 없는 대회(527)는 배지 0개
 4) 1:1 매치업 선수 카드 `▶ 최근 시합 영상 (제주컵 · 라운드)` + 선수 상세 영상 목록
 → downloads/judo_v27_real_video.png
 5) 콘솔/페이지 에러 0 · 가로 오버플로 0px

사용: LD_LIBRARY_PATH=… python3 scripts/v27_live_check.py [--url ...]
"""
import argparse
import asyncio
import os
import re
import sys
import time

from playwright.async_api import async_playwright

URL = 'https://wpzmdlaek-cell.github.io/judo-predictor/'
SHOT = '/workspace/downloads/judo_v27_real_video.png'
YT = re.compile(r'^https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}(&t=\d+s)?$')


async def pick_level(page, gid, wait=3000):
    await page.select_option('#selTournament', gid)
    await page.wait_for_timeout(1300)
    dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
    await page.select_option('#selDivision', next(o for o in dv if '남자중학부' in o['t'])['v'])
    await page.wait_for_timeout(1100)
    lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
    await page.select_option('#selLevel', next(o for o in lv if o['t'].startswith('-55kg'))['v'])
    await page.wait_for_timeout(wait)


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
            ver = (await page.eval_on_selector('#appVer', 'e=>e.textContent')).strip()
            print('라이브 버전:', ver)
            if ver != 'v27':
                fails.append(f'라이브 버전이 v27이 아님({ver})')
            sw = await page.evaluate("async () => (await (await fetch('./sw.js?t=' + Date.now())).text()).match(/judo-predictor-v\\d+/)[0]")
            print('sw 캐시:', sw)
            if sw != 'judo-predictor-v27':
                fails.append(f'sw 캐시가 v27이 아님({sw})')

            # ---------- 대진표 ----------
            print('\n[1] 제주컵(529) 남중 -55kg — 실제 시합 영상 배지')
            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1400)
            await pick_level(page, '529')
            bi = await page.evaluate("""() => {
              const cards = Array.from(document.querySelectorAll('#bracketScroll .match'));
              const out = {cards: cards.length, withVid: 0, hrefs: [], search: 0};
              cards.forEach((c) => {
                const a = c.querySelector('.mvid');
                if (!a) return;
                out.withVid += 1;
                if (out.hrefs.length < 3) out.hrefs.push(a.href);
              });
              out.search = Array.from(document.querySelectorAll('a[href*="results?search_query"]')).length;
              return out;
            }""")
            print('  카드', bi['cards'], '| 영상 배지', bi['withVid'], '| 검색 링크', bi['search'])
            for h in bi['hrefs']:
                print('   -', h)
            if bi['withVid'] < 10:
                fails.append(f'라이브 대진표에 영상 배지가 부족({bi["withVid"]})')
            for h in bi['hrefs']:
                if not YT.match(h):
                    fails.append(f'라이브 영상 href 형식 이상({h})')
            if bi['search']:
                fails.append(f'유튜브 일반 검색 링크가 남아 있음({bi["search"]})')

            await page.evaluate("""() => { const w = document.querySelector('#bracketScroll');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 120); }""")
            await page.wait_for_timeout(400)
            os.makedirs(os.path.dirname(SHOT), exist_ok=True)
            await page.screenshot(path=SHOT)
            print('  스크린샷:', SHOT)

            # ---------- 1:1 ----------
            print('\n[2] 1:1 매치업 — 최근 실제 시합 영상')
            await page.click('.tabbtn[data-tab="matchup"]')
            await page.wait_for_timeout(700)
            await page.evaluate("""() => { state.A = '55558'; state.B = '53479';
                refreshPickCard('A'); refreshPickCard('B'); runMatchup(); }""")
            await page.wait_for_timeout(2200)
            pv = await page.evaluate("""() => ({
                aHidden: document.querySelector('#pickAVideo').classList.contains('hidden'),
                aHref: document.querySelector('#pickAVideo').getAttribute('href') || '',
                aText: document.querySelector('#pickAVideo').innerText.replace(/\\s+/g, ' ').trim(),
                search: document.querySelectorAll('a[href*="results?search_query"]').length})""")
            print('  A:', pv['aHidden'], pv['aText'], pv['aHref'][:70])
            if pv['aHidden'] or not YT.match(pv['aHref']):
                fails.append(f'1:1 영상 버튼 이상({pv["aHidden"]}, {pv["aHref"]})')
            if '최근 시합 영상' not in pv['aText']:
                fails.append(f'1:1 버튼 문구가 아님({pv["aText"]})')
            if pv['search']:
                fails.append('1:1에 유튜브 검색 링크가 남아 있음')

            # ---------- 선수 상세 ----------
            print('\n[3] 선수 상세 — 최근 시합 영상 목록')
            await page.click('.tabbtn[data-tab="db"]')
            await page.wait_for_timeout(800)
            await page.evaluate("async () => { await openPlayer('55558'); }")
            await page.wait_for_timeout(1600)
            det = await page.evaluate("""() => ({
                n: document.querySelectorAll('#dbDetail .video-real').length,
                hrefs: Array.from(document.querySelectorAll('#dbDetail .video-real')).map((a) => a.getAttribute('href')),
                txt: Array.from(document.querySelectorAll('#dbDetail .video-real')).map((a) => a.innerText.replace(/\\s+/g, ' ').trim())})""")
            print('  영상', det['n'])
            for t in det['txt']:
                print('   -', t)
            if det['n'] < 1:
                fails.append('선수 상세에 영상 목록이 없음')
            for h in det['hrefs']:
                if not YT.match(h):
                    fails.append(f'상세 영상 href 형식 이상({h})')
            await page.evaluate("() => { const b = document.querySelector('#dbDetail .btn.sec'); if (b) b.click(); }")
            await page.wait_for_timeout(400)

            # ---------- 영상 없는 대회 ----------
            print('\n[4] 영상 데이터가 없는 대회(527) — 영상 버튼 0개')
            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(900)
            await pick_level(page, '527', wait=2600)
            n527 = await page.evaluate("""() => ({
                cards: document.querySelectorAll('#bracketScroll .match').length,
                vid: document.querySelectorAll('#bracketScroll .mvid').length,
                search: document.querySelectorAll('a[href*="results?search_query"]').length})""")
            print('  카드', n527['cards'], '| 영상 배지', n527['vid'], '| 검색', n527['search'])
            if n527['vid'] or n527['search']:
                fails.append(f'영상 없는 대회인데 영상 버튼이 뜸({n527})')

            # ---------- 오버플로·에러 ----------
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
    except Exception as e:  # noqa: BLE001
        fails.append(f'예외: {e}')
    print('\n결과:', '전체 통과' if not fails else '실패 — ' + '; '.join(fails))
    sys.exit(0 if not fails else 1)


if __name__ == '__main__':
    asyncio.run(main())
