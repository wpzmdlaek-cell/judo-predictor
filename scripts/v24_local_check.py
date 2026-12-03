# -*- coding: utf-8 -*-
"""v24 로컬 화면 검증 — 로컬 서버 390×844.

 1) 버전 v24
 2) 🏫 우리 학교 모아보기: 529 제주컵에서 '도개중학교' → 전 종별·전 체급 21명,
    상태(준우승·탈락 등)·다음(마지막) 상대·예상 승률이 보이고, 줄을 누르면 그 체급 대진표 +
    그 선수의 필승 서포트로 이동
 3) 🖼️ 공략 카드 이미지 저장: 다운로드 파일명 '{선수}_필승공략카드.png' · PNG 1080px 폭
 4) ⚡ 다크호스: 대진표·서포트 카드·1:1 선수 이름 옆 배지(정태후 = 최근 1년 26승5패 84%)
 5) 🎥 시합 영상 검색: 1:1 선수 카드·선수 상세의 유튜브 검색 링크(target=_blank rel=noopener noreferrer)
 6) 콘솔/페이지 에러 0 · 가로 오버플로 0px
스크린샷: downloads/judo_v24_school_local.png · judo_v24_card_features_local.png · judo_v24_card.png

사용: python3 scripts/v24_local_check.py [--port 8794]
"""
import argparse
import asyncio
import os
import subprocess
import sys
import time

from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT_SCHOOL = '/workspace/downloads/judo_v24_school_local.png'
SHOT_FEAT = '/workspace/downloads/judo_v24_card_features_local.png'
SHOT_CARD = '/workspace/downloads/judo_v24_card.png'


async def wait_rows(page, n=21, timeout=20000):
    """학교 선수 줄이 n개 이상 그려질 때까지 (선수 상세 프리로드 포함)"""
    end = time.time() + timeout / 1000
    while time.time() < end:
        c = await page.evaluate("() => document.querySelectorAll('.school-row').length")
        if c >= n:
            return c
        await page.wait_for_timeout(300)
    return await page.evaluate("() => document.querySelectorAll('.school-row').length")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8794)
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
            if ver.strip() != 'v24':
                fails.append(f'버전이 v24이 아님({ver})')

            await page.click('.tabbtn[data-tab="bracket"]')
            await page.wait_for_timeout(1200)
            await page.select_option('#selTournament', '529')
            await page.wait_for_timeout(900)

            async def pick_div(part):
                dv = await page.eval_on_selector_all('#selDivision option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
                await page.select_option('#selDivision', next(o for o in dv if part in o['t'])['v'])
                await page.wait_for_timeout(1000)

            async def pick_level(part):
                lv = await page.eval_on_selector_all('#selLevel option', 'a=>a.map(o=>({v:o.value,t:o.textContent}))')
                o = next(x for x in lv if x['t'].startswith(part + 'kg'))
                await page.select_option('#selLevel', o['v'])
                await page.wait_for_timeout(2600)

            await pick_div('남자중학부')
            await pick_level('-55')

            # ---------- 1) 우리 학교 모아보기 ----------
            await page.click('#schoolInput')
            await page.wait_for_timeout(3000)
            hint = await page.eval_on_selector('#schoolHint', 'e=>e.textContent')
            print('\n[우리 학교 모아보기] 힌트:', hint)
            await page.fill('#schoolInput', '도개중학교')
            n = await wait_rows(page, 21, 25000)
            print('  도개중학교 줄:', n)
            if n != 21:
                fails.append(f'도개중학교 선수가 21명이 아님({n})')
            srows = await page.evaluate("""() => Array.from(document.querySelectorAll('.school-row')).map((r) => ({
                lv: (r.querySelector('.sl-lv')?.innerText || '').trim(),
                nm: (r.querySelector('.sl-nm')?.innerText || '').trim(),
                sub: (r.querySelector('.sl-sub')?.innerText || '').trim(),
                st: (r.querySelector('.sl-state')?.innerText || '').trim(),
                cls: r.querySelector('.sl-state')?.className || ''}))""")
            for r in srows[:6]:
                print(f"   - {r['lv']:<6} {r['nm']:<5} {r['st']:<8} | {r['sub']}")
            print('  합계:', (await page.eval_on_selector('.school-sum', 'e=>e.innerText')).replace('\n', ' '))
            divs = await page.evaluate("() => Array.from(document.querySelectorAll('.school-div')).map(d=>d.innerText)")
            print('  종별:', divs)
            if '남자중학부' not in divs or '여자중학부' not in divs:
                fails.append(f'종별 구분이 남자·여자중학부를 모두 보여 주지 않음({divs})')
            pack = next((r for r in srows if r['nm'] == '박준현'), None)
            if not pack:
                fails.append('도개중학교 박준현 줄이 없음')
            else:
                if pack['st'] != '🥈 준우승':
                    fails.append(f"박준현 상태가 준우승이 아님({pack['st']})")
                if '결승' not in pack['sub'] or '62%' not in pack['sub']:
                    fails.append(f"박준현 마지막 상대·예측 승률이 이상함({pack['sub']})")
            if not any(r['st'] in ('🥉 동메달', '8강 탈락', '16강 탈락', '32강 탈락', '64강 탈락', '🥈 준우승')
                       for r in srows):
                fails.append('상태 배지가 하나도 표시되지 않음')

            # 화면 스크롤 · 학교 카드/전체 스크린샷
            os.makedirs(os.path.dirname(SHOT_SCHOOL), exist_ok=True)
            await page.evaluate("""() => { const w = document.querySelector('#schoolCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 90); }""")
            await page.wait_for_timeout(400)
            await page.screenshot(path=SHOT_SCHOOL)
            print('  스크린샷:', SHOT_SCHOOL)

            # 줄 클릭 → 그 체급 대진표 + 필승 서포트
            clicked = await page.evaluate("""() => {
                const rows = Array.from(document.querySelectorAll('.school-row'));
                const r = rows.find((x) => (x.querySelector('.sl-nm')?.innerText || '').includes('박준현'));
                if (!r) return null;
                const t = r.querySelector('.sl-lv').innerText;
                r.click(); return t; }""")
            await page.wait_for_timeout(3200)
            jump = await page.evaluate("""() => ({
                div: document.querySelector('#selDivision').selectedOptions[0]?.textContent || '',
                lv: document.querySelector('#selLevel').selectedOptions[0]?.textContent || '',
                sup: document.querySelector('#supBody .sup-who b')?.innerText || '',
                state: document.querySelector('#supBody .sup-state')?.innerText || '',
                cardTop: Math.round(document.querySelector('#supportCard').getBoundingClientRect().top)})""")
            print('  줄 클릭 →', clicked, '|', jump)
            if '남자중학부' not in jump['div'] or not jump['lv'].startswith('-55kg'):
                fails.append(f'학교 줄 클릭이 -55kg 대진표로 이동하지 않음({jump})')
            if '박준현' not in jump['sup'] or '준우승' not in jump['state']:
                fails.append(f'학교 줄 클릭이 박준현 필승 서포트로 이어지지 않음({jump})')

            # ---------- 2) ⚡ 다크호스 + 공략 카드 저장 ----------
            await page.fill('#supInput', '정태후')
            await page.wait_for_timeout(1200)
            sup = await page.evaluate("""() => ({
                who: document.querySelector('#supBody .sup-who b')?.innerText || '',
                badge: document.querySelector('#supBody .sup-who .dh-badge')?.getAttribute('title') || '',
                actions: !document.querySelector('#supActions').classList.contains('hidden')})""")
            print('\n[다크호스] 서포트 머리:', sup)
            if '⚡' not in sup['who']:
                fails.append('서포트 카드 선수 이름 옆 ⚡ 배지가 없음')
            if '26승5패' not in sup['badge'] or '통산 68%' not in sup['badge']:
                fails.append(f'다크호스 설명이 예상과 다름({sup["badge"]})')
            if not sup['actions']:
                fails.append('공략 카드 저장 버튼이 보이지 않음')

            bracket_badges = await page.evaluate("""() => ({
                cards: document.querySelectorAll('#bracket .match').length,
                badges: document.querySelectorAll('#bracket .dh-badge').length})""")
            print('  대진표 배지:', bracket_badges)
            if bracket_badges['badges'] < 1:
                fails.append('대진표에 ⚡ 배지가 없음')

            async with page.expect_download() as dl:
                await page.click('#supSaveImg')
            d = await dl.value
            print('  다운로드 파일명:', d.suggested_filename)
            if d.suggested_filename != '정태후_필승공략카드.png':
                fails.append(f'공략 카드 파일명이 다름({d.suggested_filename})')
            await d.save_as(SHOT_CARD)
            from PIL import Image
            im = Image.open(SHOT_CARD)
            print('  카드 이미지:', im.size, os.path.getsize(SHOT_CARD), 'bytes')
            if im.size[0] != 1080:
                fails.append(f'공략 카드 폭이 1080이 아님({im.size})')
            if im.size[1] < 900:
                fails.append(f'공략 카드가 너무 짧음({im.size})')

            # 서포트 카드 전체(배지 + 저장 버튼) — 나중에 1:1 화면과 합성
            await page.evaluate("""() => { const w = document.querySelector('#supportCard');
                window.scrollTo(0, w.getBoundingClientRect().top + window.scrollY - 90); }""")
            await page.wait_for_timeout(400)
            await page.locator('#supportCard').screenshot(path='/tmp/v24_support_card.png')

            # ---------- 3) 1:1 ⚡ + 🎥 ----------
            await page.evaluate("""() => { const r = document.querySelector('#supBody .sup-row.tap'); if (r) r.click(); }""")
            await page.wait_for_timeout(2600)
            m = await page.evaluate("""() => ({
                tab: document.querySelector('#tab-matchup').classList.contains('active'),
                a: document.querySelector('#pickAName')?.innerText || '',
                b: document.querySelector('#pickBName')?.innerText || '',
                badgeA: document.querySelector('#pickAName .dh-badge')?.getAttribute('title') || '',
                va: {href: document.querySelector('#pickAVideo')?.href || '',
                     hidden: document.querySelector('#pickAVideo')?.classList.contains('hidden'),
                     target: document.querySelector('#pickAVideo')?.getAttribute('target') || '',
                     rel: document.querySelector('#pickAVideo')?.getAttribute('rel') || ''},
                vb: {href: document.querySelector('#pickBVideo')?.href || '',
                     hidden: document.querySelector('#pickBVideo')?.classList.contains('hidden'),
                     target: document.querySelector('#pickBVideo')?.getAttribute('target') || '',
                     rel: document.querySelector('#pickBVideo')?.getAttribute('rel') || ''}})""")
            print('  1:1 선수 카드:', m)
            if not m['tab'] or '정태후' not in m['a']:
                fails.append(f'1:1로 이동하지 않음({m})')
            if '⚡' not in m['a']:
                fails.append('1:1 선수 이름 옆 ⚡ 배지가 없음')
            if m['va']['hidden'] or m['vb']['hidden']:
                fails.append('1:1 시합 영상 버튼이 숨겨져 있음')
            for who, v in (('A', m['va']), ('B', m['vb'])):
                if 'youtube.com/results?search_query=' not in v['href']:
                    fails.append(f'{who} 시합 영상 링크가 유튜브 검색이 아님({v["href"]})')
                if v['target'] != '_blank' or 'noopener' not in v['rel'] or 'noreferrer' not in v['rel']:
                    fails.append(f'{who} 시합 영상 링크 target/rel이 다름({v["target"]}/{v["rel"]})')
            if '%EC%9C%A0%EB%8F%84' not in m['va']['href']:
                fails.append('유튜브 검색어에 유도가 들어가지 않음')

            # 1:1 화면 위쪽(A/B 카드 + 영상 버튼) 캡처
            await page.evaluate('() => window.scrollTo(0, 0)')
            await page.wait_for_timeout(500)
            await page.screenshot(path='/tmp/v24_matchup_top.png', clip={'x': 0, 'y': 88, 'width': 390, 'height': 330})

            # ---------- 4) 선수 상세 🎥 ----------
            await page.click('.tabbtn[data-tab="db"]')
            await page.wait_for_timeout(800)
            await page.fill('#dbSearch', '정태후')
            await page.wait_for_timeout(900)
            await page.click('#dbList .p-row')
            await page.wait_for_timeout(1600)
            det = await page.evaluate("""() => { const a = document.querySelector('#dbDetail .video-search');
                return a ? {href: a.href, target: a.target, rel: a.rel, txt: a.innerText.replace(/\\n/g, ' ')} : null; }""")
            print('  선수 상세 영상 버튼:', det)
            if not det or 'youtube.com/results?search_query=' not in det['href']:
                fails.append('선수 상세에 유튜브 시합 영상 버튼이 없음')
            elif det['target'] != '_blank' or 'noopener' not in det['rel']:
                fails.append(f'선수 상세 영상 버튼 target/rel이 다름({det})')
            await page.evaluate("""() => { const a = document.querySelector('#dbDetail .video-search');
                if (a) window.scrollTo(0, a.getBoundingClientRect().top + window.scrollY - 120); }""")
            await page.wait_for_timeout(400)
            await page.screenshot(path='/tmp/v24_detail_video.png')

            # 공략 카드 + 1:1 헤더 합성 (한 장에 4기능 확인용)
            try:
                from PIL import Image as PImage
                card = PImage.open('/tmp/v24_support_card.png').convert('RGB')
                top = PImage.open('/tmp/v24_matchup_top.png').convert('RGB')
                w = max(card.width, top.width)
                pad = 24
                out = PImage.new('RGB', (w + pad * 2, card.height + top.height + pad * 3), (7, 12, 22))
                out.paste(top, ((w - top.width) // 2 + pad, pad))
                out.paste(card, ((w - card.width) // 2 + pad, top.height + pad * 2))
                out.save(SHOT_FEAT)
                print('  특징 합성 스크린샷:', SHOT_FEAT, out.size)
            except Exception as e:
                fails.append(f'특징 스크린샷 합성 실패({e})')

            # ---------- 5) 가로 오버플로 · 에러 ----------
            ov = await page.evaluate("""() => ({
                doc: document.documentElement.scrollWidth, win: window.innerWidth,
                school: (() => { const s = document.querySelector('#schoolCard');
                    return s ? [s.scrollWidth, s.clientWidth] : [0, 0]; })(),
                sup: (() => { const s = document.querySelector('#supportCard');
                    return s ? [s.scrollWidth, s.clientWidth] : [0, 0]; })()})""")
            print('\n가로 폭:', ov)
            if ov['doc'] > ov['win']:
                fails.append(f'가로 오버플로 {ov["doc"] - ov["win"]}px')
            if ov['school'][0] > ov['school'][1]:
                fails.append(f'학교 카드 가로 넘침 {ov["school"]}')
            if ov['sup'][0] > ov['sup'][1]:
                fails.append(f'서포트 카드 가로 넘침 {ov["sup"]}')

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
