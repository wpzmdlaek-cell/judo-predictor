# -*- coding: utf-8 -*-
"""승자예측 계산식 회귀 테스트 — app.js의 계산 구간(데이터 로드 이후 ~ UI 이전)을
QuickJS로 실행해 실제 계산 코드 그대로 검증한다.

사용:
  python3 scripts/predict_test.py                 # 전체 케이스 표
  python3 scripts/predict_test.py 44065 57925     # 특정 1:1 상세
"""
import json, os, sys
import quickjs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = '/* ---------------------------------------------------------------- tab switching'


def load_app():
    src = open(os.path.join(ROOT, 'app.js'), encoding='utf-8').read()
    cut = src.index(MARK)
    return src[:cut]


def build_ctx():
    ctx = quickjs.Context()
    players = json.load(open(os.path.join(ROOT, 'data/players.json'), encoding='utf-8'))
    tours = json.load(open(os.path.join(ROOT, 'data/tournaments.json'), encoding='utf-8'))
    ctx.eval('var window={scrollTo:function(){}}, localStorage={getItem:function(){return null},setItem:function(){}}, document={querySelector:function(){return null},querySelectorAll:function(){return []},createElement:function(){return {}},addEventListener:function(){}};')
    ctx.eval(load_app())
    ctx.set('__players', json.dumps(players, ensure_ascii=False))
    ctx.set('__tours', json.dumps(tours, ensure_ascii=False))
    # set() 이후에 다시 대입 (값 전달 순서 때문에)
    ctx.eval("DATA.players = JSON.parse(__players);"
             "DATA.tournaments = JSON.parse(__tours);"
             "var __tIndex={}; DATA.tournaments.forEach(function(t){__tIndex[t.id]=t;}); DATA.tIndex=__tIndex;")
    return ctx


DETAIL_CACHE = {}


def detail(ctx, idx):
    f = os.path.join(ROOT, 'data/player', str(idx) + '.json')
    if not os.path.exists(f):
        return None
    if idx not in DETAIL_CACHE:
        DETAIL_CACHE[idx] = json.load(open(f, encoding='utf-8'))
    return DETAIL_CACHE[idx]


CASE_JS = r"""
(function(a,b,aDj,bDj){
  var aD = (aDj==='null'? null : JSON.parse(aDj));
  var bD = (bDj==='null'? null : JSON.parse(bDj));
  var r = predict(a,b,aD,bD);
  var A = DATA.players[a]||{}, B = DATA.players[b]||{};
  return JSON.stringify({
    a:{i:a,n:A.n,bb:A.b,w:A.w,l:A.l,g:A.g||0,s:A.s||0,bz:A.bz||0,wm:A.wm,
       rec:recText(A),strength:strength(A),form:formScore(aD),fr:finishRate(A),
       mp:methodProfile(A)},
    b:{i:b,n:B.n,bb:B.b,w:B.w,l:B.l,g:B.g||0,s:B.s||0,bz:B.bz||0,wm:B.wm,
       rec:recText(B),strength:strength(B),form:formScore(bD),fr:finishRate(B),
       mp:methodProfile(B)},
    hasDetail:[!!aD,!!bD], pA:r.pA,pB:r.pB,D:r.D,aHas:r.aHas,bHas:r.bHas,
    comp:r.comp.map(function(c){return {key:c.key,label:c.label,w:c.w,a:c.a,b:c.b,
      diff:c.diff,contrib:c.contrib,muted:!!c.muted,note:c.note};})
  });
})(__a,__b,__aD,__bD)
"""


def run(ctx, a, b):
    aD, bD = detail(ctx, a), detail(ctx, b)
    ctx.set('__a', str(a)); ctx.set('__b', str(b))
    ctx.set('__aD', json.dumps(aD, ensure_ascii=False) if aD else 'null')
    ctx.set('__bD', json.dumps(bD, ensure_ascii=False) if bD else 'null')
    return json.loads(ctx.eval(CASE_JS))


def money(r):
    pass


def pct(v):
    return '—' if v is None else f'{v*100:.0f}%'


def show(ctx, a, b, desc, chk):
    r = run(ctx, a, b)
    A, B = r['a'], r['b']
    ok = chk(r['pA'])
    print('')
    print(f"■ {A['n']}[{a}] vs {B['n']}[{b}] — {desc}")
    print(f"  전적  A {A['rec']} (입상 {A['g']}금{A['s']}은{A['bz']}동) / B {B['rec']} (입상 {B['g']}금{B['s']}은{B['bz']}동)")
    print(f"  지표  A form={A['form']['norm']:.3f}({A['form']['medals']}건) str={A['strength']:.3f} 한판={pct(A['mp']['ippon'])} | "
          f"B form={B['form']['norm']:.3f}({B['form']['medals']}건) str={B['strength']:.3f} 한판={pct(B['mp']['ippon'])}")
    print(f"  결과  A {r['pA']*100:.1f}% : B {r['pB']*100:.1f}%  → {'A' if r['pA']>=0.5 else 'B'} 승  (가중합 {r['D']*100:+.1f})  상세={r['hasDetail']}")
    for c in r['comp']:
        flag = ' [중립제외]' if c['muted'] else ''
        print(f"    - {c['label']}({c['key']}) w={c['w']:.2f} a={c['a']:.3f} b={c['b']:.3f} "
              f"diff={c['diff']:+.3f} contrib={c['contrib']*100:+.2f}{flag}")
        print(f"        {c['note']}")
    print(f"  판정: {'OK' if ok else '*** FAIL ***'}")
    return ok


CASES = [
    ('44065', '57925', '이유찬(28승20패·동2) vs 백대겸(6승8패·입상0) → 이유찬 70% 이상', lambda x: x >= 0.70),
    ('22871', '57925', '이유찬(고등 161승26패·금21) vs 백대겸 → 압도(>=85%)', lambda x: x >= 0.85),
    ('57925', '44065', '반대 방향(<30%)', lambda x: x < 0.30),
    ('54430', '57925', '최우주(24승13패·은1동2) vs 백대겸 → 최우주 우세(>55%)', lambda x: x > 0.55),
    ('43391', '44065', '박준현(47승17패·금5) vs 이유찬(28승20패) → 박준현 우세(>50%)', lambda x: x > 0.50),
    ('22871', '44065', '161승 강자 vs 28승20패 → 강자 우세(>55%)', lambda x: x > 0.55),
    ('44065', '22871', '뒤집어도 같은 방향(<45%)', lambda x: x < 0.45),
    ('48928', '28398', '동급 강자 KIM YEGOR(95승24패) vs 이규연(104승30패) → 접전(35~65%)', lambda x: 0.35 < x < 0.65),
    ('48928', '44065', '중학 -55kg 최강 vs 이유찬 → 최강 우세(>60%)', lambda x: x > 0.60),
    ('50518', '43391', '김성현(생활체육 8건 제외·전국 1건) vs 박준현(전국 4건) → 박준현 우세(<40%)', lambda x: x < 0.40),
    ('75311', '50159', '김은빛(1승2패·3경기) vs 이예담(12승9패) → 이예담 65% 이상(김은빛 ≤35%)', lambda x: x <= 0.35),
    ('50159', '75311', '반대 방향(이예담 65% 이상)', lambda x: x >= 0.65),
]

if __name__ == '__main__':
    ctx = build_ctx()
    args = sys.argv[1:]
    if len(args) == 2:
        show(ctx, args[0], args[1], '수동 조회', lambda x: True)
        sys.exit(0)
    allok = True
    for a, b, d, chk in CASES:
        allok = show(ctx, a, b, d, chk) and allok
    # 최근 입상 점수는 전국 엘리트 대회만 반영 — 생활체육 다수 선수가 과대평가되지 않는지
    fm = run(ctx, '50518', '43391')
    chk = (fm['a']['form']['medals'] == 1 and fm['b']['form']['medals'] == 4
           and fm['a']['form']['dropped'] >= 8 and fm['a']['form']['norm'] < fm['b']['form']['norm'])
    allok = allok and chk
    print('')
    print(f"■ 전국 엘리트 한정: 김성현 {fm['a']['form']['medals']}건(제외 {fm['a']['form']['dropped']}) vs "
          f"박준현 {fm['b']['form']['medals']}건(제외 {fm['b']['form']['dropped']}) → "
          f"{'OK' if chk else '*** FAIL ***'}")
    r1, r2 = run(ctx, '44065', '22871'), run(ctx, '22871', '44065')
    sym = abs(r1['pA'] + r2['pA'] - 1) < 0.03
    allok = allok and sym
    print('')
    print(f"■ 대칭성: {r1['pA']*100:.1f}% vs 뒤집은 값 {100-r2['pA']*100:.1f}% → {'OK' if sym else '*** FAIL ***'}")
    print(f"\n결과: {'전체 통과' if allok else '실패 있음'}")
    sys.exit(0 if allok else 1)
