# -*- coding: utf-8 -*-
"""v22 검증 — 부전/기권 표시(전산망 확정) 수정.

1) 저장 데이터 불변식: 양쪽 다 실제 선수(번호 101+·이름 있음)인데 bye로 묶인 행이 0건인지
2) buildLiveLevel 단위: 전산망 API 행(제주컵 529 남중 -81kg 32강 105 황제율 vs 107 조영환 승(부전))이
   부전이 아니라 실제 대진(승자 R)으로 만들어지는지
3) 자리표시자(#0 불참자 vs 최윤) 행은 그대로 부전(자동 진출)인지
4) 대진표 트리 판정: -81kg 32강 카드가 '전산망 확정', -73kg 자리표시자 카드가 '부전 진출'인지
5) 전 체급 actualMedals(앱) ↔ 저장 메달(level.medals) 일치 건수

사용: python3 scripts/v22_bye_check.py
"""
import glob
import json
import os
import subprocess
import sys

import quickjs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAIL = []


def ok(cond, msg):
    print(('  OK   ' if cond else '  FAIL ') + msg)
    if not cond:
        FAIL.append(msg)


def notice(msg):
    print('  note ' + msg)


# ---------------------------------------------------------------- app.js 실행 컨텍스트
def src_all():
    return open(os.path.join(ROOT, 'app.js'), encoding='utf-8').read()


def fn_src(name):
    """app.js에서 함수 하나(중괄호 짝까지)를 잘라 온다."""
    src = src_all()
    i = src.index('function ' + name + '(')
    depth = 0
    j = src.index('{', i)
    k = j
    while k < len(src):
        if src[k] == '{':
            depth += 1
        elif src[k] == '}':
            depth -= 1
            if depth == 0:
                return src[i:k + 1]
        k += 1
    raise ValueError(name)


def build_ctx():
    """계산 구역(예측·대진표) + buildLiveLevel을 DOM 없이 돌리는 컨텍스트"""
    src = src_all()
    cut = src.index('/* ---------------------------------------------------------------- tab switching')
    ctx = quickjs.Context()
    ctx.eval('var window={scrollTo:function(){}}, location={hostname:"localhost"},'
             ' localStorage={getItem:function(){return null},setItem:function(){}},'
             ' document={querySelector:function(){return null},querySelectorAll:function(){return []},'
             'createElement:function(){return {}},addEventListener:function(){}};')
    ctx.eval(src[:cut])
    for name in ('buildLiveLevel', 'sdMethod', 'bracketSizeOf', 'roundOfSize', 'isNoShow',
                 'matchHasPlaceholder', 'isRealMatch', 'levelUpcoming', 'levelUnfinished',
                 'buildTree', 'actualMedals', 'modelMedals', 'todayStr'):
        ctx.eval(fn_src(name))
    players = json.load(open(os.path.join(ROOT, 'data/players.json'), encoding='utf-8'))
    ctx.set('__players', json.dumps(players, ensure_ascii=False))
    ctx.eval('DATA.players = JSON.parse(__players);')
    return ctx


def level_of(gid, div, code):
    d = json.load(open(os.path.join(ROOT, f'data/matches/{gid}/{div}.json'), encoding='utf-8'))
    return next(l for l in d['division']['levels'] if l['levelCode'] == code)


def is_placeholder(side):
    nm = str((side or {}).get('name') or '').strip()
    return nm.startswith('불참') or nm.startswith('미출전') or nm == '미정'


# ------------------------------------------------------------------------- 1) 데이터
def check_data():
    print('\n■ 1) 저장 데이터 — 양쪽 실제 선수인데 부전(bye)으로 묶인 행')
    broken, real_rows, byebye = [], 0, 0
    for f in sorted(glob.glob(os.path.join(ROOT, 'data/matches/*/*.json'))):
        d = json.load(open(f, encoding='utf-8'))
        for lv in d['division']['levels']:
            for m in lv['matches']:
                L, R = m.get('left') or {}, m.get('right') or {}
                both = (L.get('num') and R.get('num') and int(L['num']) >= 101 and int(R['num']) >= 101
                        and not is_placeholder(L) and not is_placeholder(R))
                if not both:
                    continue
                real_rows += 1
                if m.get('bye') and m.get('winner'):
                    broken.append((os.path.basename(f), lv['levelName'], m['round'], m['matchIndex'],
                                   L['name'], R['name'], m.get('method')))
                if '부전' in str(m.get('method') or ''):
                    byebye += 1
    ok(not broken, f'부전으로 잘못 묶인 실제 대진 {len(broken)}건 (실제 대진 {real_rows}행 중)')
    for b in broken[:10]:
        print('        ', b)
    notice(f"양쪽 실제 선수의 '승(부전)' 대진 = {byebye}행 — 모두 실경기로 표시되어야 한다")


# --------------------------------------------------------------- 2) buildLiveLevel
def check_live_build(ctx):
    print('\n■ 2) buildLiveLevel — 전산망 API 행 처리')
    # 529 남중 -81kg 32강 실제 API 행 모양(g.LPlayerResultNm 등)
    games = [
        {'GameNum': '6', 'Round': '2', 'LPlayerNum': '105', 'RPlayerNum': '107',
         'LPlayerName': '황제율', 'RPlayerName': '조영환', 'LPlayerIDX': '42919', 'RPlayerIDX': '67511',
         'LPlayerResultNm': '', 'RPlayerResultNm': '승(부전)', 'LJumsu': '0', 'RJumsu': '10',
         'GameDay': '2026-12-03', 'GameTitleIDX': '529'},
        {'GameNum': '7', 'Round': '2', 'LPlayerNum': '109', 'RPlayerNum': '111',
         'LPlayerName': '이상엽', 'RPlayerName': '최희찬', 'LPlayerIDX': 'x1', 'RPlayerIDX': '56462',
         'LPlayerResultNm': '', 'RPlayerResultNm': '승(부전)', 'LJumsu': '0', 'RJumsu': '10',
         'GameDay': '2026-12-03'},
        # 자리표시자(#0 불참자) vs 실제 선수 — 이건 부전(자동 진출)이 맞다
        {'GameNum': '18', 'Round': '2', 'LPlayerNum': '0', 'RPlayerNum': '143',
         'LPlayerName': '불참자', 'RPlayerName': '최윤', 'LPlayerIDX': '0', 'RPlayerIDX': '47561',
         'LPlayerResultNm': '', 'RPlayerResultNm': '승(부전)', 'LJumsu': '', 'RJumsu': '10',
         'GameDay': '2026-12-03'},
        # 4강 기권 — 승자가 기록되어 있고 양쪽 다 실제 선수
        {'GameNum': '40', 'Round': '5', 'LPlayerNum': '119', 'RPlayerNum': '159',
         'LPlayerName': '박진욱', 'RPlayerName': '전태영', 'LPlayerIDX': '44357', 'RPlayerIDX': '37157',
         'LPlayerResultNm': '승(기권)', 'RPlayerResultNm': '', 'LJumsu': '10', 'RJumsu': '0',
         'GameDay': '2026-12-03'},
    ]
    draw = [{'num': 105, 'idx': '42919', 'name': '황제율', 'team': '경민중학교'},
            {'num': 107, 'idx': '67511', 'name': '조영환', 'team': '옥천중학교'},
            {'num': 109, 'idx': 'x1', 'name': '이상엽', 'team': ''},
            {'num': 111, 'idx': '56462', 'name': '최희찬', 'team': ''},
            {'num': 143, 'idx': '47561', 'name': '최윤', 'team': ''},
            {'num': 119, 'idx': '44357', 'name': '박진욱', 'team': ''},
            {'num': 159, 'idx': '37157', 'name': '전태영', 'team': ''}]
    ctx.set('__g', json.dumps(games, ensure_ascii=False))
    ctx.set('__d', json.dumps(draw, ensure_ascii=False))
    out = json.loads(ctx.eval("""
      (function(){
        var lv = buildLiveLevel({code:'21001', name:'남자중학부'},
          {code:'21001008', name:'-81kg', rglidx:'1'}, JSON.parse(__g), 32, JSON.parse(__d));
        return JSON.stringify(lv.matches.map(function(m){
          return {g:m.gameNum, r:m.round, i:m.matchIndex, L:m.left.name, R:m.right.name,
                  w:m.winner, method:m.method, bye:!!m.bye};
        }));
      })()
    """))
    by_g = {m['g']: m for m in out}
    m6 = by_g.get(6)
    ok(m6 and not m6['bye'] and m6['w'] == 'R' and m6['L'] == '황제율' and m6['R'] == '조영환',
       f"105 황제율 vs 107 조영환 승(부전) → bye={m6 and m6['bye']}, 승자={m6 and m6['w']} (실경기)")
    m7 = by_g.get(7)
    ok(m7 and not m7['bye'] and m7['w'] == 'R',
       f"109 이상엽 vs 111 최희찬 승(부전) → bye={m7 and m7['bye']}, 승자={m7 and m7['w']} (실경기)")
    m18 = by_g.get(18)
    ok(m18 and m18['bye'] is True and m18['w'] == 'R',
       f"불참자(#0) vs 143 최윤 → bye={m18 and m18['bye']} (부전 진출 유지)")
    m40 = by_g.get(40)
    ok(m40 and not m40['bye'] and m40['method'] == '기권',
       f"4강 119 박진욱 vs 159 전태영 승(기권) → bye={m40 and m40['bye']}, method={m40 and m40['method']}")


# ------------------------------------------------------------------- 3) 대진표 트리
def check_tree(ctx):
    print('\n■ 3) 대진표 트리 판정 — 전산망 확정 vs 부전 진출')
    lv = level_of('529', '21001', '21001008')
    ctx.set('__lv', json.dumps(lv, ensure_ascii=False))
    out = json.loads(ctx.eval("""
      (function(){
        var lv = JSON.parse(__lv);
        var slots = buildTree(lv, {asOf:null});
        function at(r,i){ var s = slots[r-1][i]; if(!s) return null;
          var m = s.actual;
          return {L:s.left, R:s.right, actualBye: !!(m && m.bye), winner: s.winner,
                  predBye: !!(s.pred && s.pred.bye), predActual: !!(s.pred && s.pred.actual),
                  badge: (s.pred && s.pred.bye) ? (s.pred.none ? '부전·불참' : '부전 진출')
                        : ((m && !m.bye && s.left && s.right && m.winner) ? '전산망 확정' : '기타')};
        }
        return JSON.stringify({r2_1: at(2,1), r2_2: at(2,2)});
      })()
    """))
    a, b = out['r2_1'], out['r2_2']
    ok(a and a['badge'] == '전산망 확정' and a['winner'], f"32강 1번(황제율 vs 조영환) 배지 = {a and a['badge']}")
    ok(b and b['badge'] == '전산망 확정', f"32강 2번(이상엽 vs 최희찬) 배지 = {b and b['badge']}")

    lv73 = level_of('529', '21001', '21001007')
    ctx.set('__lv', json.dumps(lv73, ensure_ascii=False))
    out2 = json.loads(ctx.eval("""
      (function(){
        var lv = JSON.parse(__lv);
        var slots = buildTree(lv, {asOf:null});
        var found = [];
        lv.matches.forEach(function(m){
          if (m.round === 2 && m.matchIndex === 10) found.push({L:m.left.name, R:m.right.name, bye:!!m.bye});
        });
        var s = slots[1][10];
        return JSON.stringify({row:found, badge: s && s.pred ? (s.pred.bye ? (s.pred.none ? '부전·불참' : '부전 진출') : '기타') : null});
      })()
    """))
    ok(out2['row'] and out2['row'][0]['bye'] is True and out2['badge'] == '부전 진출',
       f"-73kg 32강 '불참자 vs 최윤' → bye={out2['row'] and out2['row'][0]['bye']}, 배지={out2['badge']}")


# ------------------------------------------------------------- 4) 메달 ↔ 저장 메달
def check_medals(ctx):
    """isRealMatch 변경(v22)이 확정 메달을 '빼지' 않는지 — 바뀐 체급은 늘 메달이 늘어나야 하고,
    금·은은 수집기(level.medals)와 같아야 한다(동 메달 목록은 저장 데이터에 군더더기가 있어 비교 제외)."""
    print('\n■ 4) 확정 메달 — v21 대비 변화')
    old = build_ctx()
    old.eval("function isRealMatch(m){return !!(m && m.winner && !m.bye && !matchHasPlaceholder(m)"
             " && !/부전/.test(String(m.method||'')));}")
    changed, removed, goldmiss = [], [], []
    for f in sorted(glob.glob(os.path.join(ROOT, 'data/matches/*/*.json'))):
        d = json.load(open(f, encoding='utf-8'))
        for lv in d['division']['levels']:
            js = json.dumps(lv, ensure_ascii=False)
            ctx.set('__lv', js)
            old.set('__lv', js)
            a = json.loads(ctx.eval("JSON.stringify(actualMedals(JSON.parse(__lv)))"))
            b = json.loads(old.eval("JSON.stringify(actualMedals(JSON.parse(__lv)))"))
            g = lambda x: str((x or {}).get('idx') or '')
            key = lambda x: (g(x.get('gold')), g(x.get('silver')),
                             tuple(sorted(g(y) for y in x.get('bronze') or [])))
            if key(a) == key(b):
                continue
            changed.append((f.split('/')[-1], lv['levelName'], key(b), key(a)))
            # 메달이 줄었는가 — 개수 기준(빈 값 제외)
            cnt = lambda x: sum(1 for v in key(x) if v) + len(key(x)[2])
            if cnt(a) < cnt(b):
                removed.append((f, lv['levelName'], key(b), key(a)))
            saved = lv.get('medals') or {}
            if g(saved.get('gold')) and (g(a.get('gold')), g(a.get('silver'))) != (g(saved.get('gold')), g(saved.get('silver'))):
                goldmiss.append((f.split('/')[-1], lv['levelName'], g(a.get('gold')), g(a.get('silver')),
                                 g(saved.get('gold')), g(saved.get('silver'))))
    notice(f'v21과 달라진 체급 {len(changed)}개 — 모두 부전 결승에서 은·금이 빠져 있던 체급')
    for c in changed[:8]:
        print('        ', c[0], c[1], c[2], '→', c[3])
    ok(not removed, f'메달이 줄어든 체급 {len(removed)}개')
    for r in removed[:10]:
        print('        ', r)
    ok(not goldmiss, f'금·은이 수집기 메달과 다른 체급 {len(goldmiss)}개')
    for r in goldmiss[:10]:
        print('        ', r)


def main():
    ctx = build_ctx()
    check_data()
    check_live_build(ctx)
    check_tree(ctx)
    check_medals(ctx)
    print('\n결과:', '전체 통과' if not FAIL else f'실패 {len(FAIL)}건')
    sys.exit(0 if not FAIL else 1)


if __name__ == '__main__':
    main()
