# -*- coding: utf-8 -*-
"""v24 라이브 검증 — https://wpzmdlaek-cell.github.io/judo-predictor/ (390×844).

 1) 라이브 버전 v24 · sw.js 캐시 judo-predictor-v24
 2) 🏫 우리 학교 모아보기: 2026 제주컵(529) '도개중학교' 21명 → downloads/judo_v24_school.png
 3) ⚡ 다크호스 + 🖼️ 공략 카드 저장 + 🎥 시합 영상 검색 → downloads/judo_v24_card_features.png
    (공략 카드 실물은 downloads/judo_v24_card.png)
 4) 다운로드 파일명 '{선수}_필승공략카드.png' · PNG 1080px 폭
 5) 1:1·선수 상세 유튜브 검색 링크 target/rel
 6) 콘솔/페이지 에러 0 · 가로 오버플로 0px

사용: python3 scripts/v24_live_check.py [--url ...]
"""
import argparse
import asyncio
import os
import sys
import time

from playwright.async_api import async_playwright

URL = 'https://wpzmdlaek-cell.github.io/judo-predictor/'
SHOT_SCHOOL = '/workspace/downloads/judo_v24_school.png'
SHOT_FEAT = '/workspace/downloads/judo_v24_card_features.png'
SHOT_CARD = '/workspace/downloads/judo_v24_card.png'


async def wait_rows(page, n=21, timeout=30000):
    end = time.time() + timeout / 1000
    while time.time() < end:
        c = await page.evaluate("() => document.querySelectorAll('.school-row').length")
        if c >= n:
            return c
        await page.wait_for_timeout(350)
    return await page.evaluate("() => document.querySelectorAll('.school-row').length")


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
            if ver.strip() != 'v24':
                fails.append(f'라이브 버전이 v24이 아님({ver})')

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

            # ---------- 1) 학교 모아보기 ----------
            await page.click('#schoolInput')
            await page.wait_for_timeout(3500)
            await page.fill('#schoolInput', '도개중학교')
            n = await wait_rows(page, 21, 35000)
            srows = await page.evaluate("""() => Array.from(document.querySelectorAll('.school-row')).map((r) => ({
                lv: (r.querySelector('.sl-lv')?.innerText || '').trim(),
                nm: (r.querySelector('.sl-nm')?.innerText || '').trim(),
                sub: (r.querySelector('.sl-sub')?.innerText || '').trim(),
                st: (r.querySelector('.sl-state')?.innerText || '').trim()}))""")
            print('도개중학교 줄:', n)
            for r in srows[:8]:
                print(f"  - {r['lv']:<6} {r['nm']:<5} {r['st']:<8} | {r['sub']}")
            if n != 21:
                fails.append(f'도개중학교 선수가 21명이 아님({n})')
            if not any(r['nm'] == '박준현' and r['st'] == '🥈 준우승' for r in srows):
                fails.append('박준현 준우승 줄이 없음')
            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 90); }""")
            await page.wait_for_timeout(600)
            await page.screenshot(path=SHOT_SCHOOL)
            print('스크린샷:', SHOT_SCHOOL)

            # ---------- 2) 다크호스 + 공략 카드 ----------
            await page.fill('#supInput', '정태후')
            await page.wait_for_timeout(1500)
            sup = await page.evaluate("""() => ({
                who: document.querySelector('#supBody .sup-who b')?.innerText || '',
                badge: document.querySelector('#supBody .sup-who .dh-badge')?.getAttribute('title') || '',
                actions: !document.querySelector('#supActions').classList.contains('hidden')})""")
            print('다크호스 서포트:', sup)
            if '⚡' not in sup['who']:
                fails.append('서포트 카드 ⚡ 배지가 없음')
            if '다크호스' not in sup['badge']:
                fails.append(f"다크호스 설명이 없음({sup['badge']})")
            if not sup['actions']:
                fails.append('공략 카드 저장 버튼이 없음')

            async with page.expect_download() as dl:
                await page.click('#supSaveImg')
            d = await dl.value
            print('다운로드:', d.suggested_filename)
            if d.suggested_filename != '정태후_필승공략카드.png':
                fails.append(f'파일명이 다름({d.suggested_filename})')
            await d.save_as(SHOT_CARD)
            from PIL import Image
            im = Image.open(SHOT_CARD)
            print('공략 카드:', im.size, os.path.getsize(SHOT_CARD))
            if im.size[0] != 1080:
                fails.append(f'카드 폭이 1080이 아님({im.size})')

            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 90); }""")
            await page.wait_for_timeout(500)
            await page.locator('#supportCard').screenshot(path='/tmp/v24_live_support.png')

            # ---------- 3) 1:1 ⚡ + 🎥 ----------
            await page.evaluate("""() => { const r = document.querySelector('#supBody .sup-row.tap'); if (r) r.click(); }""")
            await page.wait_for_timeout(3000)
            m = await page.evaluate("""() => ({
                tab: document.querySelector('#tab-matchup').classList.contains('active'),
                a: document.querySelector('#pickAName')?.innerText || '',
                va: {href: document.querySelector('#pickAVideo')?.href || '',
                     hidden: document.querySelector('#pickAVideo')?.classList.contains('hidden'),
                     target: document.querySelector('#pickAVideo')?.getAttribute('target') || '',
                     rel: document.querySelector('#pickAVideo')?.getAttribute('rel') || ''}})""")
            print('1:1:', m)
            if not m['tab'] or '정태후' not in m['a'] or '⚡' not in m['a']:
                fails.append(f'1:1로 이동·⚡ 표시 실패({m})')
            if m['va']['hidden'] or 'youtube.com/results?search_query=' not in m['va']['href']:
                fails.append(f'1:1 시합 영상 버튼 이상({m["va"]})')
            if m['va']['target'] != '_blank' or 'noopener' not in m['va']['rel']:
                fails.append(f'1:1 영상 링크 target/rel 이상({m["va"]})')
            await page.evaluate('() => window.scrollTo(0, 0)')
            await page.wait_for_timeout(500)
            await page.screenshot(path='/tmp/v24_live_top.png', clip={'x': 0, 'y': 88, 'width': 390, 'height': 330})

            # ---------- 4) 선수 상세 🎥 ----------
            await page.click('.tabbtn[data-tab="db"]')
            await page.wait_for_timeout(900)
            await page.fill('#dbSearch', '정태후')
            await page.wait_for_timeout(1000)
            await page.click('#dbList .p-row')
            await page.wait_for_timeout(1800)
            det = await page.evaluate("""() => { const a = document.querySelector('#dbDetail .video-search');
                return a ? {href: a.href, target: a.target, rel: a.rel} : null; }""")
            print('선수 상세 영상:', det)
            if not det or 'youtube.com/results?search_query=' not in det['href'] or det['target'] != '_blank':
                fails.append(f'선수 상세 영상 버튼 이상({det})')

            # ---------- 합성 스크린샷 ----------
            try:
                from PIL import Image as PImage
                card = PImage.open('/tmp/v24_live_support.png').convert('RGB')
                top = PImage.open('/tmp/v24_live_top.png').convert('RGB')
                w = max(card.width, top.width)
                pad = 24
                out = PImage.new('RGB', (w + pad * 2, card.height + top.height + pad * 3), (7, 12, 22))
                out.paste(top, ((w - top.width) // 2 + pad, pad))
                out.paste(card, ((w - card.width) // 2 + pad, top.height + pad * 2))
                out.save(SHOT_FEAT)
                print('스크린샷:', SHOT_FEAT, out.size)
            except Exception as e:
                fails.append(f'합성 실패({e})')

            ov = await page.evaluate('() => document.documentElement.scrollWidth - window.innerWidth')
            print('가로 오버플로:', ov, 'px')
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
