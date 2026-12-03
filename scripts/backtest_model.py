# -*- coding: utf-8 -*-
"""승자예측 모델 백테스트 — app.js의 실제 계산 코드(predict / buildTree / modelMedals)를
QuickJS로 그대로 돌려, 이미 끝난 전국대회 체급들의

  · 경기 단위 승자 적중률 (대회 전 기준 as-of 예측 vs 실제 승자)
  · 메달리스트 적중 수 (대회 전 순수 예측 4명 vs 실제 금·은·동2)

를 측정한다. 모델 파라미터는 app.js의 MODEL 객체로 바꿀 수 있고, --params 로 덮어쓴다.

사용:
  python3 scripts/backtest_model.py                       # 기본 대회 묶음 · 현재 파라미터
  python3 scripts/backtest_model.py --gids 529,527,526
  python3 scripts/backtest_model.py --params '{"recency":[1,0.5,0.2]}' --quiet
  python3 scripts/backtest_model.py --grid tune           # 파라미터 격자 탐색
"""
import argparse, itertools, json, os, sys

import quickjs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = '/* ---------------------------------------------------------------- tab switching'
BRACKET_FNS = ('todayStr', 'isNoShow', 'matchHasPlaceholder', 'isRealMatch',
               'levelUpcoming', 'levelUnfinished', 'actualMedals',
               'buildTree', 'modelMedals')

# 2026 시즌 전국 엘리트 대회 — 경기 종료된 체급이 많은 순서
TUNE_GIDS = ['529', '527', '521', '520', '525']        # 제주컵 · 순천만 · 김천컵 · 양평몽양 · 철원컵
HOLD_GIDS = ['526', '514', '540', '555', '561', '512']  # 전국체전 · 청풍기 · 양구 · 하계/추계연맹전 · 회장기


def load_app():
    src = open(os.path.join(ROOT, 'app.js'), encoding='utf-8').read()
    return src[:src.index(MARK)]


def fn_block(name):
    src = open(os.path.join(ROOT, 'app.js'), encoding='utf-8').read()
    i = src.index('function ' + name + '(')
    j = src.index('\n}\n', i)
    return src[i:j + 2]


def build_ctx():
    ctx = quickjs.Context()
    players = json.load(open(os.path.join(ROOT, 'data/players.json'), encoding='utf-8'))
    tours = json.load(open(os.path.join(ROOT, 'data/tournaments.json'), encoding='utf-8'))
    ctx.eval('var window={scrollTo:function(){}}, location={hostname:"localhost"},'
             ' localStorage={getItem:function(){return null},setItem:function(){}},'
             ' document={querySelector:function(){return null},querySelectorAll:function(){return []},'
             'createElement:function(){return {}},addEventListener:function(){}};')
    ctx.eval(load_app())
    for name in BRACKET_FNS:
        ctx.eval(fn_block(name))
    ctx.set('__players', json.dumps(players, ensure_ascii=False))
    ctx.set('__tours', json.dumps(tours, ensure_ascii=False))
    ctx.eval("DATA.players = JSON.parse(__players);"
             "DATA.tournaments = JSON.parse(__tours);"
             "var __tIndex={}; DATA.tournaments.forEach(function(t){__tIndex[t.id]=t;}); DATA.tIndex=__tIndex;")
    return ctx


DETAIL_CACHE = {}


def detail(idx):
    if idx not in DETAIL_CACHE:
        f = os.path.join(ROOT, 'data/player', str(idx) + '.json')
        DETAIL_CACHE[idx] = json.load(open(f, encoding='utf-8')) if os.path.exists(f) else None
    return DETAIL_CACHE[idx]


def tindex():
    return {t['id']: t for t in json.load(open(os.path.join(ROOT, 'data/tournaments.json'), encoding='utf-8'))}


def set_params(ctx, params):
    if not params:
        return
    ctx.set('__p', json.dumps(params, ensure_ascii=False))
    ctx.eval("(function(){var p=JSON.parse(__p); for (var k in p) MODEL[k]=p[k];})()")


def levels_of(gid):
    out = []
    d = os.path.join(ROOT, 'data/matches', gid)
    if not os.path.isdir(d):
        return out
    for f in sorted(os.listdir(d)):
        if not f.endswith('.json'):
            continue
        j = json.load(open(os.path.join(d, f), encoding='utf-8'))
        for lv in j['division']['levels']:
            lv['__div'] = j['division']['name']
            lv['__divCode'] = j['division']['code']
            out.append(lv)
    return out


def idxs_of(lv):
    s = set()
    for m in lv.get('matches') or []:
        for side in ('left', 'right'):
            x = (m[side] or {}).get('idx')
            if x:
                s.add(str(x))
    for p in lv.get('players') or []:
        if p.get('idx'):
            s.add(str(p['idx']))
    return s


EVAL_JS = r"""
(function(lvJson, sdate, gid, name){
  var lv = JSON.parse(lvJson);
  var asOf = sdate ? {gid:String(gid), name:name, sdate:sdate} : null;
  // 1) 경기 단위 — 실제로 치른 경기만
  var games = [];
  (lv.matches||[]).forEach(function(m){
    if (!m.winner || m.bye) return;
    if (!isRealMatch(m)) return;
    var L=m.left||{}, R=m.right||{};
    if (!L.idx || !R.idx) return;
    if (!DATA.details[String(L.idx)] || !DATA.details[String(R.idx)]) return;
    var p = predictPA(String(L.idx), String(R.idx), asOf);
    games.push({a:String(L.idx), b:String(R.idx), p:p, win:(m.winner==='L'?'L':'R'),
                round:m.round, method:m.method||''});
  });
  // 2) 메달 — 대회 전 순수 예측 vs 실제 확정 메달
  var med = modelMedals(lv, asOf, {forcePre:true});
  var act = lv.medals || {};
  return JSON.stringify({games:games, med:med, act:act,
    div:lv.__div||'', level:lv.levelName||'', completed:!!lv.completed});
})(__lv, __sdate, __gid, __name)
"""


def run_level(ctx, gid, tinfo, lv):
    idxs = idxs_of(lv)
    det = {}
    for i in idxs:
        d = detail(i)
        if d:
            det[i] = d
    ctx.set('__det', json.dumps(det, ensure_ascii=False))
    ctx.eval('DATA.details = JSON.parse(__det);')
    ctx.set('__lv', json.dumps(lv, ensure_ascii=False))
    ctx.set('__sdate', str(tinfo.get('sdate') or ''))
    ctx.set('__gid', str(gid))
    ctx.set('__name', str(tinfo.get('name') or ''))
    return json.loads(ctx.eval(EVAL_JS))


def medal_hits(pred, act):
    """예측 4명 vs 실제 금·은·동2 — 앱의 '적중' 배지와 같이 자리별로 비교한다.
    (예상 금메달이 실제 은메달이면 '빗나감' — 앱 화면의 적중 수와 같은 기준)
    두 번째 값은 순위 무관 포함 수(예상 4명 중 실제 입상자 수)."""
    got = []
    if act.get('gold'):
        got.append(act['gold'])
    if act.get('silver'):
        got.append(act['silver'])
    for b in (act.get('bronze') or [])[:2]:
        got.append(b)
    p = [(pred.get('gold') or {}).get('idx'), (pred.get('silver') or {}).get('idx')]
    p += [x.get('idx') for x in (pred.get('bronze') or [])[:2]]
    hits = 0
    for i, person in enumerate(got):
        idx = str(person.get('idx') or '')
        if idx and i < len(p) and str(p[i]) == idx:
            hits += 1
    pred_ids = {str(x) for x in p if x}
    any_hits = sum(1 for person in got if str(person.get('idx') or '') in pred_ids)
    return hits, len(got), any_hits


def evaluate(ctx, gids, verbose=True, detail_rows=False):
    ti = tindex()
    mg = mh = mm = 0
    lv_med = lv_hits = any_hits = 0
    gold_n = gold_hit = 0
    rows = []
    for gid in gids:
        t = ti.get(gid)
        if not t:
            continue
        for lv in levels_of(gid):
            if not lv.get('completed'):
                continue
            r = run_level(ctx, gid, t, lv)
            g = r['games']
            corr = sum(1 for x in g if (x['p'] >= 0.5) == (x['win'] == 'L'))
            h, n, ha = medal_hits(r['med'], r['act'])
            mg += len(g); mh += corr
            pg = (r['med'].get('gold') or {}).get('idx')
            ag = (r['act'].get('gold') or {}).get('idx')
            if ag:
                gold_n += 1; gold_hit += 1 if str(pg) == str(ag) else 0
            if n:
                lv_med += n; lv_hits += h; any_hits += ha; mm += 1
            rows.append(dict(gid=gid, div=r['div'], level=r['level'], games=len(g), corr=corr,
                             hits=h, medals=n, gold=(1 if (ag and str(pg) == str(ag)) else 0),
                             pred=[(r['med'].get('gold') or {}).get('name'),
                                   (r['med'].get('silver') or {}).get('name')]
                                  + [x.get('name') for x in (r['med'].get('bronze') or [])[:2]],
                             act=[(r['act'].get('gold') or {}).get('name'),
                                  (r['act'].get('silver') or {}).get('name')]
                                 + [x.get('name') for x in (r['act'].get('bronze') or [])[:2]]))
    res = dict(match_n=mg, match_hit=mh, match_acc=(mh / mg if mg else 0),
               medal_n=lv_med, medal_hit=lv_hits, medal_acc=(lv_hits / lv_med if lv_med else 0),
               medal_any=any_hits, medal_any_acc=(any_hits / lv_med if lv_med else 0),
               gold_n=gold_n, gold_hit=gold_hit, gold_acc=(gold_hit / gold_n if gold_n else 0),
               levels=mm)
    if verbose:
        print(f"경기 {res['match_hit']}/{res['match_n']} = {res['match_acc']*100:.1f}%  ·  "
              f"메달 {res['medal_hit']}/{res['medal_n']} = {res['medal_acc']*100:.1f}% "
              f"(순위무관 {res['medal_any']}/{res['medal_n']} = {res['medal_any_acc']*100:.1f}%)  ·  "
              f"금 {res['gold_hit']}/{res['gold_n']} = {res['gold_acc']*100:.1f}% ({res['levels']}체급)")
    if detail_rows:
        for x in rows:
            print(f"  {x['gid']} {x['div']} {x['level']}: 경기 {x['corr']}/{x['games']} · "
                  f"메달 {x['hits']}/{x['medals']} · 예측 {x['pred']} · 실제 {x['act']}")
    return res, rows


GRID = {
    'recency': [[1, 0.65, 0.35], [1, 0.5, 0.2], [1, 0.55, 0.25], [1, 0.45, 0.15], [1, 0.4, 0.1]],
    'lowerDivFactor': [1.0, 0.5, 0.35, 0.2],
    'formW': [0.28, 0.32, 0.36],
    'recordW': [0.15, 0.12, 0.10],
}


def grid_tune(ctx, gids):
    keys = list(GRID)
    best = []
    for combo in itertools.product(*[GRID[k] for k in keys]):
        p = dict(zip(keys, combo))
        ctx.eval("(function(){for (var k in MODEL) { if (k!=='recency'&&k!=='lowerDivFactor'&&k!=='formW'&&k!=='recordW'&&k!=='h2hW'&&k!=='finishW'&&k!=='techW'&&k!=='formNorm') {} }})()")
        set_params(ctx, {'recency': p['recency'], 'lowerDivFactor': p['lowerDivFactor'],
                         'formW': p['formW'], 'recordW': p['recordW']})
        r, _ = evaluate(ctx, gids, verbose=False)
        best.append((r['match_acc'], r['medal_acc'], r['gold_acc'], p, r))
    best.sort(key=lambda x: (x[1] + x[2], x[0]), reverse=True)
    for acc, macc, gacc, p, r in best[:20]:
        print(f"  경기 {r['match_hit']}/{r['match_n']}={acc*100:.1f}% 메달 {r['medal_hit']}/{r['medal_n']}={macc*100:.1f}% "
              f"금 {r['gold_hit']}/{r['gold_n']}={gacc*100:.1f}%  {p}")
    return best


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--gids', default=None)
    ap.add_argument('--params', default=None)
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--rows', action='store_true')
    ap.add_argument('--grid', default=None)
    a = ap.parse_args()
    ctx = build_ctx()
    params = json.loads(a.params) if a.params else None
    set_params(ctx, params)
    if a.grid == 'tune':
        grid_tune(ctx, (a.gids.split(',') if a.gids else TUNE_GIDS))
        sys.exit(0)
    gids = a.gids.split(',') if a.gids else TUNE_GIDS + HOLD_GIDS
    if a.gids is None and not a.quiet:
        print('■ 튜닝 묶음:', ','.join(TUNE_GIDS))
        evaluate(ctx, TUNE_GIDS, detail_rows=a.rows)
        print('■ 홀드아웃 묶음:', ','.join(HOLD_GIDS))
        evaluate(ctx, HOLD_GIDS, detail_rows=a.rows)
        print('■ 전체')
    r, rows = evaluate(ctx, gids, detail_rows=a.rows)
    if a.rows:
        for x in rows:
            if x['medals'] and x['hits'] == 0:
                print(f"  ✗ {x['gid']} {x['div']} {x['level']}: 예측 {x['pred']} / 실제 {x['act']}")
