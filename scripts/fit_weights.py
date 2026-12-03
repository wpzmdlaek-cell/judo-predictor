# -*- coding: utf-8 -*-
"""모델 구성항의 기여를 로지스틱 회귀로 재추정 — app.js 계산 코드를 그대로 써서
경기별 특징 차이(form/record/recent/h2h/finish/tech/experience)를 뽑고,
연도로 나눠 학습·검증한다.

  python3 scripts/fit_weights.py --train 2025 --test 2026
"""
import argparse, json, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest_model as B

FEAT_JS = r"""
(function(lvJson, sdate, gid, name){
  var lv = JSON.parse(lvJson);
  var asOf = sdate ? {gid:String(gid), name:name, sdate:sdate} : null;
  var rows = [];
  (lv.matches||[]).forEach(function(m){
    if (!m.winner || m.bye || !isRealMatch(m)) return;
    var L=m.left||{}, R=m.right||{};
    if (!L.idx || !R.idx) return;
    var aD=DATA.details[String(L.idx)], bD=DATA.details[String(R.idx)];
    if (!aD || !bD) return;
    var av=asOfView(String(L.idx), asOf, aD), bv=asOfView(String(R.idx), asOf, bD);
    var a=av.p, b=bv.p;
    var af=formScore(av.detail,asOf), bf=formScore(bv.detail,asOf);
    var h2h=(av.detail.h2h&&av.detail.h2h[String(R.idx)])||(bv.detail.h2h&&bv.detail.h2h[String(L.idx)])||null;
    var aw=h2h?h2h.w||0:0, bw=h2h?h2h.l||0:0, meets=aw+bw;
    var h2hA=meets?(aw+0.5)/(meets+1):0.5;
    var ar=recentRecord(av.detail,asOf), br=recentRecord(bv.detail,asOf);
    var am=methodProfile(a), bm=methodProfile(b);
    var ovA=techOverlap(av.detail.skills&&av.detail.skills.win, bv.detail.skills&&bv.detail.skills.loss);
    var ovB=techOverlap(bv.detail.skills&&bv.detail.skills.win, av.detail.skills&&av.detail.skills.loss);
    var sumQ=ovA.q+ovB.q||1;
    var ag=(a.w||0)+(a.l||0), bg=(b.w||0)+(b.l||0);
    var techRel=clamp(Math.min(ag,bg)/8,0,1);
    var techA=0.5+(ovA.q/sumQ-0.5)*techRel;
    var techHas=(av.detail.skills&&av.detail.skills.win&&av.detail.skills.win.length&&
                 bv.detail.skills&&bv.detail.skills.win&&bv.detail.skills.win.length)?1:0;
    rows.push({y:(m.winner==='L'?1:0),
      form:af.norm-bf.norm, record:smoothedRate(a)-smoothedRate(b),
      recent:(ar?ar.rate:PRIOR_RATE)-(br?br.rate:PRIOR_RATE),
      h2h:(meets?h2hA-0.5:0), h2hHas:(meets?Math.min(1,0.55+0.15*meets):0),
      finish:(am.ippon!=null?am.ippon:0)-(bm.ippon!=null?bm.ippon:0),
      tech:techA-0.5, techHas:techHas,
      exp:Math.log(1+ag)-Math.log(1+bg)});
  });
  return JSON.stringify(rows);
})(__lv, __sdate, __gid, __name)
"""

COLS = ['form', 'record', 'recent', 'h2h', 'finish', 'tech', 'exp']


def dump(ctx, gids):
    ti = B.tindex()
    X = []
    for gid in gids:
        t = ti.get(gid)
        if not t:
            continue
        for lv in B.levels_of(gid):
            if not lv.get('completed'):
                continue
            idxs = B.idxs_of(lv)
            det = {i: B.detail(i) for i in idxs if B.detail(i)}
            ctx.set('__det', json.dumps(det, ensure_ascii=False))
            ctx.eval('DATA.details = JSON.parse(__det);')
            ctx.set('__lv', json.dumps(lv, ensure_ascii=False))
            ctx.set('__sdate', str(t.get('sdate') or ''))
            ctx.set('__gid', str(gid))
            ctx.set('__name', str(t.get('name') or ''))
            X.extend(json.loads(ctx.eval(FEAT_JS)))
    return X


def fit(rows, l2=10.0, iters=4000, lr=0.5):
    A = np.array([[r['form'], r['record'], r['recent'], r['h2h'], r['finish'], r['tech'], r['exp']] for r in rows])
    y = np.array([r['y'] for r in rows])
    w = np.zeros(A.shape[1])
    b = 0.0
    n = len(y)
    for _ in range(iters):
        z = A @ w + b
        p = 1 / (1 + np.exp(-z))
        g = A.T @ (p - y) / n + l2 / n * w
        gb = (p - y).mean()
        w -= lr * g
        b -= lr * gb
    return w, b


def acc(rows, w, b):
    A = np.array([[r['form'], r['record'], r['recent'], r['h2h'], r['finish'], r['tech'], r['exp']] for r in rows])
    y = np.array([r['y'] for r in rows])
    p = 1 / (1 + np.exp(-(A @ w + b)))
    return ((p >= 0.5) == (y == 1)).mean(), p


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--train', default='2025')
    ap.add_argument('--test', default='2026')
    a = ap.parse_args()
    ctx = B.build_ctx()
    ti = B.tindex()
    tr_g = [g for g, t in ti.items() if str(t.get('year')) == a.train]
    te_g = [g for g, t in ti.items() if str(t.get('year')) == a.test]
    tr, te = dump(ctx, tr_g), dump(ctx, te_g)
    print('train', len(tr), 'test', len(te))
    for l2 in (30.0, 10.0, 3.0):
        w, b = fit(tr, l2=l2)
        acc_tr, _ = acc(tr, w, b)
        acc_te, p_te = acc(te, w, b)
        print(f"l2={l2}: train {acc_tr*100:.2f}% test {acc_te*100:.2f}%  b={b:+.3f}  " +
              ' '.join(f'{c}={v:+.2f}' for c, v in zip(COLS, w)))
    json.dump(te, open('/tmp/te.json', 'w'))
