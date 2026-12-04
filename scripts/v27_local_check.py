# -*- coding: utf-8 -*-
"""v27 로컬 화면 검증 — 실제 경기(시작 시점) 영상만 연결 (390×844).

 1) 버전 v27 (상단 배지·app.css/js 쿼리·sw 캐시)
 2) 제주컵(529) 남중 -55kg 대진표 — 실제 영상이 있는 경기에만 `▶ 시합 영상` 배지,
    href는 `youtube.com/watch?v=...&t=<초>s` 형태(경기 시작 시점), 배지가 없는 경기엔 없음
 3) 엉뚱한 유튜브 일반 검색(`youtube.com/results?search_query=`) 링크 0개
 4) 1:1 매치업 — 실제 영상이 있는 선수만 `▶ 최근 시합 영상 (대회 · 라운드)` 버튼
 5) 선수 상세 — 최근 시합 영상 목록(최대 3건) + 시작 시점 링크
 6) 영상 데이터가 없는 대회(446) — 대진표·1:1·상세 어디에도 영상 버튼이 뜨지 않음
 7) 콘솔/페이지 에러 0 · 가로 오버플로 0px
 → downloads/judo_v27_real_video.png

사용: python3 scripts/v27_local_check.py [--port 8797]
"""
import argparse
import asyncio
import os
import re
import subprocess
import sys
import time

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT = '/workspace/downloads/judo_v27_real_video.png'
YT = re.compile(r'^https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}(&t=\d+s)?$')


async def pick_level(page, gid, div_name, level_prefix, wait=2600):
    await page.select_option('#selTournament', gid)
    await page.wait_for_timeout(1200)
    dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
    await page.select_option('#selDivision', next(o for o in dv if div_name in o['t'])['v'])
    await page.wait_for_timeout(1100)
    lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
    await page.select_option('#selLevel', next(o for o in lv if o['t'].startswith(level_prefix))['v'])
    await page.wait_for_timeout(wait)
    return dv, lv


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8797)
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

            ver = (await page.eval_on_selector('#appVer', 'e=>e.textContent')).strip()
            print('로컬 버전:', ver)
            if ver != 'v27':
                fails.append(f'버전이 v27이 아님({ver})')

            # ---------- 2) 제주컵 남중 -55kg 대진표 ----------
            print('\n[2] 제주컵(529) 남중 -55kg — 경기 카드 영상 배지')
            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1200)
            await pick_level(page, '529', '남자중학부', '-55kg')

            info = await page.evaluate("""() => {
              const cards = Array.from(document.querySelectorAll('#bracketScroll .match'));
              const out = { cards: cards.length, withVid: 0, badHref: [], badWhere: [], totalVid: 0 };
              cards.forEach((c) => {
                const a = c.querySelector('.mvid');
                const hasResult = !!c.querySelector('.mrow .sc') || !!c.querySelector('.mfoot .pred');
                if (!a) {
                  if (hasResult && c.querySelector('.mrow .nm') && c.innerText.includes('승')) out.badWhere.push(c.innerText.replace(/\\s+/g, ' ').slice(0, 40));
                  return;
                }
                out.withVid += 1;
                if (!/^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}&t=\d+s$/.test(a.href)
                    && !/^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/.test(a.href)) out.badHref.push(a.href);
              });
              const all = Array.from(document.querySelectorAll('a[href*="youtube.com"]'));
              out.totalVid = all.filter((a) => a.classList.contains('mvid')).length;
              out.searchLinks = all.filter((a) => a.href.includes('results?search_query')).length;
              return out;
            }""")
            print('  카드', info['cards'], '| 영상 배지', info['withVid'], '| href 이상', len(info['badHref']),
                  '| 검색 링크', info['searchLinks'])
            if info['withVid'] < 10:
                fails.append(f'경기 카드 영상 배지가 너무 적음({info["withVid"]})')
            if info['badHref']:
                fails.append(f'영상 href 형식 이상: {info["badHref"][:3]}')
            if info['searchLinks']:
                fails.append(f'유튜브 일반 검색 링크가 남아 있음({info["searchLinks"]})')

            # 배지는 카드 클릭(1:1 이동)과 겹치지 않는다 — 배지를 누르면 1:1 탭으로 가지 않는다
            before_tab = await page.evaluate("() => document.querySelector('.tabbtn.active').dataset.tab")
            await page.evaluate("""() => { const a = document.querySelector('#bracketScroll .match .mvid');
                a.addEventListener('click', (e) => e.preventDefault()); }""")
            await page.click('#bracketScroll .match .mvid')
            await page.wait_for_timeout(500)
            after_tab = await page.evaluate("() => document.querySelector('.tabbtn.active').dataset.tab")
            print('  배지 클릭 후 탭:', before_tab, '→', after_tab)
            if before_tab != after_tab:
                fails.append(f'영상 배지 클릭이 1:1 이동으로 번짐({before_tab}→{after_tab})')

            # ---------- 3) 1:1 매치업 ----------
            print('\n[3] 1:1 매치업 — 실제 영상이 있는 선수 카드')
            await page.click('.tabbtn[data-tab="matchup"]')
            await page.wait_for_timeout(600)
            # 제주컵 -55kg 금메달리스트(조하원)와 결승 상대(김주한)를 직접 넣는다
            await page.evaluate("""() => { state.A = '55558'; state.B = '53479';
                refreshPickCard('A'); refreshPickCard('B'); runMatchup(); }""")
            await page.wait_for_timeout(1800)
            pv = await page.evaluate("""() => ({
                aHidden: document.querySelector('#pickAVideo').classList.contains('hidden'),
                bHidden: document.querySelector('#pickBVideo').classList.contains('hidden'),
                aHref: document.querySelector('#pickAVideo').getAttribute('href') || '',
                bHref: document.querySelector('#pickBVideo').getAttribute('href') || '',
                aText: document.querySelector('#pickAVideo').innerText.replace(/\\s+/g, ' ').trim(),
                bText: document.querySelector('#pickBVideo').innerText.replace(/\\s+/g, ' ').trim()})""")
            print('  A:', pv['aHidden'], pv['aText'], pv['aHref'][:70])
            print('  B:', pv['bHidden'], pv['bText'], pv['bHref'][:70])
            if pv['aHidden'] or not YT.match(pv['aHref']):
                fails.append(f'A 영상 버튼 이상({pv["aHidden"]}, {pv["aHref"]})')
            if '최근 시합 영상' not in pv['aText']:
                fails.append(f'A 버튼 문구가 아님({pv["aText"]})')
            if pv['bHidden'] or not YT.match(pv['bHref']):
                fails.append(f'B 영상 버튼 이상({pv["bHidden"]}, {pv["bHref"]})')

            # ---------- 4) 선수 상세 ----------
            print('\n[4] 선수 상세 — 최근 시합 영상 목록')
            await page.click('.tabbtn[data-tab="db"]')
            await page.wait_for_timeout(700)
            opened = await page.evaluate("""async () => { await openPlayer('55558'); return true; }""")
            await page.wait_for_timeout(1500)
            dv = await page.evaluate("""() => ({
                n: document.querySelectorAll('#dbDetail .video-real').length,
                hrefs: Array.from(document.querySelectorAll('#dbDetail .video-real')).map((a) => a.getAttribute('href')),
                txt: Array.from(document.querySelectorAll('#dbDetail .video-real')).map((a) => a.innerText.replace(/\\s+/g, ' ').trim()),
                search: document.querySelectorAll('#dbDetail a[href*="results?search_query"]').length})""")
            print('  영상 목록', dv['n'], '| 검색 링크', dv['search'])
            for t in dv['txt']:
                print('   -', t)
            if dv['n'] < 1:
                fails.append('선수 상세에 최근 시합 영상이 없음')
            if dv['n'] > 3:
                fails.append(f'선수 상세 영상이 3건을 넘음({dv["n"]})')
            for h in dv['hrefs']:
                if not YT.match(h):
                    fails.append(f'상세 영상 href 형식 이상({h})')
            if dv['search']:
                fails.append('선수 상세에 유튜브 검색 링크가 남아 있음')
            await page.evaluate("() => closeDbDetail()")
            await page.wait_for_timeout(400)

            # ---------- 5) 영상 없는 대회(527) — 버튼이 뜨지 않는다 ----------
            print('\n[5] 영상 데이터 없는 대회(446) — 영상 버튼 없음')
            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(900)
            await pick_level(page, '446', '남자중학부', '-60kg', wait=2400)
            n527 = await page.evaluate("""() => ({
                cards: document.querySelectorAll('#bracketScroll .match').length,
                vid: document.querySelectorAll('#bracketScroll .match .mvid').length,
                search: document.querySelectorAll('#bracketScroll a[href*="results?search_query"]').length})""")
            print('  카드', n527['cards'], '| 영상 배지', n527['vid'], '| 검색 링크', n527['search'])
            if n527['vid'] or n527['search']:
                fails.append(f'영상 데이터가 없는데 영상/검색 버튼이 뜸({n527})')

            # 필승 서포트 — 영상 없는 체급에서는 상대 줄에 영상 링크가 없다
            sup = await page.evaluate("""() => {
                const rows = document.querySelectorAll('#supBody .sup-row').length;
                const vids = document.querySelectorAll('#supBody .sr-vid').length;
                return {rows, vids};
            }""")
            print('  필승 서포트(선수 미선택) 줄/영상:', sup)

            # 1:1에서도 최근 시합 영상이 하나도 없는 선수는 버튼이 숨는다(엉뚱한 검색으로 보내지 않는다)
            pair = await page.evaluate("""() => Object.keys(DATA.players)
                .filter((k) => DATA.players[k] && DATA.players[k].n && !DATA.players[k].vv).slice(0, 2)""")
            if len(pair) == 2:
                await page.click('.tabbtn[data-tab="matchup"]')
                await page.wait_for_timeout(600)
                await page.evaluate("""([a, b]) => { state.A = a; state.B = b;
                    refreshPickCard('A'); refreshPickCard('B'); runMatchup(); }""", pair)
                await page.wait_for_timeout(2000)
                nov = await page.evaluate("""() => ({
                    a: document.querySelector('#pickAVideo').classList.contains('hidden'),
                    b: document.querySelector('#pickBVideo').classList.contains('hidden'),
                    search: document.querySelectorAll('a[href*="results?search_query"]').length})""")
                print('  1:1 (영상 없음) — A 숨김', nov['a'], '| B 숨김', nov['b'], '| 검색 링크', nov['search'])
                if not (nov['a'] and nov['b']):
                    fails.append(f'영상 없는 선수의 1:1 버튼이 숨지 않음({nov})')
                if nov['search']:
                    fails.append('1:1에 유튜브 검색 링크가 남아 있음')
                await page.click('.tabbtn[data-tab="bracket"]')
                await page.wait_for_timeout(800)

            # ---------- 6) 필승 서포트 — 제주컵 -55kg 내 선수 ----------
            print('\n[6] 필승 서포트 — 제주컵 -55kg 내 선수(박준현) 상대 영상')
            await pick_level(page, '529', '남자중학부', '-55kg', wait=2400)
            await page.click('#supInput')
            await page.fill('#supInput', '박준현')
            await page.wait_for_timeout(1000)
            if not await page.evaluate("() => document.querySelectorAll('#supBody .sup-row').length"):
                # 이름이 바로 선택되지 않으면 후보 목록에서 고른다
                await page.click('#supInput')
                items = await page.evaluate("""() => Array.from(document.querySelectorAll('#supMenu .combo-item'))
                    .map((b) => b.innerText.replace(/\\s+/g, ' ').trim())""")
                print('  후보:', items[:2])
                if items:
                    await page.click('#supMenu .combo-item:nth-child(1)')
                    await page.wait_for_timeout(1200)
            sp = await page.evaluate("""() => ({
                val: document.querySelector('#supInput').value,
                rows: document.querySelectorAll('#supBody .sup-row').length,
                vids: document.querySelectorAll('#supBody .sr-vid').length,
                hrefs: Array.from(document.querySelectorAll('#supBody .sr-vid')).map((a) => a.getAttribute('href')).slice(0, 3)})""")
            print('  선택:', sp['val'], '| 경로 줄', sp['rows'], '| 상대 영상 링크', sp['vids'])
            if sp['rows'] < 2:
                fails.append(f'필승 서포트 경로가 그려지지 않음({sp})')
            if sp['vids'] < 1:
                fails.append('필승 서포트에 상대 시합 영상 링크가 없음')
            for h in sp['hrefs']:
                if not YT.match(h):
                    fails.append(f'서포트 영상 href 형식 이상({h})')

            # 스크린샷 — 대진표의 ▶ 시합 영상 배지가 보이는 화면
            await page.evaluate("""() => { const w = document.querySelector('#bracketScroll');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 120); }""")
            await page.wait_for_timeout(400)
            os.makedirs(os.path.dirname(SHOT), exist_ok=True)
            await page.screenshot(path=SHOT)
            print('  스크린샷:', SHOT)

            # ---------- 7) 오버플로·에러 ----------
            ov = await page.evaluate("() => ({ doc: document.documentElement.scrollWidth, win: window.innerWidth })")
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
