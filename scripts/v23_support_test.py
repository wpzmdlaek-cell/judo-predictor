# -*- coding: utf-8 -*-
"""v23 '내 선수 필승 서포트' 로직 검증 — 브라우저 없이 app.js의 실제 계산 코드를 QuickJS로 돌린다.

확인
 1) 529 남자중학부 -55kg(62명·64강) 박준현[43391] → 64강~결승 6라운드, 결승 상대 안우영(확정 패)
 2) 529 남자고등부 -73kg(80명·128강) 장한승[28531] → 128강~결승 7라운드, 전 라운드 상대·승률 존재
 3) 128강 체급의 라운드 이름이 level.roundNames 그대로(64강 고정 아님)
 4) 이름 중복(안지후) 참가 선수에서 칩 후보가 2명으로 갈라지는지

사용: python3 scripts/v23_support_test.py
"""
import json
import os
import sys

import quickjs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STUB = '''
var window={scrollTo:function(){},addEventListener:function(){},innerWidth:390,scrollY:0,screen:{}};
var location={hostname:"localhost",href:"http://localhost/",search:""};
var localStorage={getItem:function(){return null},setItem:function(){}};
var sessionStorage=localStorage;
var history={state:null,replaceState:function(){},pushState:function(){}};
var navigator={serviceWorker:null,userAgent:"x"};
var document={querySelector:function(){return null},querySelectorAll:function(){return []},
  createElement:function(){return {style:{},classList:{add:function(){},remove:function(){},toggle:function(){}},appendChild:function(){}}},
  addEventListener:function(){},getElementById:function(){return null},documentElement:{},visibilityState:"visible"};
var setTimeout=function(){};var setInterval=function(){};var clearTimeout=function(){};
var fetch=function(){return Promise.reject(new Error("no"));};
var requestAnimationFrame=function(){};
'''


def build_ctx():
    ctx = quickjs.Context()
    ctx.eval(STUB)
    ctx.eval(open(os.path.join(ROOT, 'app.js'), encoding='utf-8').read())
    players = json.load(open(os.path.join(ROOT, 'data/players.json'), encoding='utf-8'))
    tours = json.load(open(os.path.join(ROOT, 'data/tournaments.json'), encoding='utf-8'))
    ctx.set('__players', json.dumps(players, ensure_ascii=False))
    ctx.set('__tours', json.dumps(tours, ensure_ascii=False))
    ctx.eval("DATA.players = JSON.parse(__players);"
             "DATA.tournaments = JSON.parse(__tours);"
             "var __tIndex={}; DATA.tournaments.forEach(function(t){__tIndex[t.id]=t;}); DATA.tIndex=__tIndex;"
             "state.gid = '529';")
    return ctx


def load_level(ctx, gid, div, level_code):
    data = json.load(open(os.path.join(ROOT, f'data/matches/{gid}/{div}.json'), encoding='utf-8'))
    divs = data.get('divisions') or [data.get('division')]
    level = None
    for dv in divs:
        for lv in dv.get('levels', []):
            if lv.get('levelCode') == level_code:
                level = lv
    if not level:
        raise SystemExit(f'레벨 없음: {gid}/{div}/{level_code}')
    details = {}
    for p in level.get('players', []):
        idx = str(p.get('idx') or '')
        f = os.path.join(ROOT, 'data/player', idx + '.json')
        if idx and os.path.exists(f):
            details[idx] = json.load(open(f, encoding='utf-8'))
    ctx.set('__lv', json.dumps(level, ensure_ascii=False))
    ctx.set('__det', json.dumps(details, ensure_ascii=False))
    ctx.eval("var level = JSON.parse(__lv); DATA.details = JSON.parse(__det);")
    return level


def path(ctx, idx):
    ctx.set('__idx', str(idx))
    return json.loads(ctx.eval("""(function(){
      var p = supportPath(level, __idx);
      if (!p) return JSON.stringify(null);
      return JSON.stringify({
        rows: p.rows.map(function(r){return {round:r.roundName, opp:r.oppName, team:r.oppTeam,
          p:r.myP==null?null:Math.round(r.myP*100), st:r.status, decided:r.decided, won:r.won};}),
        hurdle: p.hurdle ? {round:p.hurdle.roundName, opp:p.hurdle.oppName,
          p:Math.round(p.hurdle.myP*100), decided:p.hurdle.decided} : null,
        ref: p.refRow, state: p.stateTxt});
    })()"""))


def cands(ctx, name):
    ctx.set('__nm', name)
    return json.loads(ctx.eval("""(function(){
      var out = supportCandidates(level).filter(function(c){return c.name === __nm;})
        .map(function(c){return c.name + ' · ' + c.team + ' · ' + c.num + '번';});
      return JSON.stringify(out);
    })()"""))


def main():
    ok = True
    ctx = build_ctx()

    print('■ 529 남자중학부 -55kg (62명 · 64강) — 박준현[43391]')
    load_level(ctx, '529', '21001', '21001004')
    p = path(ctx, '43391')
    for r in p['rows']:
        print(f"  - {r['round']:<4} {r['opp']:<6} {r['team']:<14} 예측 {str(r['p']):>4}% · {r['st']}"
              + (' (확정)' if r['decided'] else ''))
    print('  최대 고비:', p['hurdle'], '· 상태:', p['state'])
    rounds = [r['round'] for r in p['rows']]
    c1 = rounds == ['64강', '32강', '16강', '8강', '4강', '결승']
    c2 = p['rows'][-1]['opp'] == '안우영' and p['rows'][-1]['st'] == 'loss'
    c3 = p['hurdle'] is not None and p['hurdle']['opp'] == '안우영'   # 진 경기를 최대 고비로
    for label, cond in (('64강~결승 6라운드', c1), ('결승 안우영·확정 패', c2), ('최대 고비=실제 탈락 경기', c3)):
        print(f"  - {label}: {'OK' if cond else '*** FAIL ***'}")
        ok = ok and cond

    print('\n■ 529 남자고등부 -73kg (80명 · 128강) — 장한승[28531]')
    load_level(ctx, '529', '31001', '31001004')
    p2 = path(ctx, '28531')
    for r in p2['rows']:
        print(f"  - {r['round']:<4} {r['opp']:<6} {r['team']:<16} 예측 {str(r['p']):>4}% · {r['st']}"
              + (' (확정)' if r['decided'] else ''))
    print('  최대 고비:', p2['hurdle'], '· 상태:', p2['state'])
    rounds2 = [r['round'] for r in p2['rows']]
    d1 = rounds2 == ['128강', '64강', '32강', '16강', '8강', '4강', '결승']
    # 128강은 부전(상대 없음) — 부전이 아닌 모든 라운드에 상대·승률이 있어야 한다
    d2 = all(r['opp'] and r['p'] is not None for r in p2['rows'] if r['st'] != 'bye')
    d2 = d2 and sum(1 for r in p2['rows'] if r['st'] != 'bye') >= 6
    d3 = '우승' in (p2['state'] or '')
    for label, cond in (('128강~결승 7라운드', d1), ('부전 아닌 라운드 상대·승률', d2), ('우승 확정 표시', d3)):
        print(f"  - {label}: {'OK' if cond else '*** FAIL ***'}")
        ok = ok and cond

    print('\n■ 이름 중복 후보(남고 -73kg 안지후)')
    dup = cands(ctx, '안지후')
    for c in dup:
        print('  -', c)
    d4 = len(dup) >= 2
    print(f"  - 동명이인 후보 분리: {'OK' if d4 else '*** FAIL ***'}")
    ok = ok and d4

    # ---------- 경기 전(결과 없음) 대진 — 예측 경로가 결승까지 이어지는지 ----------
    print('\n■ 529 남고 -73kg 결과를 지운 ‘경기 전’ 대진 — 예측 경로')
    load_level(ctx, '529', '31001', '31001004')
    ctx.eval("level = JSON.parse(__lv); level.matches.forEach(function(m){ m.winner=null; m.bye=null; });"
             "level.completed=false;")
    pre = path(ctx, '28531')
    for r in pre['rows']:
        print(f"  - {r['round']:<4} {r['opp']:<6} {r['team']:<16} 예측 {str(r['p']):>4}% · {r['st']}")
    e1 = [r['round'] for r in pre['rows']] == ['128강', '64강', '32강', '16강', '8강', '4강', '결승']
    e2 = all(r['p'] is not None or r['st'] == 'bye' for r in pre['rows'])
    e3 = all(r['st'] in ('pred', 'bye') for r in pre['rows'])
    for label, cond in (('경기 전에도 128강~결승 7라운드', e1), ('라운드별 예측 승률', e2), ('전부 예측(확정 아님)', e3)):
        print(f"  - {label}: {'OK' if cond else '*** FAIL ***'}")
        ok = ok and cond

    # ---------- 모델이 지는 쪽인 약한 선수도 결승까지 경로를 그리는지 ----------
    print('\n■ 529 남중 -55kg 경기 전 — 모델이 역배로 보는 선수도 결승까지 경로')
    load_level(ctx, '529', '21001', '21001004')
    ctx.eval("level = JSON.parse(__lv); level.matches.forEach(function(m){ m.winner=null; m.bye=null; });"
             "level.completed=false;")
    weak = json.loads(ctx.eval("""(function(){
      var c = supportCandidates(level), worst = null;
      c.forEach(function(x){
        var p = supportPath(level, x.idx);
        if (!p || !p.rows.length) return;
        var low = Math.min.apply(null, p.rows.map(function(r){ return r.myP==null?1:r.myP; }));
        if (!worst || low < worst.low) worst = {name:x.name, low:low, rounds:p.rows.length};
      });
      return JSON.stringify(worst);
    })()"""))
    print('  가장 승률 낮은 선수:', weak)
    e4 = weak is not None and weak['rounds'] == 6
    print(f"  - 역배 선수도 6라운드 경로: {'OK' if e4 else '*** FAIL ***'}")
    ok = ok and e4

    print('\n결과:', '전체 통과' if ok else '실패 있음')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
