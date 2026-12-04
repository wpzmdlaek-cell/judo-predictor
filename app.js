/* ============================================================
   유도 승자예측 — app.js
   데이터: 스포츠다이어리 유도 전산망 정적 JSON (scripts/sync_sportsdiary.py)
   ============================================================ */
'use strict';

const DATA = {
  meta: null,
  tournaments: [],
  players: {},        // idx -> {n,t,b,div,lv,tg,det,w,l,rate,g,s,bz,tw,tl,wm,lvst}
  rankings: null,     // 스포츠다이어리 공식 입상 랭킹(data/rankings.json)
  tIndex: {},         // gid -> tournament
  brackets: {},       // gid -> matches json
  details: {},        // idx -> detail json (lazy)
  detailPending: {},
  liveLevels: {},     // 'gid/종별코드/체급코드' -> 실시간으로 다시 만든 체급 대진
  liveAt: {},         // 'gid/종별코드/체급코드' -> 실시간 조회 시각(ms)
};

const state = {
  tab: 'home',
  A: null,
  B: null,
  pickSide: 'A',
  pickerQuery: '',
  gid: null,
  divisionIdx: 0,
  levelCode: null,
  dbQuery: '',
  dbFilter: 'all',
  dbLevel: 'all',       // 선수 DB 체급 필터 ('all' = 전체 체급)
  dbOpen: null,
  asOfCtx: null,    // 대진표에서 들어온 대회 컨텍스트 {gid,name,sdate}
  asOf: null,       // 위 컨텍스트 중 '대회 전 기준' 예측이 켜져 있으면 같은 객체
  tacSide: 'A',     // 상대 공략법 탭(어느 선수 기준으로 볼지)
  supportIdx: null, // v23 — 대진표 '내 선수 맞춤 필승 서포트'에서 고른 내 선수 idx
  school: '',       // v24 — 우리 학교 모아보기 검색어(같은 대회 안에서 유지)
  modal: null,       // 열려 있는 시트/상세 — {type:'picker',side} | {type:'dbdetail',idx}
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
const el = (tag, cls, html) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html != null) n.innerHTML = html;
  return n;
};
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const shortT = (t, n = 22) => {
  let s2 = String(t || '').split('(')[0].trim();
  if (s2.length > n) s2 = s2.slice(0, n - 1) + '…';
  return s2;
};
const logistic = (x) => 1 / (1 + Math.exp(-x));

/* ---------------------------------------------------------------- v21 계산 캐시 (체급 전환 속도)
   체급을 바꿀 때마다 대진표(① 시합 전 예상 · ② 진행 중 예상)와 메달 카드가 '같은 경기'의
   승률을 서너 번씩 다시 계산하고 있었다. 아래 캐시로 한 번만 계산해 재사용한다.
   · 열쇠에 as-of(대회 전 기준)와 상세 JSON 로딩 여부를 넣는다 — 상세가 늦게 도착해도
     '상세 없음'일 때 계산한 값이 굳지 않는다.
   · 레벨·상세 객체는 WeakMap 열쇠다 — 전산망 동기화로 새 객체가 되면 저절로 비워진다.
   · loadCore()(수동 ↻)에서 resetMemo()로 전부 비운다. */
let MEMO = newMemo();
function newMemo() {
  return {
    tourStart: new Map(),     // gid -> 대회 시작일
    date: new Map(),          // 'YYYY-MM-DD' -> Date.parse(ms)
    medalDate: new WeakMap(), // 입상 항목 -> 대회 날짜
    elite: new WeakMap(),     // 입상·성적 항목 -> 반영할 전국 엘리트 대회 or null
    form: new WeakMap(),      // 상세 -> Map(asOfKey -> 최근 입상 점수)
    recent: new WeakMap(),    // 상세 -> Map(asOfKey -> 최근 1년 전적)
    view: new Map(),          // `${idx}|asOf|상세여부` -> asOfView()
    pa: new Map(),            // `${a}|${b}|asOf|상세여부` -> 예측 승률(pA)
    tree: new WeakMap(),      // 대진 레벨 -> Map(모드|asOf -> slots)
  };
}
function resetMemo() {
  MEMO = newMemo();
  ELITE_MAP = null;
}
const asOfKeyOf = (asOf) => (asOf && asOf.sdate ? `${asOf.gid || ''}@${asOf.sdate}` : '');
function memoMap(store, key) {
  let m = store.get(key);
  if (!m) { m = new Map(); store.set(key, m); }
  return m;
}
/** 'YYYY-MM-DD' 파싱 — 같은 날짜 문자열을 수천 번 다시 파싱하지 않는다 */
function parseDay(s) {
  const str = String(s || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(str)) return NaN;
  let v = MEMO.date.get(str);
  if (v == null) { v = Date.parse(str + 'T00:00:00+09:00'); MEMO.date.set(str, v); }
  return v;
}

function toast(msg, ms = 2200) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add('hidden'), ms);
}

/* ---------------------------------------------------------------- data loads */
/* 새로고침할 때 GitHub Actions가 방금 올린 JSON을 브라우저·서비스워커 캐시에서
   물고 오지 않도록 ?t=타임스탬프를 붙인다. */
let CACHE_BUST = 0;
function withBust(path) {
  if (!CACHE_BUST) return path;
  return path + (path.indexOf('?') >= 0 ? '&' : '?') + 't=' + CACHE_BUST;
}
async function getJSON(path) {
  const res = await fetch(withBust(path), { cache: 'no-cache' });
  if (!res.ok) throw new Error(`${path} ${res.status}`);
  return res.json();
}

async function loadCore() {
  const [meta, tours, players, rankings] = await Promise.all([
    getJSON('data/meta.json'),
    getJSON('data/tournaments.json'),
    getJSON('data/players.json'),
    getJSON('data/rankings.json').catch(() => null),   // 없으면 자체 집계 랭킹으로 대신한다
  ]);
  DATA.meta = meta;
  DATA.tournaments = tours;
  DATA.players = players;
  DATA.rankings = rankings;
  DATA.tIndex = {};
  tours.forEach((t) => { DATA.tIndex[t.id] = t; });
  resetMemo();                 // v21 — 데이터를 새로 읽었으니 계산 캐시를 비운다
  computeNameCounts();
  updateSyncline();
  renderHomeBadges();
}

/* 대문 히어로 배지 — 실시간 동기화 시각·대회 수·경기 수 */
function renderHomeBadges() {
  const c = DATA.meta && DATA.meta.counts;
  if (!c) return;
  const tour = $('#hTour'), match = $('#hMatch'), live = $('.hbadge.live'), pl = $('#hPlayers');
  if (tour) tour.textContent = c.tournaments;
  if (match) match.textContent = Number(c.matches).toLocaleString();
  if (pl) pl.textContent = Number(c.players || 0).toLocaleString();
  if (live && DATA.meta.updatedAt) {
    live.title = `전산망 동기화 ${String(DATA.meta.updatedAt).replace('T', ' ').slice(5, 16)}`;
  }
}

/* ---------------------------------------------------------------- 방문자 카운터
   abacus.jasoncameron.dev — 무료·CORS 허용 카운터(천기당에서 쓴 방식).
   · 일일 키 daily-YYYY-MM-DD (Asia/Seoul 기준 오늘) · 누적 키 total
   · 같은 브라우저에서 같은 날 두 번째 방문부터는 localStorage 표시를 보고 hit 없이 /get 만 읽는다.
   · 실패해도 대문 화면은 그대로 — 숫자만 '—'로 둔다. */
const VISIT_BASE = 'https://abacus.jasoncameron.dev';
const VISIT_NS = /^(localhost|127\.0\.0\.1)$/.test(location.hostname)
  ? 'judo-predictor-wpzmdlaek-dev'   // 로컬 미리보기는 실서비스 누적 수치를 건드리지 않는다
  : 'judo-predictor-wpzmdlaek';
const VISIT_SEEN = 'jp_visit_';

function seoulDayKey(d = new Date()) {
  // en-CA 로캘은 YYYY-MM-DD 형식으로 나온다(timeZone 지정)
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(d);
}

async function visitCall(kind, key) {
  const res = await fetch(`${VISIT_BASE}/${kind}/${VISIT_NS}/${encodeURIComponent(key)}`, { cache: 'no-store' });
  if (res.status === 404) return 0;            // 오늘 첫 방문 전에는 일일 키가 없다
  if (!res.ok) throw new Error(`visitor ${kind} ${res.status}`);
  const j = await res.json();
  const v = Number(j && j.value);
  return Number.isFinite(v) ? v : 0;
}

async function initVisitCounter() {
  const todayEl = $('#visitToday');
  const totalEl = $('#visitTotal');
  if (!todayEl || !totalEl) return;
  const day = seoulDayKey();
  const dayKey = `daily-${day}`;
  let seen = false;
  try { seen = localStorage.getItem(VISIT_SEEN + day) === '1'; } catch (e) { /* 무시 */ }
  try {
    let today, total;
    if (seen) {
      // 같은 날 재방문 — 수치만 읽는다(중복 카운트 없음)
      [today, total] = await Promise.all([visitCall('get', dayKey), visitCall('get', 'total')]);
    } else {
      [today, total] = await Promise.all([visitCall('hit', dayKey), visitCall('hit', 'total')]);
      try {
        localStorage.setItem(VISIT_SEEN + day, '1');
        // 지난 날짜 키 정리(최근 7일만 보관)
        const keep = new Set();
        for (let i = 0; i < 7; i += 1) keep.add(VISIT_SEEN + seoulDayKey(new Date(Date.now() - i * 86400000)));
        Object.keys(localStorage).forEach((k) => { if (k.startsWith(VISIT_SEEN) && !keep.has(k)) localStorage.removeItem(k); });
      } catch (e) { /* 무시 */ }
    }
    todayEl.textContent = Number(today).toLocaleString();
    totalEl.textContent = Number(total).toLocaleString();
  } catch (e) {
    todayEl.textContent = '—';
    totalEl.textContent = '—';
  }
}

async function getDetail(idx) {
  if (!idx) return null;
  if (DATA.details[idx]) return DATA.details[idx];
  if (DATA.detailPending[idx]) return DATA.detailPending[idx];
  const p = getJSON(`data/player/${idx}.json`)
    .then((d) => { DATA.details[idx] = d; DATA.detailVer = (DATA.detailVer || 0) + 1; return d; })
    .catch(() => { DATA.details[idx] = null; return null; })
    .finally(() => { delete DATA.detailPending[idx]; });
  DATA.detailPending[idx] = p;
  return p;
}

async function getBracket(gid, divCode) {
  const key = divCode ? `${gid}/${divCode}` : String(gid);
  if (DATA.brackets[key]) return DATA.brackets[key];
  let d = null;
  if (divCode) {
    try { d = await getJSON(`data/matches/${gid}/${divCode}.json`); } catch (e) { d = null; }
  }
  if (!d) {
    try { d = await getJSON(`data/matches/${gid}.json`); } catch (e) { return null; }
  }
  DATA.brackets[key] = d;
  return d;
}

/* ---------------------------------------------------------------- helpers */
const pIdx = (idx) => DATA.players[idx] || null;
let NAME_COUNT = {};
function computeNameCounts() {
  const c = {};
  for (const k in DATA.players) { const n = DATA.players[k] && DATA.players[k].n; if (n) c[n] = (c[n] || 0) + 1; }
  NAME_COUNT = c;
}
const nameHint = (p) => (p && NAME_COUNT[p.n] > 1 && p.b ? ` · ${p.b}년생` : '');
const pName = (idx) => (pIdx(idx) || {}).n || '';
const pTeam = (idx) => (pIdx(idx) || {}).t || '';

function searchPlayers(q, limit = 40) {
  const key = q.trim().toLowerCase();
  const list = [];
  for (const idx in DATA.players) {
    const p = DATA.players[idx];
    if (!p || !p.n) continue;
    if (key) {
      const hay = (p.n + ' ' + (p.t || '') + ' ' + (p.lv || '') + ' ' + (p.div || '')).toLowerCase();
      if (!hay.includes(key)) continue;
    }
    list.push(idx);
  }
  list.sort((x, y) => {
    const a = DATA.players[x], b = DATA.players[y];
    const ax = (a.det ? 1 : 0) + (a.rate || 0) / 100;
    const bx = (b.det ? 1 : 0) + (b.rate || 0) / 100;
    if (key) {
      const ax2 = a.n.startsWith(key) ? 1 : 0, bx2 = b.n.startsWith(key) ? 1 : 0;
      if (ax2 !== bx2) return bx2 - ax2;
    }
    return bx - ax;
  });
  return list.slice(0, limit);
}

function recText(p) {
  if (!p) return '기록 없음';
  if (p.w == null) return '전산망 기록 없음';
  const tail = p.rs === 'm' ? ' · 경기 로그' : '';
  return `${p.w}승 ${p.l}패${p.rate != null ? ` (${p.rate}%)` : ''}${tail}`;
}

/* ---------------------------------------------------------------- rating
   원칙
   1) "기록 없음"은 "평균"이 아니라 "미검증"이다. 중립값 0.5를 주면 전적이 많은
      선수가 무기록 선수에게 밀리므로, 무기록은 낮은 기본값(PRIOR_RATE)에서 출발한다.
   2) 표본이 적은 지표는 표본 보정(베이즈 평활)을 거쳐, 1~3승짜리 선수가 다전
      선수를 앞서지 못하게 한다.
   3) 데이터가 없는 항목은 가중 합계에서 빼고, 남은 항목의 가중치를 다시 1로
      맞춘다(재정규화). 없는 데이터가 0점처럼 깎아먹지 않게 한다.
*/
const PRIOR_RATE = 0.25;   // 전산망 기록 0건(미출전·신예) 기본 승률
const RATE_PRIOR_W = 2;    // 베이즈 보정: (w+2)/(w+l+6)
const RATE_PRIOR_G = 6;

/* ---------------------------------------------------------------- v20 모델 파라미터
   2026-12-03 백테스트(scripts/backtest_model.py: 끝난 전국대회 체급들의 실제 승자·메달과 대조)로 고른 값.
   앱은 이 객체만 읽으므로, 계산 규칙을 바꿀 때는 여기 값만 손보면 된다. */
const MODEL = {
  recency: [1.0, 0.5, 0.2],   // 입상 최근성 — 최근 1년 / 1~2년 / 2년 이상
  lowerDivFactor: 0.3,        // 하위 종별(초등부→중학부 등) 입상 가중치 — 종별이 바뀌면 과거 성적은 약하게
  formW: 0.26,                // 항목 가중치(재정규화 전)
  recordW: 0.10,
  recentW: 0.12,
  h2hW: 0.14,
  finishW: 0.24,
  techW: 0.16,
  formNorm: 5,                // 입상 점수 포화 상수 1-exp(-pts/formNorm)
  k: 8,                       // 로지스틱 기울기 — 2025·2026 경기 3.3만 건에서 확률 보정(NLL)이 가장 좋은 값
};

function hasRecord(p) {
  return !!(p && p.w != null && (p.w + p.l) > 0);
}
function smoothedRate(p) {
  if (!hasRecord(p)) return PRIOR_RATE;
  return (p.w + RATE_PRIOR_W) / (p.w + p.l + RATE_PRIOR_G);
}
function medalScore(p) {   // 대진표 간이 강도용 입상 점수(0~1)
  if (!p) return 0;
  const pts = (p.g || 0) * 3 + (p.s || 0) * 2 + (p.bz || 0);
  return pts ? 1 - Math.exp(-pts / 6) : 0;
}
/** 승리 방식 분포 — 표본 보정(1~3승의 100%를 그대로 믿지 않는다) */
function methodProfile(p) {
  const w = (p && p.wm && p.wm.w) || null;
  const n = w ? ['한판', '절반', '지도', '기타'].reduce((s2, k) => s2 + (w[k] || 0), 0) : 0;
  if (!n) return { ippon: null, waza: null, shido: null, etc: null, wins: 0, denom: 0 };
  const d = n + 4;   // 1승 100% → 50%, 다전 선수는 실제 비율로 수렴
  return {
    ippon: ((w['한판'] || 0) + 1.5) / d,
    waza: ((w['절반'] || 0) + 0.8) / d,
    shido: ((w['지도'] || 0) + 0.5) / d,
    etc: ((w['기타'] || 0) + 0.5) / d,
    wins: n, denom: d,
  };
}
/** 한판 결정력(0~1). 산출 불가(경기 기록 0건)면 null → 비교 항목에서 제외 */
function finishRate(p) {
  return methodProfile(p).ippon;
}
/** 대진표용 간이 강도(0~1) */
function strength(p) {
  const s = smoothedRate(p), m = medalScore(p), f = finishRate(p);
  if (f == null) return 0.62 * s + 0.38 * m;   // 한판 결정력 자료가 없으면 전적·입상만
  return 0.52 * s + 0.30 * m + 0.18 * f;
}

const MEDAL_W = { '금메달': 3, '은메달': 2, '동메달': 1 };

/* ---------------------------------------------------------------- 전국 엘리트 대회 판별
   최근 입상 점수는 '대한유도회 전국 엘리트 대회'만 반영한다.
   수집 범위(DATA.tIndex)에는 시·도 회장기·광역시 체육대회·선발전처럼 이름에 '회장기'·
   '체육대회'가 들어 수집 필터를 통과한 지역 대회가 섞여 있다. 이를 그대로 점수에 넣으면
   생활체육·시도 메달이 많은 선수가 전국 엘리트 성적보다 과대평가된다(김성현 50518 사례).
   전국 본선 대회명만 남기고, 선발전·평가대회는 본선 이름을 함께 가진 경우만 인정. */
const ELITE_NOT_NATIONAL = /생활체육|생체|동호인|시장배|시장기|교육감|구청장|군수|KATA|테스트|동아리/;
const ELITE_REGION = /서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주특별|수원|성남|안양|광명|시흥|파주|하남|화성|과천|김포|남양주|오산|평택|의정부|춘천|청주|천안|전주|창원|포항|구미|호서/;
const ELITE_REGIONAL_TITLE = /회장기|회장배|시장기|시장배|교육감|지사배|체육대회|체육대축전|도민체전|기념|체육회장배/;
const ELITE_QUALIFIER = /선발전|선발대회|예선|평가전|평가대회/;
const ELITE_FINALS = /전국유도대회|국제유도대회|Jeju\s*cup|연맹전|전국청소년유도선수권|문화체육관광부장관|전국체육고등학교|전국소년체육대회|전국체육대회|YMCA|교보생명|청풍기|양구평화컵|철원컵|김천컵|제주컵|용인대|양평몽양컵|순천만국가정원컵/;
const ELITE_NATIONAL = /전국|국제|International|Jeju/i;

/** 전국 엘리트 대회인가 (시·도 대회·선발전·생활체육 제외)
    v14: 수집 대회 목록(DATA.tIndex, 2025~2026)에 없는 과거(2024년 등) 대회도
    이름 규칙만으로 판별한다 — 2024 회장기·전국소년체육대회·양구평화컵처럼
    정식 전국 대회가 '점수 미반영'으로 빠지던 문제를 고치기 위해서다. */
function isEliteTournament(t) {
  if (!t) return false;
  const nm = String(t.name || '').replace(/\s+/g, ' ').trim();
  if (!nm) return false;
  if (ELITE_NOT_NATIONAL.test(nm)) return false;                 // 생활체육·시장기·교육감배 등
  if (ELITE_REGION.test(nm) && ELITE_REGIONAL_TITLE.test(nm)) return false;   // 시·도 회장기·시장배·도민체전
  if (ELITE_QUALIFIER.test(nm) && !/겸|및/.test(nm)) return false;            // 단독 선발전·예선
  return ELITE_NATIONAL.test(nm) || ELITE_FINALS.test(nm);
}

/** 수집 목록에 없는 과거 대회의 가상 항목 — 이름의 연도(없으면 입상 연도)로 날짜를 만든다.
    최근성 가중치가 1년/2년 경계라 연도만 알아도 판정이 같고, as-of 비교에도 쓸 수 있다. */
function pastTournament(item) {
  const name = String((item && item.n) || '').trim();
  const ym = /(20\d\d)/.exec(name);
  const year = (ym && ym[1]) || String((item && item.y) || '');
  const day = year ? `${year}-07-01` : '';
  return { id: 'past:' + name, name: name, lastGameDay: day, year: year || null, past: true };
}

/* ach(대회 성적)에는 대회 ID가 없어 대회명으로 찾는다. tIndex가 갱신되면 다시 만든다. */
let ELITE_MAP = null;
function eliteTournamentByName(name) {
  const n = DATA.tIndex ? Object.keys(DATA.tIndex).length : 0;
  if (!ELITE_MAP || ELITE_MAP.n !== n) {
    const map = {};
    for (const id in DATA.tIndex) {
      const t = DATA.tIndex[id];
      if (t && isEliteTournament(t)) map[t.name] = t;
    }
    ELITE_MAP = { n, map };
  }
  return (name && ELITE_MAP.map[name]) || null;
}

/** 입상 기록이 최근 입상 점수에 반영되는지 — 반영되면 그 대회, 아니면 null */
function eliteTournamentOf(item) {
  if (!item) return null;
  const hit = MEMO.elite.get(item);
  if (hit !== undefined) return hit;
  const v = eliteTournamentOfRaw(item);
  MEMO.elite.set(item, v);
  return v;
}
function eliteTournamentOfRaw(item) {
  const t = item.g ? (DATA.tIndex || {})[item.g] : eliteTournamentByName(item.n);
  if (t) {
    if (!isEliteTournament(t)) return null;
    if (/생활체육|동호인/.test((item.d || '') + ' ' + (item.n || ''))) return null;
    return t;
  }
  // 수집 목록에 없는 과거 대회 — 이름 규칙으로 전국 엘리트만 인정한다
  if (!item.n || !isEliteTournament({ name: item.n })) return null;
  if (/생활체육|동호인/.test((item.d || '') + ' ' + (item.n || ''))) return null;
  return pastTournament(item);
}

/** 최근성 가중치 — 최근 1년 / 작년(1~2년) / 2년 이상 (v20: MODEL.recency)
    과거 전국대회 입상도 누락되지 않게 하되 최신 성적의 변별력을 키운다. */
function recency(dateStr, now = Date.now()) {
  if (!dateStr) return MODEL.recency[2];
  const t = parseDay(dateStr);
  if (isNaN(t)) return MODEL.recency[2];
  const days = (now - t) / 86400000;
  if (days <= 365) return MODEL.recency[0];
  if (days <= 730) return MODEL.recency[1];
  return MODEL.recency[2];
}

/** 종별 서열 — 초등 1, 중학 2, 고등 3, 대학·일반 4. 모르는 이름은 0. */
function divisionRank(name) {
  const s = String(name || '');
  if (/초등/.test(s)) return 1;
  if (/중학/.test(s)) return 2;
  if (/고등/.test(s)) return 3;
  if (/대학|일반/.test(s)) return 4;
  return 0;
}
/** 입상이 지금보다 하위 종별에서 난 것인가 — 초등부 금메달을 중학부 예측에 그대로 쓰지 않는다.
    (김지후 45141: 2025 초등부 금4·동1 → 2026 제주컵 중학부 -55kg 예상 1위로 과대평가된 사례) */
function lowerDivision(medalDiv, nowDiv) {
  const m = divisionRank(medalDiv), n = divisionRank(nowDiv);
  return m > 0 && n > 0 && m < n;
}

/** 최근 입상 점수 — 전국 엘리트 대회 입상만 반영, 없으면 0 (없는 기록을 0.35점으로 대체하지 않는다)
    asOf(대회 전 기준)가 있으면 그 대회 시작일을 '지금'으로 놓고 최근성을 계산한다. */
function formScore(detail, asOf) {
  if (!detail || !detail.i) return formScoreRaw(detail, asOf);
  const m = memoMap(MEMO.form, detail);
  const k = asOfKeyOf(asOf);
  const hit = m.get(k);
  if (hit) return hit;
  const v = formScoreRaw(detail, asOf);
  m.set(k, v);
  return v;
}
function formScoreRaw(detail, asOf) {
  let pts = 0, n = 0, gold = 0, silver = 0, bronze = 0, dropped = 0, demoted = 0;
  const now = asOf && asOf.sdate ? parseDay(asOf.sdate) : Date.now();
  const nowDiv = (detail && DATA.players[detail.i] && DATA.players[detail.i].div) || (detail && detail.div) || '';
  const divW = (m) => {
    if (!lowerDivision(m.d, nowDiv)) return 1;
    demoted += 1;
    return MODEL.lowerDivFactor;
  };
  for (const m of ((detail && detail.med) || [])) {
    const w = MEDAL_W[m.r];
    if (!w) continue;
    const t = eliteTournamentOf(m);
    if (!t) { dropped += 1; continue; }   // 생활체육·시도 대회·미수집 대회는 점수 미반영
    const date = t.lastGameDay || (m.y ? `${m.y}-07-01` : '');
    if (!beforeAsOf(m.g || t.id, medalDate(m) || date, asOf)) continue;   // as-of 이후 입상은 제외
    pts += w * recency(date, now) * divW(m);
    n += 1;
    if (w === 3) gold += 1; else if (w === 2) silver += 1; else bronze += 1;
  }
  // 8강·16강 성적은 소폭 가산(전국 엘리트 대회만, 대회 마지막 경기일 기준)
  for (const a of ((detail && detail.ach) || [])) {
    if (MEDAL_W[a.r] || !/8강|16강/.test(a.r || '')) continue;
    const t = eliteTournamentOf(a);
    if (!t) continue;
    if (!beforeAsOf(a.g || t.id, medalDate(a) || t.lastGameDay || '', asOf)) continue;
    pts += 0.15 * recency(t.lastGameDay || (a.y ? `${a.y}-07-01` : ''), now) * divW(a);
  }
  return { norm: pts > 0 ? 1 - Math.exp(-pts / MODEL.formNorm) : 0, pts, medals: n, gold, silver, bronze, dropped, demoted };
}

/* ---------------------------------------------------------------- 좌/우 기술 성향 (v14)
   상세 파일의 lr = [좌득, 우득, 좌실, 우실], lr_list = [[기술, 좌득, 우득, 좌실, 우실], …]
   (전산망 analysis-match-skill.asp). 누르기·조르기·꺾기·되치기·굳히기는 전산망이
   좌/우를 나누지 않아 이 합계에서 빠져 있다 — 그래서 비율은 '던지는 기술' 기준이다. */
function lrData(detail) {
  const lr = detail && detail.lr;
  if (!Array.isArray(lr) || lr.length < 4) return null;
  const list = (detail.lr_list || []).filter((r) => Array.isArray(r) && r[0]);
  return { lr: lr.map((x) => Number(x) || 0), list };
}
function lrMap(detail) {
  const m = {};
  ((detail && detail.lr_list) || []).forEach((r) => { if (r && r[0]) m[r[0]] = r; });
  return m;
}
/** 성향 판정 (v23) — 좌·우 각 3회 이상이고 **40~60%(6:4 이내)**면 '양쪽 구사',
    한쪽이 60%를 넘으면 그쪽 주력. (v22까지는 양쪽 25% 이상을 양쪽 구사로 봐서 8:2·7:3도
    양손잡이로 잡혔다 — 사용자 지적 "20 대 80도 양손잡이로 기입되던데 6대4 정도까지가 맞지 않을까".)
    던지는 기술(득점) 기준이고, 득점 기록이 없을 때만 실점으로 본다.
    표본이 3회 미만이면 성향을 단정하지 않는다(바·배지 모두 숨김). */
function lrTendency(detail) {
  const d = lrData(detail);
  if (!d) return null;
  const [gl, gr, ll, rr] = d.lr;
  const gain = gl + gr, loss = ll + rr;
  const useGain = gain > 0;
  const basis = useGain ? gain : loss;
  if (basis < 3) return null;
  const left = useGain ? gl : ll, right = useGain ? gr : rr;
  const lp = Math.round((left * 100) / basis), rp = 100 - lp;
  let label = '좌우 균형', cls = 'mix';
  if (!useGain) { label = '실점 좌우'; cls = 'mix'; }
  else if (left >= 3 && right >= 3 && lp >= 40 && rp >= 40) { label = '양쪽 구사'; cls = 'both'; }
  else if (rp > 60) { label = '우측 주력'; cls = 'right'; }
  else if (lp > 60) { label = '좌측 주력'; cls = 'left'; }
  return { gl, gr, ll, rr, gain, loss, basis, useGain, left, right, lp, rp, label, cls };
}
/** 기술 한 줄의 좌/우 분리 — '좌 4 · 우 10' (없으면 빈 문자열) */
function lrSideText(detail, tech, kind) {
  const row = lrMap(detail)[tech];
  if (!row) return '';
  const l = kind === 'win' ? row[1] : row[3];
  const r = kind === 'win' ? row[2] : row[4];
  if (!l && !r) return '';
  return `좌 ${l} · 우 ${r}`;
}
/** 한 줄짜리 표기 — '업어치기 14회 (좌 4 · 우 10)' */
function lrCounts(detail, tech, kind) {
  const s = lrSideText(detail, tech, kind);
  return s ? ` (${s})` : '';
}
function lrBadge(detail) {
  const t = lrTendency(detail);
  return t ? `<span class="lr-badge ${t.cls}">${esc(t.label)}</span>` : '';
}
function lrBar(detail) {
  const t = lrTendency(detail);
  if (!t) return '';
  return `<div class="lr-bar" title="좌 ${t.lp}% · 우 ${t.rp}%">` +
    `<i class="l" style="width:${t.lp}%">${t.lp >= 18 ? `좌 ${t.lp}%` : ''}</i>` +
    `<i class="r" style="width:${t.rp}%">${t.rp >= 18 ? `우 ${t.rp}%` : ''}</i></div>`;
}

/* ---------------------------------------------------------------- 대회 전 기준(as-of)
   이미 끝났거나 진행 중인 대회의 대진표를 예측할 때는 그 대회 '직전'까지의 기록만
   써야 한다. 오늘 기준 누적 데이터를 그대로 쓰면 그 경기 자신의 결과(승/패)와 이후
   대회 기록이 예측에 섞여 들어가 예측이 아니라 정답 맞히기가 된다.
   - 전적: 상세 파일의 tours([[gid, 승, 패, 입상코드], ...])로 대회 단위 분리
   - 입상: med/ach 를 대회 시작일로 필터
   - 맞대결: h2h 경기의 날짜·대회ID로 필터(그 대회 당일 경기는 제외)
   - 기술 통계(skills)·승리 방식(wm)은 전산망이 누적값만 주므로 시점 분리 불가 → 화면에 표기 */

/** 대회 시작일(첫 경기일) — 없으면 마지막 경기일 */
function tourStart(gid) {
  const k = String(gid || '');
  const hit = MEMO.tourStart.get(k);
  if (hit != null) return hit;
  const t = (DATA.tIndex || {})[gid];
  const v = t ? String(t.sdate || t.lastGameDay || '').slice(0, 10) : '';
  MEMO.tourStart.set(k, v);
  return v;
}

/** 대회 ID → as-of 컨텍스트 */
function asOfFor(gid) {
  const t = (DATA.tIndex || {})[gid];
  if (!t) return null;
  const sdate = tourStart(gid);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(sdate)) return null;
  return { gid: String(gid), name: t.name || '', sdate: sdate, year: t.year || null };
}

/** 그 기록이 as-of 기준일 '이전'인가 — 같은 대회(당일 포함)와 이후 기록은 제외 */
function beforeAsOf(gid, date, asOf) {
  if (!asOf || !asOf.sdate) return true;
  if (gid && asOf.gid && String(gid) === String(asOf.gid)) return false;
  const d = String(date || '').slice(0, 10) || (gid ? tourStart(gid) : '');
  if (!d) return true;                 // 날짜를 모르는 기록은 버리지 않는다
  return d < asOf.sdate;
}

/** 입상 기록의 시즌 연도 — 대회 ID의 연도를 우선(전산망 응답의 y가 비어 있는 경우가 많다) */
function medalYear(m) {
  if (!m) return '';
  if (m.g && DATA.tIndex[m.g]) return String(DATA.tIndex[m.g].year || '');
  if (m.n) {
    const t = (DATA.tournaments || []).find((x) => x.name === m.n);
    if (t) return String(t.year || '');
  }
  return String(m.y || '');
}

/** 시즌·통산 입상 개수 — {gold, silver, bronze} */
function medalTally(list, year) {
  const out = { gold: 0, silver: 0, bronze: 0 };
  (list || []).forEach((m) => {
    if (year && String(medalYear(m)) !== String(year)) return;
    const r = String(m.r || '');
    if (r.indexOf('금') >= 0) out.gold += 1;
    else if (r.indexOf('은') >= 0) out.silver += 1;
    else if (r.indexOf('동') >= 0) out.bronze += 1;
  });
  return out;
}

/** 입상 기록의 대회 날짜 — gid 우선, 없으면 대회명, 그것도 없으면 연도 말 */
function medalDate(m) {
  if (!m) return '';
  const hit = MEMO.medalDate.get(m);
  if (hit != null) return hit;
  let v = '';
  if (m.g && DATA.tIndex[m.g]) v = tourStart(m.g);
  else if (m.n) {
    const t = (DATA.tournaments || []).find((x) => x.name === m.n);
    if (t) v = tourStart(t.id);
    if (!v) {
      const e = eliteTournamentByName(m.n);   // 수집 목록에 없는 과거 대회(이름 규칙) — ELITE_MAP를 채우며 찾는다
      if (e) v = tourStart(e.id);
    }
  }
  if (!v) v = m.y ? `${m.y}-12-31` : '';
  MEMO.medalDate.set(m, v);
  return v;
}

/** as-of 시점의 선수 뷰(전적·입상·맞대결을 그 대회 이전 기록만으로)
    detail을 넘기면 그것을 쓴다(테스트·대진표처럼 DATA.details 밖에서 계산할 때). */
function asOfView(idx, asOf, detail) {
  // 밖에서 넘긴 상세(테스트 등)는 캐시하지 않는다
  if (detail && detail !== DATA.details[idx]) return asOfViewRaw(idx, asOf, detail);
  const d = DATA.details[idx] || null;
  const key = `${idx}|${asOfKeyOf(asOf)}|${d ? 1 : 0}`;
  const hit = MEMO.view.get(key);
  if (hit) return hit;
  const v = asOfViewRaw(idx, asOf, detail);
  MEMO.view.set(key, v);
  return v;
}
function asOfViewRaw(idx, asOf, detail) {
  const p = pIdx(idx) || {};
  const d = detail || DATA.details[idx] || null;
  if (!asOf) return { p: p, detail: d, asOf: false };
  if (!d) return { p: Object.assign({}, p, { w: 0, l: 0, rate: 0 }), detail: null, asOf: true, unknown: true };
  const tours = d.tours || [];
  if (!tours.length) return { p: p, detail: d, asOf: true, unknown: true };   // 구버전 상세 파일
  let w = 0, l = 0, g = 0, s = 0, bz = 0, n = 0;
  tours.forEach((r) => {
    const gid = r[0], tw = r[1] || 0, tl = r[2] || 0, med = r[3] || 0;
    if (!beforeAsOf(gid, tourStart(gid), asOf)) return;
    w += tw; l += tl; n += 1;
    if (med === 3) g += 1; else if (med === 2) s += 1; else if (med === 1) bz += 1;
  });
  const med = (d.med || []).filter((m) => beforeAsOf(m.g, medalDate(m), asOf));
  const mm = medalTally(med, null);      // 입상 개수도 그 시점까지의 것만
  const pv = Object.assign({}, p, {
    w: w, l: l, rate: (w + l) ? Math.round(w * 100 / (w + l)) : 0,
    g: mm.gold, s: mm.silver, bz: mm.bronze,
  });
  const ach = (d.ach || []).filter((a) => beforeAsOf(a.g, medalDate(a), asOf));
  const h2h = {};
  for (const k in (d.h2h || {})) {
    const ms = ((d.h2h[k] || {}).m || []).filter((m) => beforeAsOf(m.g, m.d, asOf));
    if (!ms.length) continue;
    const wins = ms.filter((m) => String(m.w) === String(idx)).length;
    h2h[k] = { w: wins, l: ms.length - wins, m: ms };
  }
  return {
    p: pv, detail: Object.assign({}, d, { med: med, ach: ach, h2h: h2h }),
    asOf: true, tours: n, games: w + l, medalsBefore: g + s + bz,
  };
}

/* ---------------------------------------------------------------- 최근 1년 전적 (v20)
   통산 전적은 초등부·옛 체급 시절까지 포함해 오래된 기록이 최근 폼을 가린다.
   tours([[gid, 승, 패, 입상코드], …])에서 as-of 기준 1년 이내 대회만 골라
   베이즈 보정 승률을 낸다. 최근 1년 경기가 없으면 null(비교 항목에서 제외). */
function recentRecord(detail, asOf, days) {
  if (!detail || !detail.i) return recentRecordRaw(detail, asOf, days);
  const m = memoMap(MEMO.recent, detail);
  const k = `${asOfKeyOf(asOf)}|${days || 365}`;
  const hit = m.get(k);
  if (hit !== undefined) return hit;
  const v = recentRecordRaw(detail, asOf, days);
  m.set(k, v);
  return v;
}
function recentRecordRaw(detail, asOf, days) {
  const now = asOf && asOf.sdate ? parseDay(asOf.sdate) : Date.now();
  const win = (days || 365) * 86400000;
  let w = 0, l = 0, n = 0;
  for (const r of ((detail && detail.tours) || [])) {
    const gid = r[0];
    const start = tourStart(gid);
    if (!beforeAsOf(gid, start, asOf)) continue;
    const t = parseDay(start);
    if (isNaN(t) || now - t > win) continue;
    w += r[1] || 0; l += r[2] || 0; n += 1;
  }
  if (!n) return null;
  return { w: w, l: l, n: n, rate: (w + RATE_PRIOR_W) / (w + l + RATE_PRIOR_G) };
}

function shidoRate(p) {  const l = (p && p.wm && p.wm.l) || null;
  if (!l) return 0;
  const tot = Object.values(l).reduce((a, b) => a + b, 0) || 1;
  return (l['지도'] || 0) / tot; // 지도패 비중(위험도)
}

/* 기술 상성: 공격수의 득점 기술 분포 × 수비수의 실점 기술 분포 */
function techOverlap(aWinList, bLossList) {
  const aWin = {}, bLoss = {};
  (aWinList || []).forEach(([t, n]) => { aWin[t] = (aWin[t] || 0) + n; });
  (bLossList || []).forEach(([t, n]) => { bLoss[t] = (bLoss[t] || 0) + n; });
  const aTot = Object.values(aWin).reduce((x, y) => x + y, 0) || 1;
  const bTot = Object.values(bLoss).reduce((x, y) => x + y, 0) || 1;
  let q = 0;
  const hits = [];
  for (const t in aWin) {
    const s = (aWin[t] / aTot) * (bLoss[t] || 0) / bTot;
    if (s > 0) { q += s; hits.push({ t, s, atk: aWin[t], def: bLoss[t] }); }
  }
  hits.sort((x, y) => y.s - x.s);
  return { q: clamp(q * 2.6, 0, 1), hits: hits.slice(0, 2) };
}

/* ---------------------------------------------------------------- prediction */
function predict(aIdx, bIdx, aDetail, bDetail, asOf) {
  const av = asOfView(aIdx, asOf, aDetail), bv = asOfView(bIdx, asOf, bDetail);
  const a = av.p, b = bv.p;
  const aD = (asOf ? av.detail : aDetail) || {};
  const bD = (asOf ? bv.detail : bDetail) || {};
  const aKnown = asOf ? !!(av.detail) : !!aDetail;
  const bKnown = asOf ? !!(bv.detail) : !!bDetail;         // 상세 파일 유무
  const aHas = !!(aD.skills && aD.skills.win && aD.skills.win.length);
  const bHas = !!(bD.skills && bD.skills.win && bD.skills.win.length);

  const comp = [];
  // 1) 최근 입상 점수 — 양쪽 모두 입상 0건일 때만 비교 제외
  const af = formScore(aD, asOf), bf = formScore(bD, asOf);
  comp.push({
    key: 'form', label: '최근 입상 점수', w: MODEL.formW,
    a: af.norm, b: bf.norm,
    muted: !(aKnown && bKnown) || !(af.medals || bf.medals),
    note: `금3·은2·동1점 × 최근성(전국 엘리트) · A ${af.medals}건${af.medals ? `(${fmtMedals(af)})` : ''} / ` +
      `B ${bf.medals}건${bf.medals ? `(${fmtMedals(bf)})` : ''}` +
      (af.dropped + bf.dropped ? ` · 생활체육·시도 ${af.dropped + bf.dropped}건은 미반영` : '') +
      (af.demoted + bf.demoted ? ` · 하위 종별 ${af.demoted + bf.demoted}건은 약하게` : '') +
      (asOf ? ' · 대회 전까지의 입상만' : ''),
  });
  // 2) 통산 전적 — 무기록은 기본 25%에서 출발
  comp.push({
    key: 'record', label: '통산 전적(보정 승률)', w: MODEL.recordW,
    a: smoothedRate(a), b: smoothedRate(b),
    note: `${recText(a)} / ${recText(b)}` +
      `${!hasRecord(a) || !hasRecord(b) ? ' · 무기록은 기본 25%' : ''}` +
      (asOf ? ` · 대회 전 수집 기록(${av.tours || 0}개 대회)` : ''),
  });
  // 3) 최근 1년 전적 — 통산 전적과 달리 옛 종별·수년 전 기록이 섞이지 않는 최근 폼
  const ar = recentRecord(aD, asOf), br = recentRecord(bD, asOf);
  comp.push({
    key: 'recent', label: '최근 1년 전적', w: MODEL.recentW,
    a: ar ? ar.rate : PRIOR_RATE, b: br ? br.rate : PRIOR_RATE,
    muted: !(ar || br),
    note: (ar ? `A ${ar.w}승${ar.l}패(${ar.n}개 대회)` : 'A 최근 1년 경기 없음 → 기본 25%') + ' / ' +
      (br ? `B ${br.w}승${br.l}패(${br.n}개 대회)` : 'B 최근 1년 경기 없음 → 기본 25%'),
  });
  // 4) 맞대결 — 경기 수가 적으면 가중치를 낮춘다(1경기 18%는 과하다)
  const h2h = (aD.h2h && aD.h2h[bIdx]) || (bD.h2h && bD.h2h[aIdx]) || null;
  let aw = 0, bw = 0;
  if (h2h) { aw = h2h.w || 0; bw = h2h.l || 0; }
  const meets = aw + bw;
  const h2hA = meets ? (aw + 0.5) / (meets + 1) : 0.5;
  comp.push({
    key: 'h2h', label: '맞대결 전적', w: meets ? MODEL.h2hW * clamp(0.55 + 0.15 * meets, 0, 1) : MODEL.h2hW,
    a: h2hA, b: 1 - h2hA, muted: !meets,
    note: (meets ? `${aw}승 ${bw}패 (${meets}경기)` : '맞대결 기록 없음') +
      (asOf ? ' · 이 대회 당일 경기는 제외' : ''),
  });
  // 4) 승리 방식(한판 결정력) — 표본 보정. 한쪽만 기록이 있으면 없는 쪽은 0(미검증)으로 반영해
  //    '기록 없음'이 면제처럼 이득을 보지 않게 한다.
  const am = methodProfile(a), bm = methodProfile(b);
  const amOk = am.ippon != null, bmOk = bm.ippon != null;
  comp.push({
    key: 'finish', label: '한판 결정력(승리 방식)', w: MODEL.finishW,
    a: amOk ? am.ippon : 0, b: bmOk ? bm.ippon : 0,
    muted: !(amOk || bmOk),
    note: (amOk
      ? `A 한판 ${Math.round(am.ippon * 100)}%·절반 ${Math.round(am.waza * 100)}% (${am.wins}승) / ` +
        (bmOk ? `B 한판 ${Math.round(bm.ippon * 100)}%·절반 ${Math.round(bm.waza * 100)}% (${bm.wins}승)` : 'B 한판 기록 없음 → 0%')
      : (bmOk ? `A 한판 기록 없음 → 0% / B 한판 ${Math.round(bm.ippon * 100)}% (${bm.wins}승)` : '양쪽 경기 기록 없음')) +
      (asOf ? ' · 승리 방식은 전산망 누적' : ''),
  });
  // 5) 기술 상성 — 양쪽 기술 자료가 있을 때만. 표본(경기 수)이 적은 쪽이 있으면
  //    점수를 0.5(중립)로 수축해, 1~3경기짜리 선수의 작은 기록이 판을 뒤집지 못하게 한다.
  const ovA = techOverlap(aD.skills?.win, bD.skills?.loss);
  const ovB = techOverlap(bD.skills?.win, aD.skills?.loss);
  const sumQ = ovA.q + ovB.q || 1;
  const aGames = (a.w || 0) + (a.l || 0), bGames = (b.w || 0) + (b.l || 0);
  const techRel = clamp(Math.min(aGames, bGames) / 8, 0, 1);   // 8경기 이상은 100% 신뢰
  const techA = 0.5 + (ovA.q / sumQ - 0.5) * techRel;
  const techB = 1 - techA;
  const techN = Math.min(aD.skills?.wt || 0, bD.skills?.lt || 0, bD.skills?.wt || 0, aD.skills?.lt || 0);
  const techOk = aHas && bHas && (ovA.q > 0 || ovB.q > 0);
  comp.push({
    key: 'tech', label: '기술 상성', w: techOk ? MODEL.techW * clamp(techN / 12, 0.4, 1) : MODEL.techW,
    a: techA, b: techB, muted: !techOk,
    note: techOk
      ? `A 주특기 → B 약점 적중 ${Math.round(ovA.q * 100)} · B 주특기 → A 약점 적중 ${Math.round(ovB.q * 100)}` +
        (techRel < 1 ? ` · 표본 보정 ${Math.round(techRel * 100)}%(${aGames}·${bGames}경기)` : '')
      : '기술 데이터 부족(일부 선수 기록 없음)',
  });

  // 데이터가 있는 항목만으로 가중치를 재정규화한다.
  let wsum = 0;
  comp.forEach((c) => { c.muted = !!c.muted; if (!c.muted) wsum += c.w; });
  comp.forEach((c) => { c.wEff = c.muted || !wsum ? 0 : c.w / wsum; });
  // 기술 상성은 보조 근거다 — 재정규화 뒤에도 전체의 30%를 넘지 않게 하고, 넘친 몫은 통산 전적으로 돌린다.
  const techC = comp.find((c) => c.key === 'tech');
  const recC = comp.find((c) => c.key === 'record');
  if (techC && recC && !techC.muted && !recC.muted && techC.wEff > 0.30) {
    recC.wEff += techC.wEff - 0.30;
    techC.wEff = 0.30;
  }
  let D = 0;
  comp.forEach((c) => {
    c.diff = (c.a || 0) - (c.b || 0);
    c.contrib = c.wEff * c.diff;
    D += c.contrib;
  });
  const k = MODEL.k;
  const pA = clamp(logistic(k * D), 0.03, 0.97);
  return { comp, pA, pB: 1 - pA, D, wsum, h2h: { aw, bw, meets, list: h2h?.m || [] },
    ovA, ovB, aHas, bHas, asOf: asOf || null, view: { a: av, b: bv } };
}

function fmtMedals(f) {
  return `금${f.gold} 은${f.silver} 동${f.bronze}`;
}

/**
 * 대진표용 예측 — 1:1 매치업(runMatchup)과 완전히 같은 predict()를 같은 입력으로 호출한다.
 * 상세 JSON은 drawBracket()에서 미리 로드해 DATA.details 캐시에 들어 있으므로 동기 호출이 가능하다.
 */
function predictPA(aIdx, bIdx, asOf) {
  // 같은 대진의 승률을 대진표·① 시합 전 예상·② 진행 중 예상이 세 번 계산하지 않게 한 번만 계산한다
  const key = `${aIdx}|${bIdx}|${asOfKeyOf(asOf)}|${DATA.details[aIdx] ? 1 : 0}${DATA.details[bIdx] ? 1 : 0}`;
  const hit = MEMO.pa.get(key);
  if (hit != null) return hit;
  const r = predict(aIdx, bIdx, DATA.details[aIdx] || null, DATA.details[bIdx] || null, asOf);
  MEMO.pa.set(key, r.pA);
  return r.pA;
}

/* ---------------------------------------------------------------- v24 다크호스 · 복병 경보
   '최근 폼이 통산보다 확실히 좋아진' 선수를 ⚡로 표시해 방심하지 않게 한다.
   · 최근 1년: 상세 tours([[gid, 승, 패, 입상코드], …])에서 오늘 기준 365일 안에 열린 대회만 합산
   · 통산: 상세 rec(전산망 누적 전적)
   · 후보 조건 — 최근 4경기 이상, 최근 승률 60% 이상, 통산 대비 +15%p 이상,
     그리고 (최근 1년 입상 있음 또는 통산 대비 +25%p 이상).
     이렇게 하면 2026 제주컵 참가 1,814명 중 22명(1.2%)만 붙어 대진표가 시끄러워지지 않는다.
   · 대회 전(as-of) 화면에서도 '요즘 폼'은 오늘 기준으로 본다 — 배지는 현재 위협도 신호다. */
const DH_MEMO = new WeakMap();
function darkHorseInfo(detail) {
  if (!detail || !detail.i) return null;
  const hit = DH_MEMO.get(detail);
  if (hit !== undefined) return hit;
  const out = darkHorseCalc(detail);
  DH_MEMO.set(detail, out);
  return out;
}
function darkHorseCalc(detail) {
  const rec = (detail && detail.rec) || null;
  const cw = (rec && rec.w) || 0, cl = (rec && rec.l) || 0, cg = cw + cl;
  if (cg < 4) return null;
  const career = cw / cg;
  const now = Date.now();
  const win = 365 * 86400000;
  let w = 0, l = 0, medals = 0, tours = 0;
  for (const r of ((detail && detail.tours) || [])) {
    const t = parseDay(tourStart(r[0]));
    if (isNaN(t) || now - t > win) continue;
    w += r[1] || 0; l += r[2] || 0; tours += 1;
    if ((r[3] || 0) >= 1) medals += 1;
  }
  const games = w + l;
  if (games < 4) return null;
  const rate = w / games;
  const gap = rate - career;
  if (rate < 0.6 || gap < 0.15) return null;
  if (!medals && gap < 0.25) return null;
  const ippon = (() => {
    const p = pIdx(detail.i) || {};
    const m = methodProfile(p);
    return m.ippon;
  })();
  return { w, l, games, rate, career, gap, medals, tours, ippon };
}
/** ⚡ 배지 HTML — 상세가 아직 없으면 아무것도 그리지 않는다(대진표는 render 전에 상세를 미리 받는다) */
function dhBadgeHTML(idx) {
  const info = darkHorseInfo(DATA.details[String(idx)] || null);
  if (!info) return '';
  const t = `다크호스 · 복병 — 최근 1년 ${info.w}승${info.l}패(${Math.round(info.rate * 100)}%) · ` +
    `통산 ${Math.round(info.career * 100)}%${info.medals ? ` · 최근 입상 ${info.medals}건` : ''}`;
  return `<span class="dh-badge" title="${esc(t)}" aria-label="다크호스 · 복병">⚡</span>`;
}
/** ---------------------------------------------------------------- v27 실제 시합 영상
   스포츠다이어리 전산망(match_video_info.asp)이 확인해 준 '실제 경기 영상'만 연결한다.
   저장 형식: "유튜브ID@시작초" (예: "lMHjcbIvw0o@2859") — 없으면 버튼도 그리지 않는다.
   v24의 '유튜브 일반 검색(유도 이름 소속)'은 엉뚱한 영상으로 보내므로 걷어냈다. */
function ytVideoURL(v) {
  const s = String(v || '').trim();
  if (!s) return '';
  const at = s.indexOf('@');
  const id = (at < 0 ? s : s.slice(0, at)).trim();
  if (!/^[A-Za-z0-9_-]{6,}$/.test(id)) return '';
  const sec = at < 0 ? NaN : parseInt(s.slice(at + 1), 10);
  return `https://www.youtube.com/watch?v=${id}` +
    (Number.isFinite(sec) && sec > 0 ? `&t=${sec}s` : '');
}

/** 대회 이름을 버튼에 들어갈 짧은 이름으로 — '2026 제주컵 전국유도대회' → '제주컵' */
function shortTourName(n) {
  let s = String(n || '')
    .replace(/^\d{4}\s*/, '')
    .replace(/^제\s*\d+\s*회\s*/, '')
    .replace(/\([^)]*\)/g, '')
    .trim();
  s = s.replace(/\s*전국유도대회$/, '')
    .replace(/\s*(전국)?(초·중·고등학교)?\s*유도연맹전$/, '')
    .trim();
  return s.length > 14 ? s.slice(0, 13) + '…' : s;
}

function tourLabel(gid) {
  const t = DATA.tIndex[String(gid || '')];
  return shortTourName(t && t.name ? t.name : '');
}

/** 최근 실제 시합 영상 — 상세(vids 최대 3건) 우선, 아직 안 왔으면 players.json의 vv 1건 */
function recentVideos(idx) {
  const key = idx == null ? '' : String(idx);
  if (!key) return [];
  const d = DATA.details[key];
  if (d && Array.isArray(d.vids) && d.vids.length) {
    return d.vids.map((x) => ({ g: String(x.g || ''), r: x.r || '', d: x.d || '', o: x.o || '', v: x.v || '' }))
      .filter((x) => ytVideoURL(x.v));
  }
  const vv = (pIdx(key) || {}).vv;
  if (Array.isArray(vv) && vv.length >= 4) {
    const one = { g: String(vv[0] || ''), r: vv[1] || '', d: vv[2] || '', o: '', v: vv[3] || '' };
    return ytVideoURL(one.v) ? [one] : [];
  }
  if (typeof vv === 'string' && ytVideoURL(vv)) return [{ g: '', r: '', d: '', o: '', v: vv }];
  return [];
}

/** 영상 1건의 버튼 문구 — '제주컵 · 64강' */
function videoWhere(x) {
  return [tourLabel(x.g), x.r].filter(Boolean).join(' · ');
}

/** 선수 상세용 — 최근 시합 영상 목록(최대 3건). 없으면 아무것도 그리지 않는다 */
function videoListHTML(idx) {
  const list = recentVideos(idx);
  if (!list.length) return '';
  return `<div class="vidlist">` + list.map((x, i) => {
    const url = ytVideoURL(x.v);
    const w = videoWhere(x);
    return `<a class="video-real" href="${url}" target="_blank" rel="noopener noreferrer">` +
      `<span class="vi">▶</span><b>${i === 0 ? '최근 시합 영상' : '시합 영상'}</b>` +
      `<s>${esc(w)}${x.o ? ` · vs ${esc(x.o)}` : ''}</s>` +
      `${x.d ? `<em>${esc(String(x.d).slice(2).replace(/-/g, '.'))}</em>` : ''}</a>`;
  }).join('') + `</div>`;
}

/* ---------------------------------------------------------------- tab switching */
function setTabUI(name) {
  state.tab = name;
  $$('.tabbtn').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  $$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === 'tab-' + name));
}

function showTab(name) {
  setTabUI(name);
  window.scrollTo({ top: 0, behavior: 'smooth' });
  if (name === 'home') { renderHomeBadges(); return; }
  if (name === 'bracket') { renderBracketTab(); scheduleLiveSync('tab'); }
  if (name === 'db') renderDb();
  // 1:1로 돌아올 때는 화면을 그대로 두지 않고 지금 기준(대회 전/오늘)으로 다시 계산한다
  if (name === 'matchup' && state.A && state.B) runMatchup();
}

function setTab(name, opts = {}) {
  if (name === state.tab) return;                 // 같은 탭 재클릭은 히스토리에 쌓지 않는다
  if (!opts.silent) saveCurrentEntry();           // 떠나는 화면의 스크롤 위치를 그 항목에 저장
  if (state.modal) { closeModalUI(); state.modal = null; }
  showTab(name);
  if (!opts.silent) pushHistory({ by: 0 });
}

/* ---------------------------------------------------------------- history (모바일 뒤로가기)
   폰의 뒤로가기(백키)가 앱 창을 닫아 버리지 않고 직전 화면으로 돌아가도록,
   탭 전환·대진표→1:1 이동·선수 시트/상세 열기를 브라우저 히스토리 항목으로 쌓는다.
   popstate로 복원하는 동안에는 HISTORY.restoring으로 같은 상태를 다시 push하지 않는다. */
const HISTORY = { restoring: false };
let popReq = 0;

function bracketScrollLeft() {
  const s = $('#bracketScroll');
  return s ? Math.round(s.scrollLeft) : 0;
}

function currentSnapshot(overrides) {
  return Object.assign({
    jp: 1,
    tab: state.tab,
    A: state.A || null,
    B: state.B || null,
    gid: state.gid || null,
    divisionIdx: state.divisionIdx | 0,
    levelCode: state.levelCode || null,
    asOfCtx: state.asOfCtx ? { ...state.asOfCtx } : null,
    asOfOn: !!state.asOf,
    sup: state.supportIdx != null ? String(state.supportIdx) : null,
    modal: state.modal ? { ...state.modal } : null,
    bx: state.tab === 'bracket' ? bracketScrollLeft() : 0,
    by: Math.round(window.scrollY || 0),
  }, overrides || {});
}

/** 지금 화면의 스크롤 위치를 현재 히스토리 항목에 다시 기록한다(떠나기 직전 호출) */
function saveCurrentEntry() {
  if (HISTORY.restoring || !history.state || !history.state.jp) return;
  history.replaceState(currentSnapshot(), '');
}

function pushHistory(overrides) {
  if (HISTORY.restoring) return;
  history.pushState(currentSnapshot(overrides), '');
}

/** 열려 있는 시트/상세를 히스토리 건드리지 않고 닫기만 한다 */
function closeModalUI() {
  $('#pickerOverlay').classList.add('hidden');
  const det = $('#dbDetail');
  if (det && !det.classList.contains('hidden')) {
    det.classList.add('hidden');
    $('#dbList').classList.remove('hidden');
    renderDbList();
  }
}

/** popstate로 도착한 히스토리 항목의 화면 상태를 그대로 복원한다 */
async function applySnapshot(st, req) {
  const wantModal = st.modal || null;
  if (!wantModal || wantModal.type !== 'picker') $('#pickerOverlay').classList.add('hidden');

  setTabUI(st.tab || 'matchup');
  state.A = st.A || null;
  state.B = st.B || null;
  refreshPickCard('A');
  refreshPickCard('B');
  if (st.gid && DATA.tIndex[st.gid]) state.gid = st.gid;
  if (typeof st.divisionIdx === 'number') state.divisionIdx = st.divisionIdx;
  if (st.levelCode) state.levelCode = st.levelCode;
  state.asOfCtx = st.asOfCtx ? { ...st.asOfCtx } : null;
  state.asOf = st.asOfOn && state.asOfCtx ? state.asOfCtx : null;
  state.supportIdx = st.sup != null ? String(st.sup) : null;   // v23 내 선수 서포트
  state.modal = wantModal;

  if (state.tab === 'bracket') {
    renderBracketTab();
    if (req !== popReq) return;
    await bracketDrawPromise;
    if (req !== popReq) return;
  } else if (state.tab === 'db') {    renderDb();
    if (wantModal && wantModal.type === 'dbdetail') {
      await openPlayer(wantModal.idx, { fromPop: true });
      if (req !== popReq) return;
    }
  } else if (state.tab === 'matchup') {
    await runMatchup();
    if (req !== popReq) return;
  }

  if (state.tab === 'bracket') {
    // 대진표는 라운드 컬럼을 다시 그리면서 scrollLeft를 0으로 리셋한다 — 렌더 후 보던 위치로 되돌린다
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    if (req !== popReq) return;
    const s = $('#bracketScroll');
    if (s) s.scrollLeft = Math.max(0, st.bx || 0);
    updateBracketEdges();
    scheduleLiveSync('history');                    // 뒤로가기로 대진표에 돌아와도 최신 전산망을 확인한다
  }
  window.scrollTo(0, Math.max(0, st.by || 0));

  if (wantModal && wantModal.type === 'picker') showPickerUI(wantModal.side);
}

window.addEventListener('popstate', (e) => {
  const st = e.state;
  if (!st || !st.jp) return;
  const req = ++popReq;
  HISTORY.restoring = true;
  applySnapshot(st, req)
    .catch(() => {})
    .finally(() => { if (req === popReq) HISTORY.restoring = false; });
});

/* ---------------------------------------------------------------- matchup UI */
/* ---------------------------------------------------------------- quick picks */
function recents() {
  try {
    return (JSON.parse(localStorage.getItem('judo.recent') || '[]') || [])
      .filter((i) => DATA.players[i]).slice(0, 5);
  } catch (e) { return []; }
}
function pushRecent(idx) {
  if (!idx) return;
  try {
    const a = recents().filter((x) => x !== idx);
    a.unshift(idx);
    localStorage.setItem('judo.recent', JSON.stringify(a.slice(0, 8)));
  } catch (e) { /* 저장 실패는 무시 */ }
}

function quickTargets() {
  const feat = DATA.meta && DATA.meta.featured;
  const top = [];
  const featIds = new Set();
  for (const idx in DATA.players) {
    const p = DATA.players[idx];
    if (!p || !p.n) continue;
    if (feat && p.det) top.push(idx);
  }
  top.sort((x, y) => (DATA.players[y].rate || 0) - (DATA.players[x].rate || 0));
  return { recent: recents(), top: top.slice(0, 4), feat };
}

function renderQuickRow() {
  const row = $('#quickRow');
  row.innerHTML = '';
  const { recent, top, feat } = quickTargets();
  const chip = (idx, prefix) => {
    const p = DATA.players[idx];
    const c = el('button', 'chip',
      `${prefix ? `<span style="color:#63748f">${esc(prefix)}</span> ` : ''}${esc(p.n)} ` +
      `<span style="color:#63748f">${esc(p.lv || '')}</span>`);
    c.onclick = () => assignPlayer(!state.A ? 'A' : (!state.B ? 'B' : state.pickSide), idx);
    return c;
  };
  if (recent.length) {
    recent.forEach((idx) => row.appendChild(chip(idx, '최근')));
  } else {
    top.forEach((idx) => row.appendChild(chip(idx, '')));
  }
  // 현재 대회 주요 체급 바로가기 (경기·대진이 많은 체급부터)
  if (feat) {
    const t = DATA.tIndex[feat];
    if (t) {
      const levels = [];
      for (const dv of t.divisions) for (const lv of dv.levels) {
        if (lv.matches > 0 || lv.draw) levels.push({ dv, lv });
      }
      levels.sort((a, b) => (b.lv.matches - a.lv.matches) || (b.lv.players - a.lv.players));
      levels.slice(0, 3).forEach(({ dv, lv }) => {
        const c = el('button', 'chip',
          `<span class="dot"></span>${esc(lv.name)} <span style="color:#63748f">${esc(dv.name)}</span>`);
        c.onclick = async () => {
          await openBracket(feat, lv.code);
          setTab('bracket');
        };
        row.appendChild(c);
      });
    }
  }
}

function pickLabel(idx) {
  const p = pIdx(idx) || {};
  const bits = [p.t || '', p.sdiv || p.div || '', p.slv || p.lv || ''].filter(Boolean);
  return bits.join(' · ');
}

function refreshPickCard(side) {
  const idx = side === 'A' ? state.A : state.B;
  const nameEl = side === 'A' ? $('#pickAName') : $('#pickBName');
  const metaEl = side === 'A' ? $('#pickAMeta') : $('#pickBMeta');
  const btn = side === 'A' ? $('#pickA') : $('#pickB');
  const vid = side === 'A' ? $('#pickAVideo') : $('#pickBVideo');
  if (!idx) {
    nameEl.textContent = '선수를 선택하세요';
    metaEl.textContent = '이름·소속·체급 검색';
    btn.classList.add('empty');
    if (vid) { vid.classList.add('hidden'); vid.removeAttribute('href'); }
    return;
  }
  const p = pIdx(idx) || {};
  // v24 — 이름 옆 ⚡ 다크호스 배지 · v27 — 아래에 최근 실제 시합 영상 바로가기
  nameEl.innerHTML = esc(p.n || idx) + dhBadgeHTML(idx);
  const sG = (p.sw || 0) + (p.sl || 0);
  const seasonTxt = sG ? `${seasonYear()} ${p.sw}승${p.sl}패` : `${seasonYear()} 기록 없음`;
  const careerTxt = p.w == null ? '통산 기록 없음' : `통산 ${p.w}승${p.l}패`;
  metaEl.innerHTML = `<span class="pm-1">${esc([p.t || '', p.lv || ''].filter(Boolean).join(' · '))}</span>` +
    `<span class="pm-2">${esc(seasonTxt)} · ${esc(careerTxt)}</span>` +
    lrBadge(DATA.details[idx]);
  btn.classList.remove('empty');
  if (vid) {
    // v27 — 실제 시합 영상이 확인된 선수만 버튼을 띄운다(없으면 숨김)
    const rv = recentVideos(idx)[0];
    const url = rv ? ytVideoURL(rv.v) : '';
    if (url) {
      vid.href = url;
      vid.innerHTML = `▶ 최근 시합 영상 <s>${esc(videoWhere(rv))}</s>`;
      vid.title = `${p.n || ''} 최근 실제 시합 영상 — ${videoWhere(rv)}`;
      vid.classList.remove('hidden');
    } else {
      vid.classList.add('hidden');
      vid.removeAttribute('href');
      vid.innerHTML = '';
    }
  }
}

function assignPlayer(side, idx, opts = {}) {
  if (!idx) return;
  if (side === 'A') state.A = idx; else state.B = idx;
  if (state.A && state.B && state.A === state.B) {
    toast('같은 선수입니다. 상대를 다시 골라 주세요.');
    if (side === 'A') state.A = null; else state.B = null;
  }
  pushRecent(idx);
  refreshPickCard('A'); refreshPickCard('B');
  runMatchup();
  if (HISTORY.restoring) return;
  if (opts.history === 'replace') history.replaceState(currentSnapshot(), '');
  else if (opts.history !== 'none' && state.tab === 'matchup') pushHistory();
}

/* 1:1 매치업도 계산이 끝난 뒤 늦게 도착한 이전 결과가 화면을 덮어쓰지 않게 요청 토큰을 쓴다 */
let matchupReq = 0;

async function runMatchup() {
  const req = ++matchupReq;
  const aIdx = state.A, bIdx = state.B;
  const body = $('#matchupBody'), empty = $('#matchupEmpty');
  renderAsOfBar();
  if (!aIdx || !bIdx) { body.classList.add('hidden'); empty.classList.remove('hidden'); return; }
  body.classList.remove('hidden'); empty.classList.add('hidden');
  body.style.opacity = '.45';
  const [aD, bD] = await Promise.all([getDetail(aIdx), getDetail(bIdx)]);
  if (req !== matchupReq || aIdx !== state.A || bIdx !== state.B) return;
  body.style.opacity = '';
  const asOf = state.asOf;
  const r = predict(aIdx, bIdx, aD, bD, asOf);
  const A = pIdx(aIdx) || {}, B = pIdx(bIdx) || {};
  refreshPickCard('A'); refreshPickCard('B');   // 상세가 도착했으니 좌/우 성향 배지도 다시 그린다

  $('#gA').textContent = `A · ${A.n || ''}`;
  $('#gB').textContent = `${B.n || ''} · B`;
  $('#pctA').textContent = `${Math.round(r.pA * 100)}%`;
  $('#pctB').textContent = `${Math.round(r.pB * 100)}%`;
  $('#gaugeA').style.width = `${r.pA * 100}%`;
  $('#gaugeB').style.width = `${r.pB * 100}%`;
  const winner = r.pA >= r.pB ? A : B;
  const winP = Math.max(r.pA, r.pB);
  const loser = r.pA >= r.pB ? B : A;
  const gap = Math.abs(r.pA - r.pB);
  const grade = gap > 0.28 ? '우세' : gap > 0.12 ? '근소 우세' : '접전';
  $('#verdictLine').innerHTML = `<span class="w">${esc(winner.n || '')}</span> 승리 예상 <span style="color:#63748f">·</span> ${grade} (${Math.round(winP * 100)}%)`;
  $('#verdictSub').textContent =
    `${A.n} ${recText(asOf ? r.view.a.p : A)} vs ${B.n} ${recText(asOf ? r.view.b.p : B)} · ` +
    (asOf ? `대회 전(${asOf.sdate}) 기준` : '전산망 기록 기준');
  const missTxt = $('#dataMissingNote');
  if (missTxt) {
    const miss = [];
    if (!aD) miss.push(A.n || 'A');
    if (!bD) miss.push(B.n || 'B');
    const lines = [];
    if (miss.length) lines.push(`${miss.join('·')} 선수는 전산망 상세 기록이 없습니다.`);
    if (asOf) {
      const thin = [];
      if (r.view.a.unknown) thin.push(A.n || 'A');
      if (r.view.b.unknown) thin.push(B.n || 'B');
      if (thin.length) lines.push(`${thin.join('·')} 선수는 이 대회 이전 수집 기록이 없어 누적 기록으로 표시했습니다.`);
    }
    missTxt.innerHTML = lines.join(' ');
    missTxt.classList.toggle('hidden', !lines.length);
  }

  // breakdown
  const bd = $('#breakdown');
  bd.innerHTML = '';
  r.comp.forEach((c) => {
    const row = el('div', 'bd-row' + (c.muted ? ' muted' : ''));
    const d = c.contrib * 100;
    const cls = d > 0.4 ? 'pos' : d < -0.4 ? 'neg' : 'zero';
    const wTxt = c.muted ? '가중 제외' : `가중 ${Math.round(c.wEff * 100)}%`;
    row.innerHTML = `
      <div class="bd-top">
        <span class="lbl">${esc(c.label)} <span style="color:#3d4f6b">${wTxt}</span></span>
        <span class="delta ${cls}">${c.muted ? '자료 없음' : (d > 0 ? 'A +' : d < 0 ? 'B +' : '±') + Math.abs(d).toFixed(1) + '점'}</span>
      </div>
      <div class="bd-bars">
        <div class="bd-bar a"><i style="width:${(c.a || 0) * 100}%"></i></div>
        <div class="bd-bar b"><i style="width:${(c.b || 0) * 100}%"></i></div>
      </div>
      <div class="bd-note">${esc(c.note)}</div>`;
    bd.appendChild(row);
  });

  const activeN = r.comp.filter((c) => !c.muted).length;
  const totalD = r.D * 100;
  bd.appendChild(el('div', 'bd-note',
    `비교 항목 ${activeN}/${r.comp.length}개 · 가중 평균 ${totalD >= 0 ? 'A ' : 'B '}${Math.abs(totalD).toFixed(1)} → 승률 ${Math.round(r.pA * 100)}% (로지스틱 변환)` +
    (activeN ? '' : ' · 비교할 자료가 없어 50%로 계산')));

  // skills
  renderTech(aD, bD, A, B, r);
  const th = $('#techHint');
  if (th) th.textContent = asOf ? '전산망 누적 · 시점 분리 불가' : '전산망 기술별 득실점';
  renderTactics(aD, bD, A, B, r, aIdx, bIdx);

  // h2h
  const hb = $('#h2hBody');
  hb.innerHTML = '';
  if (r.h2h.meets) {
    hb.appendChild(el('div', 'h2h-score',
      `<span class="a">${r.h2h.aw}</span><small>승</small><span style="color:#3d4f6b">:</span>` +
      `<small>승</small><span class="b">${r.h2h.bw}</span>`));
    r.h2h.list.forEach((m) => {
      const win = m.w === aIdx ? A.n : B.n;
      hb.appendChild(el('div', 'h2h-line',
        `<span class="d">${esc((m.d || '').slice(2))}</span>` +
        `<span class="who ${m.w === aIdx ? 'win' : ''}">${esc(win)}</span>` +
        `<span style="color:#4b5d7a;font-size:10.5px">${esc(m.r || '')} ${esc(m.m || '')}</span>` +
        `<span class="mth">${esc(shortT(m.t))}</span>`));
    });
  } else {
    hb.appendChild(el('p', 'none-txt', '전산망에 두 선수의 맞대결 기록이 없습니다.'));
  }

  renderRecent('A', aD, A);
  renderRecent('B', bD, B);
  window.__lastPred = r;
}

/** 주특기 카드 위의 좌/우 성향 요약 — 두 선수를 나란히 */
function renderLrSummary(aD, bD, A, B) {
  const box = $('#lrSum');
  if (!box) return;
  const ta = lrTendency(aD), tb = lrTendency(bD);
  box.innerHTML = '';
  if (!ta && !tb) { box.classList.add('hidden'); return; }
  box.classList.remove('hidden');
  [[A, aD, 'a'], [B, bD, 'b']].forEach(([p, d, cls]) => {
    const t = cls === 'a' ? ta : tb;
    if (!t) return;
    const row = el('div', `lr-item ${cls}`);
    const counts = t.useGain
      ? `득점 좌 ${t.gl} · 우 ${t.gr}`
      : `실점 좌 ${t.ll} · 우 ${t.rr}`;
    row.innerHTML = `<div class="lr-top"><span class="who">${esc(p.n || '')}</span>${lrBadge(d)}` +
      `<span class="lr-basis">${t.useGain ? '던지는 기술' : '실점'} ${t.basis}회 기준</span></div>` +
      lrBar(d) +
      `<div class="lr-num">${esc(counts)}` +
      (t.gain && t.loss ? ` · 실점 좌 ${t.ll} · 우 ${t.rr}` : '') + `</div>`;
    box.appendChild(row);
  });
  const tip = el('p', 'lr-tip',
    '누르기·조르기·되치기 등 굳히기 기술은 전산망이 좌/우를 나누지 않아 비율에서 빠집니다.');
  box.appendChild(tip);
}

function renderTech(aD, bD, A, B, r) {
  const cols = $('#techCols');
  cols.innerHTML = '';
  renderLrSummary(aD, bD, A, B);
  const aWin = (aD?.skills?.win || []).slice(0, 5);
  const bLoss = (bD?.skills?.loss || []).slice(0, 5);
  const bWin = (bD?.skills?.win || []).slice(0, 5);
  const aLoss = (aD?.skills?.loss || []).slice(0, 5);

  const maxOf = (arr) => Math.max(1, ...arr.map((x) => x[1]));
  function col(title, who, cls, rows, color, detail, kind) {
    const wrap = el('div', `tech-col ${cls}`);
    wrap.appendChild(el('h4', '', `<span class="who">${esc(who)}</span><span class="ttl">${esc(title)}</span>`));
    if (!rows.length) {
      wrap.appendChild(el('p', 'tech-empty', '전산망 기술 기록 없음'));
      return wrap;
    }
    const mx = maxOf(rows);
    rows.forEach(([t, n]) => {
      const line = el('div', 'tech-line');
      // 좌/우 기술 기록이 있으면 각 기술 아래에 '좌 4 · 우 10'을 작게 붙인다
      const lrc = lrSideText(detail, t, kind);
      line.innerHTML = `<span class="tname">${esc(t)}</span><span class="tn">${n}</span>` +
        `<span class="tbar"><i style="width:${Math.round(n / mx * 100)}%;background:${color}"></i></span>` +
        (lrc ? `<span class="lr-sub">${esc(lrc)}</span>` : '');
      wrap.appendChild(line);
    });
    return wrap;
  }
  cols.appendChild(col('득점 Top5', A.n || '', 'a', aWin, 'linear-gradient(90deg,#0369a1,#38bdf8)', aD, 'win'));
  cols.appendChild(col('실점 취약 Top5', B.n || '', 'b', bLoss, 'linear-gradient(90deg,#9f1239,#fb7185)', bD, 'loss'));

  // 교차 분석: A의 실점 취약 / B의 득점
  const cross = el('div', 'tech-cross');
  cross.appendChild(el('h4', 'cross-h', '교차 분석 — 상대가 노릴 곳'));
  const sub = el('div', 'tech-cols');
  sub.appendChild(col('실점 취약 Top5', A.n || '', 'b', aLoss, 'linear-gradient(90deg,#9f1239,#fb7185)', aD, 'loss'));
  sub.appendChild(col('득점 Top5', B.n || '', 'a', bWin, 'linear-gradient(90deg,#0369a1,#38bdf8)', bD, 'win'));
  cross.appendChild(sub);
  cols.appendChild(cross);

  const tm = $('#techMatch');
  const hits = [...r.ovA.hits.map((h) => ({ ...h, side: 'A' })), ...r.ovB.hits.map((h) => ({ ...h, side: 'B' }))]
    .sort((x, y) => y.s - x.s).slice(0, 3);
  if (!hits.length) {
    tm.innerHTML = '<span class="tech-empty">두 선수의 기술 데이터가 겹치지 않아 상성 점수를 중립으로 계산했습니다.</span>';
    return;
  }
  tm.innerHTML = '기술 상성: ' + hits.map((h) => {
    const atk = h.side === 'A' ? (A.n || 'A') : (B.n || 'B');
    const def = h.side === 'A' ? (B.n || 'B') : (A.n || 'A');
    return `<b>${esc(atk)}의 ${esc(h.t)}</b> → ${esc(def)} 실점 ${h.def}회`;
  }).join(' · ');
}

/* ---------------------------------------------------------------- 대회 전 기준 배지 */
const asOfActive = () => !!state.asOf;
function dateLabel(d) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(d || ''));
  return m ? `${Number(m[2])}월 ${Number(m[3])}일` : String(d || '');
}

/** 1:1 화면 상단의 예측 기준 바 — 대진표에서 들어왔을 때만 보인다 */
function renderAsOfBar() {
  const bar = $('#asofBar');
  if (!bar) return;
  const ctx = state.asOfCtx;
  if (!ctx) { bar.classList.add('hidden'); return; }
  const on = asOfActive();
  bar.classList.remove('hidden');
  $('#asofName').textContent = shortT(ctx.name, 30) || '대회';
  $('#asofDate').textContent = `${dateLabel(ctx.sdate)} 경기 시작 전`;
  $('#asofOn').classList.toggle('on', on);
  $('#asofOff').classList.toggle('on', !on);
  $('#asofBadge').textContent = on ? '대회 전 기준 예측' : '오늘 전체 기준 예측';
  $('#asofHint').textContent = on
    ? '전적·입상·맞대결은 이 대회 시작 전까지 수집된 대회 기록만이라 통산 전적과 다를 수 있습니다 · 기술 통계는 전산망 누적'
    : '오늘까지 누적된 전체 기록으로 계산 · 대회 전 기준으로 바꾸려면 왼쪽 버튼';
}

/* ---------------------------------------------------------------- 상대 공략법
   두 선수의 실제 기술 분포(전산망 iSkillResult)·승리 방식·맞대결·현장 메모를 그대로
   인용해 '이 선수를 어떻게 이길지'를 풀어 준다. 자료가 없는 항목은 지어내지 않고
   있는 자료(전적·체급)만으로 간결히 안내한다. */
let TACTICS = null;
const tacSum = (list) => (list || []).reduce((s, x) => s + (x[1] || 0), 0);
const tacPct = (n, total) => (total ? Math.round((n * 100) / total) : 0);
function tacList(detail, key) {
  const l = ((detail && detail.skills) || {})[key];
  return (Array.isArray(l) ? l : []).filter((x) => x && x[0] && x[1] > 0);
}
/** 한글 조사 — 받침 유무로 '이/가', '을/를', '으로/로' 고르기 */
function josa(word, pair) {
  const c = String(word || '').trim().slice(-1);
  const code = c.charCodeAt(0);
  if (!(code >= 0xac00 && code <= 0xd7a3)) return pair[1];
  const jong = (code - 0xac00) % 28;
  if (jong === 0) return pair[1];
  if (jong === 8 && pair[0] === '으로') return '로';   // ㄹ 받침은 '로'
  return pair[0];
}
/** 받아치기·굳히기 계열 기술 — '먼저 걸기'가 아니라 '받아내기'로 설명해야 자연스럽다 */
const TAC_COUNTER = /되치기|누르기|굳히기|조르기|받아/;

function tacticsBlocks(side, ctx) {
  const { aD, bD, A, B, r, aIdx, bIdx } = ctx;
  const me = side === 'A' ? A : B, you = side === 'A' ? B : A;
  const meD = side === 'A' ? aD : bD, youD = side === 'A' ? bD : aD;
  const meIdx = side === 'A' ? aIdx : bIdx;
  const meWin = tacList(meD, 'win'), meLoss = tacList(meD, 'loss');
  const youWin = tacList(youD, 'win'), youLoss = tacList(youD, 'loss');
  const out = [];

  /* 1) 노릴 공격 루트 — 내 주득점 × 상대 실점 취약 */
  const mine = {};
  meWin.forEach(([t, n]) => { mine[t] = n; });
  const hits = youLoss.filter(([t]) => mine[t])
    .map(([t, n]) => ({ t, my: mine[t], your: n }))
    .sort((x, y) => y.my * y.your - x.my * x.your);
  let atk;
  if (!meWin.length || !youLoss.length) {
    atk = '전산망 기술 기록이 아직 적어 공격 루트를 특정하기 어렵습니다. 잡기 싸움에서 상대 잡기를 먼저 잡고, 첫 기술은 무리하지 말고 탐색전으로 상대 반응을 보세요.';
  } else if (hits.length) {
    const h = hits[0], h2 = hits.find((x) => x !== h);
    const myTop = meWin[0];
    if (TAC_COUNTER.test(h.t)) {
      // 상대 실점 1위가 받아치기·굳히기 — '먼저 걸기'가 아니라 '받아내기'로 설명해야 맞다
      atk = `내 최다 득점은 <b>${esc(myTop[0])}</b> ${myTop[1]}회` +
        (myTop[0] !== h.t ? `, 상대 실점 상위와 겹치지는 않지만 ` : ', ') +
        `상대 실점 1위가 <b>${esc(h.t)}</b> ${h.your}회(상대 실점의 ${tacPct(h.your, tacSum(youLoss))}%)입니다. ` +
        `내 ${esc(h.t)} ${h.my}회를 살려 상대가 먼저 걸어오는 기술을 받아치는 그림이 가장 현실적입니다.`;
      if (h2 && !TAC_COUNTER.test(h2.t)) atk += ` 공격은 <b>${esc(h2.t)}</b>(내 ${h2.my}회 / 상대 실점 ${h2.your}회)로 상대를 먼저 움직이게 만든 뒤 받아치세요.`;
    } else {
      atk = `내 주득점 <b>${esc(h.t)}</b> ${h.my}회(내 득점의 ${tacPct(h.my, tacSum(meWin))}%)는 ` +
        `상대가 가장 많이 실점한 <b>${esc(h.t)}</b> ${h.your}회(상대 실점의 ${tacPct(h.your, tacSum(youLoss))}%)와 그대로 맞물립니다 — 가장 확실한 득점 루트입니다.`;
      if (h2) atk += ` 이어서 <b>${esc(h2.t)}</b>(내 ${h2.my}회 / 상대 실점 ${h2.your}회)도 겹칩니다.`;
      const second = meWin.find(([t]) => !hits.some((x) => x.t === t));
      if (second && !TAC_COUNTER.test(second[0])) atk += ` 다만 내 ${esc(second[0])}(${second[1]}회)는 상대 실점 상위와 겹치지 않으니 첫 기술은 ${esc(h.t)}${josa(h.t, ['으로', '로'])}.`;
    }
  } else {
    const myTop = meWin[0], theirTop = youLoss[0];
    atk = `내 최다 득점 <b>${esc(myTop[0])}</b> ${myTop[1]}회는 상대 실점 상위 기술과 겹치지 않습니다. ` +
      `상대 실점 1위는 <b>${esc(theirTop[0])}</b> ${theirTop[1]}회이니, ${esc(myTop[0])}${josa(myTop[0], ['으로', '로'])} 상대 반응을 끌어낸 뒤 그 빈틈을 노리는 쪽이 현실적입니다.`;
  }
  out.push(['🎯 노릴 공격 루트', atk]);

  /* 2) 조심할 경계 기술 — 상대 주득점 × 내 실점 취약 */
  const myL = {};
  meLoss.forEach(([t, n]) => { myL[t] = n; });
  const danger = youWin.slice(0, 3)
    .map(([t, n]) => ({ t, you: n, my: myL[t] || 0 }))
    .sort((x, y) => (y.my - x.my) || (y.you - x.you));
  let def;
  if (!youWin.length) {
    def = '상대 주득점 기술 기록이 없습니다. 상대가 먼저 잡는 쪽(좌·우)을 확인하고, 첫 기술이 들어오는 방향만 막아도 절반은 먹고 들어갑니다.';
  } else {
    const d0 = danger[0];
    def = `상대 주득점 <b>${esc(d0.t)}</b> ${d0.you}회(상대 득점의 ${tacPct(d0.you, tacSum(youWin))}%)` +
      (d0.my ? ` → 내 실점 <b>${esc(d0.t)}</b> ${d0.my}회, 가장 위험한 지점입니다.` : ' → 내 실점 목록에는 없는 기술입니다.');
    if (!d0.my && meLoss[0]) def += ` 내 실점 1위는 ${esc(meLoss[0][0])}(${meLoss[0][1]}회)이니 그쪽 노출부터 줄이세요.`;
    const d1 = danger.find((x) => x !== d0 && x.my > 0);
    if (d1) def += ` ${esc(d1.t)}(${d1.you}회) → 내 실점 ${d1.my}회도 겹칩니다.`;
  }
  const srMe = Math.round((shidoRate(me) || 0) * 100), srYou = Math.round((shidoRate(you) || 0) * 100);
  if (srYou >= 20) def += ` 상대는 패배 중 지도패 비중 ${srYou}% — 답답하게 잡기만 늘어지지 말고 계속 공격을 걸어 지도를 받아내세요.`;
  if (srMe >= 25) def += ` 반대로 내 패배 중 지도패 비중이 ${srMe}%로 높으니 소극적 운영·잡기 지연은 금물입니다.`;
  out.push(['🛡️ 조심할 경계 기술', def]);

  /* 2-1) 좌/우 기술 전술 — 상대·나의 좌우 성향과 상대 실점 방향 */
  const youT = lrTendency(youD), meT = lrTendency(meD);
  const dir = [];
  if (youT) {
    if (youT.cls === 'both') {
      dir.push(`상대는 <b>양쪽 기술 구사</b>(좌 ${youT.lp}% · 우 ${youT.rp}%, ${youT.basis}회) — 좌우 깃싸움을 모두 경계하고,
        한쪽 깃을 막으면 반대 방향으로 뒤집힙니다.`);
    } else if (youT.cls === 'right' || youT.cls === 'left') {
      const strong = youT.cls === 'right' ? youT.rp : youT.lp;
      const grip = youT.cls === 'right' ? '오른손 깃' : '왼손 깃';
      dir.push(`상대 던지는 기술은 <b>${youT.cls === 'right' ? '우측' : '좌측'} ${strong}%</b> 편중 —
        ${grip}을 먼저 차단하면 주특기 봉쇄가 됩니다.`);
    } else if (!youT.useGain) {
      dir.push(`상대 득점의 좌/우 기록은 없고 <b>실점</b> 기준 좌 ${youT.lp}% · 우 ${youT.rp}%입니다(좌우 판단은 보류).`);
    } else {
      dir.push(`상대 좌우 비율은 좌 ${youT.lp}% · 우 ${youT.rp}%로 한쪽으로 치우치지 않아 방향만으로는 읽기 어렵습니다.`);
    }
    if (youT.ll + youT.rr >= 3) {
      const lpp = Math.round((youT.ll * 100) / (youT.ll + youT.rr));
      const rpp = 100 - lpp;
      if (rpp >= 60) dir.push(`상대 <b>실점</b>은 우측 ${rpp}% — 공격 방향을 오른쪽으로 잡으면 실점이 몰립니다.`);
      else if (lpp >= 60) dir.push(`상대 <b>실점</b>은 좌측 ${lpp}% — 왼쪽 방향 공격이 실점으로 이어집니다.`);
      else dir.push(`상대 실점은 좌 ${lpp}% · 우 ${rpp}%로 좌우 모두 열려 있습니다.`);
    }
  }
  if (meT && meT.cls !== 'mix') {
    dir.push(`내 기술은 ${meT.cls === 'both' ? '양쪽 구사' : meT.cls === 'right' ? `우측 ${meT.rp}%` : `좌측 ${meT.lp}%`}` +
      ` — ${meT.cls === 'both' ? '상대가 한쪽 깃을 막으면 반대 방향으로 바로 전환하세요' : `상대가 그 방향 깃을 차단해 오면 반대 방향 기술을 준비하세요`}.`);
  }
  if (!dir.length) {
    dir.push('전산망에 좌/우 기술 기록이 없어 방향 전술은 생략합니다(누르기·되치기는 좌/우 구분 없음).');
  }
  out.push(['🔄 좌우 기술 전술', dir.join(' ')]);

  /* 3) 경기 운영 · 승부처 — 승리 방식·맞대결·현장 메모 */
  const mp = methodProfile(me), ymp = methodProfile(you);
  const bits = [];
  if (mp.wins) bits.push(`내 승리 ${mp.wins}경기 중 한판 ${Math.round(mp.ippon * 100)}%·절반 ${Math.round(mp.waza * 100)}%·지도승 ${Math.round(mp.shido * 100)}%`);
  if (ymp.wins) bits.push(`상대 승리 ${ymp.wins}경기 중 한판 ${Math.round(ymp.ippon * 100)}%·지도승 ${Math.round(ymp.shido * 100)}%`);
  let op = bits.length ? bits.join(' / ') + '. ' : '';
  if (mp.wins && ymp.wins) {
    if (mp.ippon > ymp.ippon + 0.08) op += '내 쪽 한판 결정력이 높으니 초반부터 기술로 끝내는 승부가 맞습니다.';
    else if (ymp.ippon > mp.ippon + 0.08) op += '상대 한판 결정력이 더 높으니 무리한 맞기술보다 지도·체력전으로 후반을 노리세요.';
    else op += '양쪽 결정력이 비슷해 먼저 지도를 안고 가는 쪽이 불리합니다 — 초반 탐색 뒤 확실한 기술 한 번을 준비하세요.';
  }
  const hh = r.h2h;
  if (hh.meets) {
    const last = hh.list[0];
    op += ` 맞대결은 ${hh.aw}승 ${hh.bw}패(${hh.meets}경기)` +
      (last ? `, 최근 ${esc((last.d || '').slice(2))} ${esc(shortT(last.t, 16))} ${esc(last.r || '')} ${esc(last.m || '')}${String(last.w) === String(meIdx) ? ' 승' : ' 패'}` : '') + '.';
  } else {
    op += asOfActive() ? ' 이 대회 전까지의 맞대결 기록은 없습니다.' : ' 맞대결 기록이 없어 첫 맞대결입니다.';
  }
  const memo = memoOf(meIdx);
  if (memo && (memo.grip || memo.note)) {
    const g = memo.grip === 'right' ? '우잡기' : memo.grip === 'left' ? '좌잡기' : '';
    op += ` 현장 메모${g ? `(${g})` : ''}${memo.note ? `: “${esc(shortT(memo.note, 40))}”` : ''}` +
      (memo.note && youWin.length ? ' — 메모한 약점이 상대 주득점과 겹치는지 위 경계 기술에서 다시 확인하세요.' : '.');
  }
  out.push(['⚡ 경기 운영 · 승부처', op]);
  return out;
}

function renderTactics(aD, bD, A, B, r, aIdx, bIdx) {
  const card = $('#tacticsCard');
  if (!card) return;
  TACTICS = { aD, bD, A, B, r, aIdx, bIdx };
  const tabs = $('#tacTabs');
  tabs.innerHTML = '';
  [['A', A], ['B', B]].forEach(([s, p]) => {
    const b = el('button', 'tac-tab', `${s} 공략법 <s>${esc(shortT(p.n || '', 10))}</s>`);
    b.type = 'button';
    b.dataset.side = s;
    b.onclick = () => { state.tacSide = s; drawTactics(); };
    tabs.appendChild(b);
  });
  drawTactics();
}

function drawTactics() {
  const box = $('#tacBody');
  if (!box || !TACTICS) return;
  $$('#tacTabs .tac-tab').forEach((b) => b.classList.toggle('on', b.dataset.side === state.tacSide));
  const side = state.tacSide;
  const who = side === 'A' ? TACTICS.A : TACTICS.B;
  const vs = side === 'A' ? TACTICS.B : TACTICS.A;
  box.innerHTML = '';
  const head = el('p', 'tac-head',
    `<span class="who ${side === 'A' ? 'a' : 'b'}">${esc(who.n || '')}</span>${josa(who.n, ['이', '가'])} ` +
    `<b>${esc(vs.n || '')}</b>${josa(vs.n, ['을', '를'])} 이기기 위한 실제 데이터 공략법`);
  box.appendChild(head);
  tacticsBlocks(side, TACTICS).forEach(([title, html]) => {
    const sec = el('div', 'tac-sec');
    sec.innerHTML = `<h4>${title}</h4><p>${html}</p>`;
    box.appendChild(sec);
  });
  box.appendChild(el('p', 'tac-foot',
    '기술별 득실점은 전산망 iSkillResult 누적' +
    (asOfActive() ? ' · 전적·입상·맞대결은 이 대회 시작 전 기준' : '') +
    ' · 숫자는 수집된 경기 기록 기준입니다'));
}

function renderRecent(side, detail, p) {  const box = side === 'A' ? $('#recentA') : $('#recentB');
  const nm = side === 'A' ? $('#recentAName') : $('#recentBName');
  nm.textContent = p.n || '';
  box.innerHTML = '';
  const rows = ((detail && detail.ach) || []).slice(0, 6);
  if (!rows.length) {
    box.appendChild(el('p', 'none-txt', '전산망 대회 성적 기록이 없습니다.'));
    return;
  }
  rows.forEach((a) => {
    const cls = a.r === '금메달' ? 'r-gold' : a.r === '은메달' ? 'r-silver' : a.r === '동메달' ? 'r-bronze' : '';
    // 전국 엘리트 대회가 아닌 기록(생활체육·시도·미수집)은 점수에 안 들어간다는 것을 흐림+배지로 표시
    const counted = !!eliteTournamentOf(a);
    box.appendChild(el('div', 'rec-item' + (counted ? '' : ' off'),
      `<span class="y">${esc(a.y || '')}</span> <span class="r ${cls}">${esc(a.r || '')}</span> ` +
      `${esc(a.l || '')}${counted ? '' : '<span class="tag-off">점수 미반영</span>'}` +
      `<br><span style="color:#7d8fa9">${esc(shortT(a.n, 26))}</span>`));
  });
}

/* picker sheet */
function showPickerUI(side) {
  state.pickSide = side;
  $('#pickerTitle').textContent = side === 'A' ? '선수 A 선택' : '선수 B 선택';
  $('#pickerInput').value = '';
  state.pickerQuery = '';
  renderPickerResults('');
  $('#pickerOverlay').classList.remove('hidden');
  setTimeout(() => $('#pickerInput').focus(), 60);
}

function openPicker(side) {
  if (state.modal && state.modal.type === 'picker') return;
  showPickerUI(side);
  state.modal = { type: 'picker', side };
  pushHistory();
}

/** 시트 닫기 — 열린 항목이 히스토리에 있으면 back으로 닫아 항목이 남지 않게 한다 */
function closePicker(opts = {}) {
  if (state.modal && state.modal.type !== 'picker') return;
  const onModalEntry = !!(history.state && history.state.modal && history.state.modal.type === 'picker');
  if (!opts.fromPop && onModalEntry) { history.back(); return; }
  $('#pickerOverlay').classList.add('hidden');
  state.modal = null;
}

function renderPickerResults(q) {
  const box = $('#pickerResults');
  box.innerHTML = '';
  let list = searchPlayers(q, 40);
  if (!q.trim()) {
    // 기본: 최근 검색한 선수 → 상세 기록 보유 선수 순
    const seen = recents().filter((i) => list.includes(i));
    const rest = list.filter((i) => !seen.includes(i)).slice(0, 18);
    list = [...seen, ...rest];
  }
  if (!list.length) {
    box.appendChild(el('p', 'none-txt', '검색 결과가 없습니다. 수집된 대회 출전 선수만 조회됩니다.'));
    return;
  }
  list.forEach((idx) => {
    const p = DATA.players[idx];
    const b = el('button', 'pk',
      `<span class="nm">${esc(p.n)}</span>` +
      `<span class="mt">${esc([p.t, p.sdiv || p.div, p.slv || p.lv].filter(Boolean).join(' · '))}${esc(nameHint(p))}</span>` +
      `<span class="rr">${p.w == null ? '기록없음' : `${p.w}승${p.l}`}</span>`);
    b.onclick = () => {
      const side = state.pickSide;
      const onModalEntry = !!(history.state && history.state.modal && history.state.modal.type === 'picker');
      $('#pickerOverlay').classList.add('hidden');
      state.modal = null;
      // 시트를 연 히스토리 항목을 결과 화면으로 바꿔치기한다(뒤로가기 = 시트 열기 전 상태)
      assignPlayer(side, idx, { history: onModalEntry ? 'replace' : 'push' });
    };
    box.appendChild(b);
  });
}

/* ---------------------------------------------------------------- bracket */
function renderBracketTab() {
  const tsel = $('#selTournament');
  if (!tsel.options.length) {
    const withGames = DATA.tournaments.filter((t) => t.divisions && t.divisions.length);
    withGames.forEach((t) => {
      const o = document.createElement('option');
      o.value = t.id;
      o.textContent = `${t.name.slice(0, 34)} (${t.year})`;
      tsel.appendChild(o);
    });
    tsel.value = DATA.meta.featured || (withGames[0] && withGames[0].id);
    tsel.onchange = () => {
      saveCurrentEntry();
      state.gid = tsel.value; state.divisionIdx = 0;
      state.asOfCtx = null; state.asOf = null;      // 다른 대회 → 기준 컨텍스트 해제
      clearSchool();                                // 다른 대회 → 팀 검색·결과 초기화(v24·v26)
      comboCloseAll();                              // v25 — 열린 후보 목록도 함께 닫는다
      fillDivisions();
      pushHistory({ bx: 0, by: Math.round(window.scrollY) });
      scheduleLiveSync('tournament');               // 대회를 바꾸면 그 대회 최신 전산망을 바로 받아온다
    };
  }
  if (!state.gid) {
    state.gid = DATA.meta.featured || (DATA.tournaments.find((t) => t.gameCount) || {}).id;
    tsel.value = state.gid;
  }
  fillDivisions();
}

function fillDivisions() {
  const t = DATA.tIndex[state.gid];
  const dsel = $('#selDivision');
  dsel.innerHTML = '';
  if (!t) return;
  t.divisions.forEach((dv, i) => {
    const o = document.createElement('option');
    o.value = String(i);
    o.textContent = dv.name;
    dsel.appendChild(o);
  });
  state.divisionIdx = Math.min(state.divisionIdx, t.divisions.length - 1);
  dsel.value = String(state.divisionIdx);
  dsel.onchange = () => {
    saveCurrentEntry();
    state.divisionIdx = Number(dsel.value);
    clearSchool();                                  // v26 — 종별을 바꾸면 팀 검색·결과를 비운다
    fillLevels();
    pushHistory({ bx: 0, by: Math.round(window.scrollY) });
    scheduleLiveSync('division');                   // 종별을 바꾸면 그 종별 최신 전산망을 받아온다
  };
  fillLevels();
}

function fillLevels() {
  const t = DATA.tIndex[state.gid];
  const lsel = $('#selLevel');
  lsel.innerHTML = '';
  if (!t) return;
  const dv = t.divisions[state.divisionIdx];
  if (!dv) return;
  dv.levels.forEach((lv) => {
    const o = document.createElement('option');
    o.value = lv.code;
    const tail = lv.matches ? `·${lv.matches}경기` : (lv.draw ? '·대진 편성' : '');
    o.textContent = `${lv.name} (${lv.players}명${tail})`;
    lsel.appendChild(o);
  });
  if (state.levelCode && dv.levels.some((l) => l.code === state.levelCode)) {
    lsel.value = state.levelCode;
  } else {
    // 기본 체급: -55kg(경기 있음) → 없으면 경기·대진이 많은 체급
    const pref = dv.levels.find((l) => l.name === '-55kg' && l.matches > 0)
      || dv.levels.slice().sort((a, b) => (b.matches - a.matches) || (b.draw ? 1 : 0) - (a.draw ? 1 : 0))[0];
    state.levelCode = pref && pref.code;
    if (state.levelCode) lsel.value = state.levelCode;
  }
  lsel.onchange = () => {
    saveCurrentEntry();
    state.levelCode = lsel.value;
    clearSchool();                                  // v26 — 체급을 바꾸면 팀 검색·결과를 비운다
    drawBracket();
    pushHistory({ bx: 0, by: Math.round(window.scrollY) });
    scheduleLiveSync('level');                      // 체급을 바꿀 때마다 그 체급 최신 전산망을 받아온다
  };
  drawBracket();
}

async function openBracket(gid, levelCode) {
  state.gid = gid;
  state.levelCode = levelCode;
  const t = DATA.tIndex[gid];
  if (t) {
    const di = t.divisions.findIndex((d) => d.levels.some((l) => l.code === levelCode));
    if (di >= 0) state.divisionIdx = di;
  }
  $('#selTournament').value = gid;
  renderBracketTab();
}

/** 대진표 전환 시 비동기 로딩이 겹쳐 이전 요청이 뒤늦게 덮어쓰는 것을 막는 요청 토큰 */
let bracketReq = 0;
/* 히스토리 복원(뒤로가기)이 대진표 렌더링이 끝난 뒤 스크롤을 맞출 수 있게 현재 그리기 작업을 노출한다 */
let bracketDrawPromise = Promise.resolve();

function levelPlayerIdxs(level) {
  const set = new Set();
  for (const m of (level.matches || [])) {
    if (m.left && m.left.idx) set.add(String(m.left.idx));
    if (m.right && m.right.idx) set.add(String(m.right.idx));
  }
  for (const p of (level.players || [])) {
    if (p && p.idx) set.add(String(p.idx));
  }
  return [...set];
}

/** 대진표에 등장하는 모든 선수의 상세 JSON을 1:1 매치업과 같은 로더(getDetail)로 병렬 선로딩 */
async function preloadLevelDetails(level) {
  const idxs = levelPlayerIdxs(level);
  await Promise.all(idxs.map((idx) => getDetail(idx)));
  return idxs.length;
}

function drawBracket() {
  bracketDrawPromise = drawBracketNow().catch(() => {});
  return bracketDrawPromise;
}

/** 체급 상태 표시 — 경기일이 아직 오지 않았거나 미진행 경기가 남았으면 '대회 종료'가 아니다 */
function levelStatusHTML(lvMeta, level) {
  const meta = lvMeta || level;
  if (!meta) return '';
  if (levelUpcoming(level || meta)) return '<b style="color:#38bdf8">경기 전</b>';
  if ((level && levelUnfinished(level)) || (!meta.completed && meta.matches)) return '진행 중';
  if (meta.completed) return '<b style="color:#34d399">대회 종료</b>';
  return meta.draw
    ? (meta.matches ? '진행 중' : '<b style="color:#38bdf8">대진 편성</b>')
    : '진행/대기';
}

/** 로딩이 끝난 체급 데이터로 상태 줄을 다시 맞춘다(미진행 경기가 남아 있으면 '진행 중') */
function updateLevelStatus(lvMeta, level) {
  const box = $('#levelStatus');
  if (box) box.innerHTML = levelStatusHTML(lvMeta, level);
}

async function drawBracketNow() {
  const req = ++bracketReq;
  const t = DATA.tIndex[state.gid];
  const body = $('#bracketBody'), empty = $('#bracketEmpty');
  if (!t || !state.levelCode) return;
  const dv = t.divisions[state.divisionIdx];
  const lvMeta = dv && dv.levels.find((l) => l.code === state.levelCode);
  const liveKey = dv ? `${state.gid}/${dv.code}/${state.levelCode}` : '';
  const liveLevel = liveKey ? DATA.liveLevels[liveKey] : null;
  const dayTxt = lvMeta && lvMeta.day ? lvMeta.day.slice(5).replace('-', '.') : '';
  $('#levelInfo').innerHTML = (lvMeta
    ? `<span>참가 <b>${lvMeta.players}</b>명</span>` +
      `<span>경기 <b>${lvMeta.matches}</b>건</span>` +
      (dayTxt ? `<span>경기일 <b>${dayTxt}</b></span>` : '') +
      `<span id="levelStatus">${levelStatusHTML(lvMeta, liveLevel)}</span>`
    : '') +
    liveBadgeHTML();

  if ((!lvMeta || (lvMeta.matches === 0 && !lvMeta.draw)) && !liveLevel) {
    body.classList.add('hidden'); empty.classList.remove('hidden');
    $('#bracketEmptyDesc').textContent =
      `전산망에 이 체급 참가 ${lvMeta ? lvMeta.players : '?'}명이 등록되어 있지만 아직 대진표가 올라오지 않았습니다. 편성이 올라오면 자동으로 표시됩니다.`;
    return;
  }
  let level = liveLevel;
  if (!level) {
    const data = await getBracket(state.gid, dv.code);
    if (req !== bracketReq) return;
    if (!data) { body.classList.add('hidden'); empty.classList.remove('hidden'); return; }
    const div = data.divisions ? data.divisions.find((d) => d.code === dv.code)
      : (data.division && data.division.code === dv.code ? data.division : null);
    level = div && div.levels.find((l) => l.levelCode === state.levelCode);
  }
  if (req !== bracketReq) return;
  if (!level) { body.classList.add('hidden'); empty.classList.remove('hidden'); return; }
  updateLevelStatus(lvMeta, level);
  body.classList.remove('hidden'); empty.classList.add('hidden');
  // 1:1 매치업과 같은 계산식을 쓰려면 상세 기록(전적·맞대결·기술)이 먼저 있어야 한다
  body.classList.add('loading');
  try { await preloadLevelDetails(level); } finally { body.classList.remove('loading'); }
  if (req !== bracketReq) return;
  renderBracket(level);
}

function buildTree(level, opts) {
  const ignoreActual = !!(opts && opts.ignoreActual);
  const asOf = (opts && opts.asOf) || null;
  // 같은 라운드·슬롯에 기록이 여러 건이면(결승 + 3·4위전, 결승 + 자리표시자 부전행 등)
  // 실제로 치른 경기를 고른다 — 마지막에 온 행이 결승을 덮어쓰던 문제(v24).
  const actualScore = (m) => {
    if (!m) return -1;
    let sc = 0;
    if (m.winner) sc += 4;
    if (!matchHasPlaceholder(m)) sc += 2;
    if (!/불참/.test(String(m.left.result || '') + String(m.right.result || ''))) sc += 2;
    if (m.bye) sc -= 3;
    return sc;
  };
  // v21 — 같은 체급·같은 기준(결과 무시/대회 전 as-of)의 트리는 한 번만 만든다.
  //   대진표(renderBracket)·① 시합 전 예상·② 진행 중 예상이 같은 트리를 함께 쓴다.
  const treeMemo = memoMap(MEMO.tree, level);
  // v24 — 상세(전적·기술)가 늦게 도착하면 예측이 달라진다. 상세가 늘어날 때마다 열쇠를 바꿔
  //   '상세 없이 만든 트리'가 캐시에 굳어 대진표·서포트 승률이 낮게 남는 일을 막는다.
  const treeKey = (ignoreActual ? 'pre' : 'live') + '|' + asOfKeyOf(asOf) + '|v' + (DATA.detailVer || 0);
  const cached = treeMemo.get(treeKey);
  if (cached) return cached;
  const R = level.rounds;
  const slots = [];
  for (let r = 1; r <= R; r++) slots.push(new Array(level.bracketSize >> r).fill(null));
  const put = (r, i, side, val) => {
    const arr = slots[r - 1];
    if (!arr || i < 0 || i >= arr.length) return;
    if (!arr[i]) arr[i] = { left: null, right: null, actual: null };
    arr[i][side] = val;
  };
  for (const m of level.matches) {
    const r = clamp(m.round, 1, R);
    const i = clamp(m.matchIndex, 0, slots[r - 1].length - 1);
    if (!slots[r - 1][i]) slots[r - 1][i] = { left: null, right: null, actual: null };
    const slot = slots[r - 1][i];
    // ignoreActual: 결과를 무시하고 '대회 전 모델 예측'을 다시 돌리기 위한 모드.
    // 이때는 1회전 참가자만 배치하고, 이후 라운드는 예측 승자가 올라가게 둔다.
    // (실제 결승 대진을 그대로 쓰면 '예상 은메달'과 '예상 동메달'이 같은 선수가 되는 모순이 생긴다)
    let take = true;
    if (!ignoreActual) {
      if (slot.actual && actualScore(m) <= actualScore(slot.actual)) take = false;
      else slot.actual = m;
    }
    if (take && (!ignoreActual || r === 1)) {
      // 예측 트리에서는 '불참자/미정' 자리표시자를 빈 자리로 본다(예상 메달에 섞이지 않게).
      // v18 — 자리표시자는 idx가 '0'으로 오기도 한다(#0 불참자). 숫자 0·101 미만 idx도 빈 자리.
      const slotIdx = (side) => {
        const sd = m[side] || {};
        const badIdx = !sd.idx || String(sd.idx) === '0';
        const badNum = sd.num != null && Number(sd.num) < 101;
        if (badIdx || badNum || isNoShow(sd.name)) return null;
        return sd.idx;
      };
      slot.left = slotIdx('left');
      slot.right = slotIdx('right');
      slot.leftName = m.left.name;
      slot.rightName = m.right.name;
    }
  }
  // 결과 전파 + 예측
  for (let r = 1; r <= R; r++) {
    for (let i = 0; i < slots[r - 1].length; i++) {
      const s = slots[r - 1][i] || { left: null, right: null, actual: null };
      slots[r - 1][i] = s;
      let winnerIdx = null;
      if (s.actual && s.actual.bye) {
        // 대진표상 부전(한 명만 배치) — 그 선수가 다음 라운드로 올라간다
        // 양쪽 다 불참(수신 무효)이면 올라갈 사람이 없다
        winnerIdx = s.actual.winner
          ? (s.actual.winner === 'L' ? s.left : s.right) : null;
        s.pred = { decided: true, bye: true, none: !winnerIdx, p: null };
      } else if (s.actual && s.actual.winner) {
        winnerIdx = s.actual.winner === 'L' ? s.left : s.right;
        s.pred = { decided: true, actual: true, p: null };
      } else if (s.left && s.right) {
        // 1:1 매치업 예측 엔진과 동일한 함수 — 예측 승자·승률이 소수점 반올림까지 일치한다
        const p = predictPA(s.left, s.right, asOf);
        winnerIdx = p >= 0.5 ? s.left : s.right;
        s.pred = { decided: false, actual: false, p, pA: p };
      } else if (s.left || s.right) {
        winnerIdx = s.left || s.right;
        s.pred = { decided: true, actual: false, bye: true };
      } else {
        s.pred = { decided: false, empty: true };
      }
      s.winner = winnerIdx;
      if (r < R && winnerIdx) {
        const nr = r + 1, ni = i >> 1, side = i % 2 === 0 ? 'left' : 'right';
        if (!slots[nr - 1][ni]) slots[nr - 1][ni] = { left: null, right: null, actual: null };
        const target = slots[nr - 1][ni];
        const already = target.actual && target[side];
        if (!already && !target[side]) target[side] = winnerIdx;
      }
    }
  }
  treeMemo.set(treeKey, slots);
  return slots;
}

/** 저장된 대진 JSON의 경기 영상 맵 — 실시간 동기화로 다시 만든 level을 그릴 때 쓴다 */
function savedVidMap(level) {
  const gid = state.gid; const t = DATA.tIndex[gid];
  const dv = t && t.divisions ? t.divisions[state.divisionIdx] : null;
  const br = DATA.brackets[`${gid}/${dv ? dv.code : ''}`] || DATA.brackets[String(gid)];
  const div = br ? (br.divisions ? br.divisions.find((d) => d.code === (dv && dv.code))
    : (br.division && br.division.code === (dv && dv.code) ? br.division : null)) : null;
  const lv = div && div.levels && level
    ? div.levels.find((l) => l.levelCode === level.levelCode) : null;
  const map = {};
  ((lv && lv.matches) || []).forEach((m) => { if (m && m.vid && m.gameNum) map[m.gameNum] = m.vid; });
  ((level && level.matches) || []).forEach((m) => { if (m && m.vid && m.gameNum) map[m.gameNum] = m.vid; });
  return map;
}

function renderBracket(level) {
  const asOf = asOfFor(state.gid);
  const slots = buildTree(level, { asOf: asOf });
  const wrap = $('#bracket');
  wrap.innerHTML = '';
  // v27 — 실시간 동기화로 다시 만든 level에는 vid가 없을 수 있다. 저장 JSON의 경기 영상을 gameNum으로 합쳐 둔다
  const savedVids = savedVidMap(level);
  const R = level.rounds;
  BRACKET_COLS = [];
  for (let r = 1; r <= R; r++) {
    const arr = slots[r - 1];
    const shown = arr.map((s, i) => ({ s, i })).filter(({ s }) => s.actual || s.left || s.right);
    if (!shown.length) continue;
    const col = el('div', 'round-col');
    // 같은 슬롯에 기록이 여러 건이어도 한 경기이므로 슬롯(matchIndex) 기준으로 센다('2/1' 방지)
    const done = new Set(level.matches.filter((m) => m.round === r && m.winner && !m.bye
      && !matchHasPlaceholder(m))
      .map((m) => String(m.matchIndex))).size;
    const byeN = arr.filter((x) => x && (x.actual && x.actual.bye || (x.pred && x.pred.bye))).length;
    const byes = byeN || (arr.length - shown.length);
    col.appendChild(el('div', 'round-head',
      `<span>${esc(level.roundNames[r - 1] || (r + '회전'))}</span>` +
      `<small>${done}/${arr.length}${byes ? ` · 부전 ${byes}` : ''}</small>`));
    shown.forEach(({ s, i }) => {
      const m = s.actual;
      const isActual = !!m && !m.bye && !!(s.left && s.right);
      const card = el('div', `match ${isActual ? 'done' : ''}`);
      const nameOf = (idx, fallback) => idx ? (pName(idx) || fallback || idx) : null;
      const teamOf = (idx, side) => idx ? (pTeam(idx) || (m && m[side] && m[side].team) || '') : '';
      const wonL = !!(s.winner && s.left && s.winner === s.left);
      const wonR = !!(s.winner && s.right && s.winner === s.right);

      const rowHTML = (idx, fallback, side) => {
        const nm = nameOf(idx, fallback);
        const won = side === 'L' ? wonL : wonR;
        if (!nm) return `<div class="mrow"><span class="seed">–</span><span class="empty-side">${isActual ? '부전/미정' : (m && m.bye ? '부전' : '미정')}</span></div>`;
        const sc = m ? (side === 'L' ? m.left.jumsu : m.right.jumsu) : '';
        const res = m ? (side === 'L' ? m.left.result : m.right.result) : '';
        return `<div class="mrow ${won ? 'win' : (isActual && m.winner ? 'lose' : '')}" data-idx="${idx || ''}">` +
          `<span class="seed">${m ? (side === 'L' ? m.left.num || '' : m.right.num || '') : ''}</span>` +
          `<span class="nm">${esc(nm)}${dhBadgeHTML(idx)}</span>` +
          `${res ? `<span class="sc">${esc(String(res).replace('승', ''))}</span>` : (sc ? `<span class="sc">${esc(sc)}</span>` : '')}` +
          `<span class="tm">${esc(teamOf(idx, side === 'L' ? 'left' : 'right'))}</span></div>`;
      };

      let predBadge = '';
      if (s.pred && s.pred.bye && s.pred.none) predBadge = '<span class="pred">부전·불참</span>';
      else if (s.pred && s.pred.bye) predBadge = '<span class="pred">부전 진출</span>';
      else if (isActual && m.winner) predBadge = '<span class="pred act">전산망 확정</span>';
      else if (s.pred && s.pred.p != null) {
        const pw = Math.round(Math.max(s.pred.p, 1 - s.pred.p) * 100);
        const who = s.pred.p >= 0.5 ? s.left : s.right;
        predBadge = `<span class="pred live">예측 ${esc(pName(who) || '')} ${pw}%</span>`;
      }
      // 양쪽 선수가 다 있는 경기만 1:1 분석으로 열린다 — 그 카드에만 유도 표시를 붙인다
      const canOpen = !!(s.left && s.right);
      // v27 — 실제 시합 영상이 확인된 경기만 '▶ 시합 영상'(정확한 시작 시점) 배지
      const vidStr = (m && m.vid) || (m && savedVids[m.gameNum]) || '';
      const mvid = vidStr ? ytVideoURL(vidStr) : '';
      const vidHTML = mvid
        ? `<a class="mvid" href="${mvid}" target="_blank" rel="noopener noreferrer"` +
          ` title="${esc(`${level.levelName || ''} ${m.roundName || ''} 실제 시합 영상 — 유튜브에서 이 경기부터 재생`)}">▶ 시합 영상</a>`
        : '';
      const tapHint = canOpen ? '<span class="tap-hint">1:1 분석 ›</span>' : '';
      const footHTML = (predBadge || vidHTML || tapHint)
        ? `<div class="mfoot">${predBadge}${vidHTML}${tapHint}</div>` : '';

      card.innerHTML = rowHTML(s.left, m ? m.left.name : '', 'L') + rowHTML(s.right, m ? m.right.name : '', 'R') +
        footHTML;
      // 영상 배지는 카드(1:1 이동) 클릭과 겹치지 않게 따로 처리
      const vidA = card.querySelector('.mvid');
      if (vidA) vidA.addEventListener('click', (e) => e.stopPropagation());
      if (s.left && s.right) {
        card.title = '누르면 1:1 상세 분석';
        card.onclick = () => {
          // 보던 대진표(대회·종별·체급·가로/세로 스크롤)를 이전 항목에 저장해 두고 1:1로 이동
          saveCurrentEntry();
          state.A = s.left; state.B = s.right;
          // 이 대회 직전까지의 기록으로 보는 '대회 전 기준' 컨텍스트를 함께 넘긴다
          state.asOfCtx = asOfFor(state.gid);
          state.asOf = state.asOfCtx;
          state.tacSide = 'A';
          refreshPickCard('A'); refreshPickCard('B');
          showTab('matchup');          // showTab이 runMatchup까지 호출한다
          pushHistory({ by: 0 });
        };
      }
      col.appendChild(card);
    });
    wrap.appendChild(col);
    BRACKET_COLS.push({ el: col, r });
  }
  renderMedals(level);
  renderRoundNav(level);
  renderSupport(level);        // v23 — 내 선수 맞춤 필승 서포트(입력창·경로 카드)
  highlightSupportInBracket(); // 내 선수가 속한 경기 카드·이름 하이라이트
  renderSchool();              // v24 — 우리 학교 모아보기(같은 대회 전 종별·전 체급)
}

/* ---------- 라운드 빠른 이동 바 · 좌우 가장자리 페이드 ---------- */
let BRACKET_COLS = [];
let bracketEdgeBound = false;

function renderRoundNav(level) {
  const nav = $('#roundNav');
  if (!nav) return;
  nav.innerHTML = '';
  BRACKET_COLS.forEach(({ el: col, r }, i) => {
    const b = el('button', 'round-pill', esc(level.roundNames[r - 1] || `${r}회전`));
    b.type = 'button';
    b.dataset.r = String(r);
    b.onclick = () => {
      col.scrollIntoView({ behavior: 'smooth', inline: 'start', block: 'nearest' });
      BRACKET_COLS.forEach((c, j) => {
        nav.children[j] && nav.children[j].classList.toggle('on', j === i);
      });
    };
    nav.appendChild(b);
  });
  const scroller = $('#bracketScroll');
  if (scroller) {
    scroller.onscroll = updateBracketEdges;
    scroller.scrollLeft = 0;
  }
  if (!bracketEdgeBound) {
    window.addEventListener('resize', updateBracketEdges);
    bracketEdgeBound = true;
  }
  updateBracketEdges();
}

/** 스크롤 위치로 현재 라운드 하이라이트 + 다음 라운드가 남았는지 페이드·화살표 표시 */
function updateBracketEdges() {
  const scroller = $('#bracketScroll');
  if (!scroller || !BRACKET_COLS.length) return;
  const left = $('#edgeLeft'), right = $('#edgeRight');
  const sl = scroller.scrollLeft;
  const maxScroll = scroller.scrollWidth - scroller.clientWidth;
  if (left) left.classList.toggle('hidden', sl <= 6);
  if (right) right.classList.toggle('hidden', maxScroll - sl <= 6);

  const sRect = scroller.getBoundingClientRect();
  let active = 0;
  if (maxScroll - sl <= 6) {
    active = BRACKET_COLS.length - 1;        // 오른쪽 끝: 결승(마지막 라운드)을 가리킨다
  } else if (sl <= 6) {
    active = 0;
  } else {
    BRACKET_COLS.forEach(({ el: col }, i) => {
      if (col.getBoundingClientRect().left - sRect.left <= 24) active = i;
    });
  }
  const nav = $('#roundNav');
  if (!nav) return;
  Array.from(nav.children).forEach((p, i) => {
    p.classList.toggle('on', i === active);
    if (i === active) {
      const pl = p.offsetLeft, pr = pl + p.offsetWidth;
      if (pl - 8 < nav.scrollLeft) nav.scrollLeft = Math.max(0, pl - 8);
      else if (pr + 8 > nav.scrollLeft + nav.clientWidth) nav.scrollLeft = pr + 8 - nav.clientWidth;
    }
  });
}

/* ---------------------------------------------------------------- 내 선수 필승 서포트 (v23)
   대진표에서 내 이름을 고르면 내가 처음 나서는 라운드(128강 대회면 128강)부터 결승까지
   올라갈 경로를 따라가며 라운드별 예상(또는 확정) 상대·소속·모델 승률과 그 상대의
   좌우 성향·조심할 주특기·내가 노릴 실점 취약을 한 줄로 정리한다. 줄을 누르면 그 상대와의
   1:1 상세 분석으로 넘어간다.
   · 라운드 수는 level.rounds·level.roundNames를 그대로 쓴다 — 64강 고정이 아니므로
     80명대 체급(128강, 7라운드)도 128강→64강→…→결승이 빠짐없이 나온다.
   · 상대는 같은 트리(buildTree)에서 계산하므로 이미 치른 경기는 실제 확정 상대,
     남은 경기는 예측 상대이며, 내가 예측에서 지는 쪽이어도 '결승까지 올라간다면'의 상대를 계속 그린다. */
const SUPPORT = { level: null };

/** 이 체급 대진표의 참가 선수 목록 — 번호(시드) 순 */
function supportCandidates(level) {
  if (!level) return [];
  const seen = new Set();
  const out = [];
  const add = (p) => {
    if (!p) return;
    const idx = p.idx != null ? String(p.idx) : '';
    if (!idx || idx === '0' || isNoShow(p.name)) return;
    if (seen.has(idx)) return;
    seen.add(idx);
    out.push({
      idx,
      num: p.num != null && Number(p.num) >= 101 ? Number(p.num) : null,
      name: p.name || pName(idx),
      team: p.team || pTeam(idx),
    });
  };
  (level.players || []).forEach(add);
  (level.matches || []).forEach((m) => { add(m.left); add(m.right); });
  out.sort((a, b) => ((a.num || 9999) - (b.num || 9999)) || String(a.name).localeCompare(String(b.name)));
  return out;
}

function supportEntry(level, idx) {
  const key = String(idx);
  return supportCandidates(level).find((c) => c.idx === key) || null;
}

/** 이 체급 기록에서 그 선수가 '불참'으로만 적혀 있는가 — 출전 명단에만 있고 실제로 나오지 않은 선수 */
function playerNoShowInLevel(level, idx) {
  const key = String(idx);
  let seen = false, noShow = false;
  const ms = (level.matches || []).slice().sort((a, b) => (a.round - b.round) || (a.matchIndex - b.matchIndex));
  for (const m of ms) {
    for (const sd of ['left', 'right']) {
      const p = m[sd] || {};
      if (String(p.idx) !== key) continue;
      seen = true;
      const res = String(p.result || '');
      if (/불참/.test(res)) noShow = true;
      else if (/승|패/.test(res)) return false;      // 실제 경기(부전승 포함)를 한 기록이 있다
    }
  }
  return seen && noShow;
}

/** 이 체급의 실제 메달(대진 결과 기준) — 금·은은 결승, 동은 준결승 패자(3·4위전 참가자 포함) */
const MEDAL_SETS = new WeakMap();
function levelMedalSets(level, gid) {
  const asOf = asOfFor(gid || state.gid);
  const key = asOfKeyOf(asOf);
  let m = MEDAL_SETS.get(level);
  if (!m) { m = new Map(); MEDAL_SETS.set(level, m); }
  if (m.has(key)) return m.get(key);
  const R = level.rounds || 1;
  const slots = buildTree(level, { asOf });
  const out = { gold: null, silver: null, bronze: new Set() };
  const fin = slots[R - 1] && slots[R - 1][0];
  const finM = fin && fin.actual;
  if (finM && finM.winner && !finM.bye && !matchHasPlaceholder(finM)) {
    out.gold = String(fin.winner);
    const lose = fin.winner === fin.left ? fin.right : fin.left;
    if (lose) out.silver = String(lose);
  }
  (slots[R - 2] || []).forEach((s) => {
    if (!s || !s.actual || s.actual.bye || !s.actual.winner) return;
    if (matchHasPlaceholder(s.actual)) return;
    const lose = s.winner === s.left ? s.right : s.left;
    if (lose) out.bronze.add(String(lose));
  });
  // 결승 라운드에 3·4위전이 따로 적힌 대회 — 참가자 모두 동메달
  (level.matches || []).forEach((mm) => {
    if (mm.round !== R || mm.matchIndex === 0) return;
    ['left', 'right'].forEach((sd) => {
      const p = mm[sd];
      if (p && p.idx && p.name && !isNoShow(p.name)) out.bronze.add(String(p.idx));
    });
  });
  m.set(key, out);
  return out;
}

/** 4강(메달권) 진출 확률 — 대진 트리를 '라운드별로 누가 올라올지' 확률 분포로 연쇄 계산.
    · pre=true  → 실제 결과를 무시한 시합 전 순수 예측(1회전 배치만 실제, 이후는 모델)
    · pre=false → 이미 치른 경기는 확정(1/0)으로 두고 남은 경기만 predictPA로 예측
    반환: Map(선수 idx → 준결승(4강) 라운드에 도달할 확률) */
const SEMI_MEMO = new WeakMap();
function semiReachProbs(level, opts) {
  const asOf = (opts && opts.asOf) || null;
  const pre = !!(opts && opts.pre);
  let memo = SEMI_MEMO.get(level);
  if (!memo) { memo = new Map(); SEMI_MEMO.set(level, memo); }
  const key = (pre ? 'pre' : 'live') + '|' + asOfKeyOf(asOf) + '|v' + (DATA.detailVer || 0);
  if (memo.has(key)) return memo.get(key);
  const R = level.rounds || 1;
  const out = new Map();
  if (R < 2) {                                   // 4명 이하 체급은 1회전이 곳 4강
    supportCandidates(level).forEach((c) => out.set(String(c.idx), 1));
    memo.set(key, out);
    return out;
  }
  const slots = buildTree(level, pre ? { ignoreActual: true, asOf } : { asOf });
  const dists = [];
  for (let r = 1; r <= R; r++) dists.push(new Array(slots[r - 1].length).fill(null));
  for (let r = 1; r <= R; r++) {
    for (let i = 0; i < slots[r - 1].length; i++) {
      const s = slots[r - 1][i];
      const d = new Map();
      if (s) {
        // 실제 결과·부전으로 승자가 정해진 슬롯은 확률 1/0
        if (s.pred && s.pred.decided && s.winner) {
          d.set(String(s.winner), 1);
        } else if (r === 1) {
          if (s.left && s.right) {
            const p = predictPA(s.left, s.right, asOf);
            d.set(String(s.left), p);
            d.set(String(s.right), 1 - p);
          } else if (s.left || s.right) {
            d.set(String(s.left || s.right), 1);
          }
        } else {
          // 이전 라운드 두 슬롯의 승자 분포를 predictPA로 곱해 합산
          const A = dists[r - 2][i * 2] || new Map();
          const B = dists[r - 2][i * 2 + 1] || new Map();
          if (!A.size && !B.size) {
            // 빈 슬롯
          } else if (!A.size || !B.size) {
            (A.size ? A : B).forEach((p, k) => d.set(k, p));
          } else {
            A.forEach((pa, a) => B.forEach((pb, b) => {
              const pq = pa * pb;
              if (pq < 1e-7) return;
              const w = predictPA(a, b, asOf);
              d.set(a, (d.get(a) || 0) + pq * w);
              d.set(b, (d.get(b) || 0) + pq * (1 - w));
            }));
          }
        }
      }
      dists[r - 1][i] = d;
    }
  }
  // 4강 = 준결승 라운드(R-1) 슬롯에 도달한 확률의 합
  (dists[R - 2] || []).forEach((d) => d && d.forEach((p, k) => out.set(k, (out.get(k) || 0) + p)));
  memo.set(key, out);
  return out;
}

/** 이미 4강(준결승) 자리를 확보했는가 — 준결승·결승·3·4위전 명단에 실제 이름이 올라 있으면 */
function semiSecured(level, idx) {
  const key = String(idx);
  const R = level.rounds || 1;
  if (R < 2) return true;
  return (level.matches || []).some((m) => m && m.round >= R - 1 && !m.bye && !matchHasPlaceholder(m)
    && ((m.left && String(m.left.idx) === key && !isNoShow(m.left.name))
      || (m.right && String(m.right.idx) === key && !isNoShow(m.right.name))));
}

/** 내 선수의 라운드별 경로 — {rows, hurdle, refRow, stateTxt, stateCls} */
function supportPath(level, idx, gid) {
  const key = String(idx);
  const R = level.rounds || 1;
  const asOf = asOfFor(gid || state.gid);
  const noShow = playerNoShowInLevel(level, key);
  const slots = buildTree(level, { asOf });
  // 1) 내가 처음 등장하는 라운드·슬롯 (128강 대회면 1회전 슬롯)
  let r0 = 0, i0 = 0;
  for (let r = 1; r <= R && !r0; r++) {
    const arr = slots[r - 1] || [];
    for (let i = 0; i < arr.length; i++) {
      const s = arr[i];
      if (s && (String(s.left) === key || String(s.right) === key)) { r0 = r; i0 = i; break; }
    }
  }
  if (!r0) return null;
  const rows = [];
  let lastI = i0;
  for (let r = r0; r <= R; r++) {
    const i = i0 >> (r - r0);
    const s = (slots[r - 1] || [])[i];
    if (!s) break;
    // 모델이 지는 쪽으로 본 경기라도 '내가 올라간다면'의 상대는 계속 그린다(v23 규칙).
    // 다만 빈 슬롯(아무도 배치되지 않은 자리)에서 끊는다 — 부전으로 끊긴 선수의 경로가
    // 다른 경기의 같은 인덱스 슬롯(예: 결승 자리)으로 잘못 이어지지 않게 한다(v24).
    // 빈 슬롯(아무도 배치되지 않음)이면 경로 끝
    if (!s.actual && !s.left && !s.right) break;
    // 상대 — 1회전은 같은 슬롯의 반대편, 이후는 인접 슬롯(다른 절반)의 승자
    let oppIdx = null;
    if (r === r0) {
      oppIdx = String(s.left) === key ? s.right : s.left;
    } else {
      const prevI = i0 >> (r - 1 - r0);
      const mySideIsLeft = prevI % 2 === 0;
      const sib = (slots[r - 2] || [])[i * 2 + (mySideIsLeft ? 1 : 0)];
      oppIdx = sib ? sib.winner : null;
    }
    const m = s.actual;
    const actual = !!(m && m.winner && !m.bye && !matchHasPlaceholder(m));
    const won = actual ? String(m.winner === 'L' ? m.left.idx : m.right.idx) === key : null;
    const opp = oppIdx ? String(oppIdx) : null;
    rows.push({
      round: r,
      roundName: level.roundNames[r - 1] || `${Math.pow(2, R - r + 1)}강`,
      oppIdx: opp,
      oppName: opp ? pName(opp) : '',
      oppTeam: opp ? pTeam(opp) : '',
      myP: opp ? predictPA(key, opp, asOf) : null,
      decided: actual,
      won,
      status: actual ? (won ? 'win' : 'loss') : (opp ? 'pred' : (s.pred && s.pred.bye ? 'bye' : 'wait')),
      method: actual && m.method ? m.method : '',
    });
    lastI = i;
    if (actual && !won) break;                   // 진 경기 다음은 탈락이다
  }

  // 2) 가장 주의할 선수 — 아직 안 치른 경기 중 승률이 가장 낮은 상대.
  //    이미 다 치렀으면 그 대회에서 실제로 진 상대(탈락을 만든 경기)를 먼저 집고, 없으면 경로 전체에서 가장 낮은 승률
  const pool = rows.filter((x) => x.myP != null);
  const upcoming = pool.filter((x) => !x.decided);
  const lost = pool.filter((x) => x.status === 'loss');
  const from = upcoming.length ? upcoming : (lost.length ? lost : pool);
  let hurdle = null;
  from.forEach((x) => { if (!hurdle || x.myP < hurdle.myP) hurdle = x; });

  // 3) 이미 탈락했으면 다음 라운드 참고 정보
  const last = rows[rows.length - 1];
  let refRow = null;
  if (last && last.status === 'loss' && last.round < R) {
    const nr = last.round + 1;
    const ns = (slots[nr - 1] || [])[lastI >> 1];
    if (ns) {
      const nmOf = (idx2, sd) => (idx2 ? pName(idx2) : (sd && sd.name && !isNoShow(sd.name) ? sd.name : ''));
      const L = nmOf(ns.left, ns.actual && ns.actual.left);
      const Rr = nmOf(ns.right, ns.actual && ns.actual.right);
      if (L || Rr) refRow = { roundName: level.roundNames[nr - 1] || `${nr}회전`, text: `${L || '미정'} vs ${Rr || '미정'}` };
    }
  }

  let stateTxt = '결승까지 예상 경로', stateCls = '';
  const ms = levelMedalSets(level, gid);
  if (ms.gold === key) { stateTxt = '🏆 우승 확정'; stateCls = 'gold'; }
  else if (ms.silver === key) { stateTxt = '🥈 준우승(은메달)'; stateCls = 'silver'; }
  else if (ms.bronze.has(key)) { stateTxt = '🥉 동메달'; stateCls = 'bronze'; }
  else if (noShow) { stateTxt = '이 대회 불참'; stateCls = 'out'; }
  else if (last && last.status === 'win' && last.round === R) { stateTxt = '🏆 우승 확정'; stateCls = 'gold'; }
  else if (last && last.status === 'loss') {
    if (last.round === R) { stateTxt = '🥈 준우승(은메달)'; stateCls = 'silver'; }
    else { stateTxt = `${last.roundName} 탈락`; stateCls = 'out'; }
  } else if (last && last.round === R && last.status === 'pred') { stateTxt = '결승 진출 예상'; stateCls = 'live'; }
  return { rows, hurdle, refRow, stateTxt, stateCls, noShow };
}

/** 상대 한 줄 — 주력 방향 · 조심할 주특기 · 내가 노릴 실점 취약 */
function supportChips(oppIdx) {
  const d = DATA.details[String(oppIdx)] || null;
  const out = [];
  const t = d ? lrTendency(d) : null;
  if (t) {
    if (t.cls === 'both') out.push(['dir', `양쪽 구사 ${Math.min(t.lp, t.rp)}:${Math.max(t.lp, t.rp)}`]);
    else if (t.cls === 'right') out.push(['dir', `우측 주력 ${t.rp}%`]);
    else if (t.cls === 'left') out.push(['dir', `좌측 주력 ${t.lp}%`]);
    else if (!t.useGain) out.push(['dir', `실점 좌 ${t.lp}% · 우 ${t.rp}%`]);
    else out.push(['dir', `좌우 균형 ${t.lp}:${t.rp}`]);
  }
  const win = tacList(d, 'win'), loss = tacList(d, 'loss');
  if (win.length) out.push(['warn', `주의 ${win[0][0]} ${win[0][1]}회`]);
  if (loss.length) {
    let txt = `공략 ${loss[0][0]} ${loss[0][1]}회`;
    const [gl, gr, ll, rr] = (d && d.lr) || [0, 0, 0, 0];
    const lb = (Number(ll) || 0) + (Number(rr) || 0);
    if (lb >= 4) {
      const lpp = Math.round(((Number(ll) || 0) * 100) / lb);
      if (lpp >= 60) txt += ` · 좌 실점 ${lpp}%`;
      else if (lpp <= 40) txt += ` · 우 실점 ${100 - lpp}%`;
    }
    out.push(['hit', txt]);
  }
  if (!out.length) out.push(['warn', '전산망 기술 기록 없음']);
  return out;
}

function hideSupportCands() {
  // v25 — 후보는 #supMenu 커스텀 드롭다운이 보여 준다. 옛 칩 영역은 없어졌으니 남아 있으면 치운다.
  const box = $('#supCands');
  if (!box) return;
  box.classList.add('hidden');
  box.innerHTML = '';
}

function selectSupport(idx) {
  state.supportIdx = String(idx);
  const me = supportEntry(SUPPORT.level, idx);
  const input = $('#supInput');
  if (COMBO.sup) COMBO.sup.close();          // v25 — 후보 목록을 먼저 확실히 닫는다
  if (input) {
    input.value = me ? me.name : pName(idx);
    // 이름을 고르면 포커스·키보드 자동완성까지 닫는다
    if (document.activeElement === input) input.blur();
  }
  hideSupportCands();
  const clearBtn = $('#supClear');
  if (clearBtn) clearBtn.classList.remove('hidden');
  renderSupportBody();
  highlightSupportInBracket();
}

function clearSupport() {
  state.supportIdx = null;
  if (COMBO.sup) COMBO.sup.close();          // v25 — 후보 목록도 함께 닫는다
  const input = $('#supInput');
  if (input) input.value = '';
  hideSupportCands();
  const clearBtn = $('#supClear');
  if (clearBtn) clearBtn.classList.add('hidden');
  renderSupportBody();
  highlightSupportInBracket();
}

/* ================================================================ v25 커스텀 다크 드롭다운
   네이티브 <datalist>는 안드로이드 네이버 인앱 브라우저에서 선택 뒤에도 흰 자동완성 팝업이
   화면에 남아 목록을 가린다(2026-12-03 제보 사진). 그래서 list/datalist를 전부 걷어내고
   입력창 바로 아래에 직접 그리는 다크 네이비 후보 목록으로 바꾼다.
   · 최대 COMBO_LIMIT(9)개 — 넘치면 스크롤
   · 후보를 누르면 hidden + innerHTML 비움 + blur() → 어떤 브라우저에도 잔상이 남지 않는다
   · 바깥 터치·Escape·✕ 버튼도 즉시 닫는다 */
const COMBO_LIMIT = 9;
const COMBO = { school: null, sup: null };

function comboAttach(cfg) {
  const c = {
    input: cfg.input, menu: cfg.menu,
    getItems: cfg.getItems, itemHTML: cfg.itemHTML,
    emptyHTML: cfg.emptyHTML, onPick: cfg.onPick,
    open: false, items: [], active: -1,
  };
  if (!c.input || !c.menu) return null;

  const nodes = () => Array.from(c.menu.querySelectorAll('.combo-item'));

  const close = () => {
    c.open = false; c.active = -1; c.items = [];
    c.menu.classList.add('hidden');
    c.menu.innerHTML = '';
    c.input.setAttribute('aria-expanded', 'false');
  };

  const paint = () => {
    const q = String(c.input.value || '').trim();
    let list = [];
    try { list = c.getItems(q) || []; } catch (e) { list = []; }
    c.items = list.slice(0, COMBO_LIMIT);
    c.active = -1;
    c.menu.innerHTML = '';
    if (!c.items.length) {
      const p = document.createElement('p');
      p.className = 'combo-empty';
      p.innerHTML = c.emptyHTML ? c.emptyHTML(q) : '검색 결과가 없습니다.';
      c.menu.appendChild(p);
      return;
    }
    c.items.forEach((it, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'combo-item';
      b.setAttribute('role', 'option');
      b.dataset.i = String(i);
      b.innerHTML = c.itemHTML(it);
      // mousedown 기본동작을 막아 입력창 포커스가 먼저 빠지지 않게 한다(클릭이 그대로 들어온다)
      b.addEventListener('mousedown', (e) => e.preventDefault());
      b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); choose(i); });
      c.menu.appendChild(b);
    });
  };

  const show = () => {
    if (!c.open) {
      c.open = true;
      c.menu.classList.remove('hidden');
      c.input.setAttribute('aria-expanded', 'true');
    }
    paint();
  };

  const choose = (i) => {
    const it = c.items[i];
    if (it === undefined) return;
    close();                 // ① 목록을 완전히 닫고
    c.input.blur();          // ② 포커스·키보드 자동완성까지 해제
    c.onPick(it);            // ③ 값 적용·화면 갱신
  };

  const focusAt = (i) => {
    if (!c.items.length) return;
    c.active = (i + c.items.length) % c.items.length;
    nodes().forEach((n, k) => n.classList.toggle('on', k === c.active));
    const cur = nodes()[c.active];
    if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: 'nearest' });
  };

  c.input.addEventListener('focus', show);
  c.input.addEventListener('click', show);
  c.input.addEventListener('input', show);
  c.input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (!c.open) show(); focusAt(c.active + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); if (!c.open) show(); focusAt(c.active - 1); }
    else if (e.key === 'Escape') {
      // 기본 동작(search 입력이 Escape로 값을 지우는 것)을 막고 목록만 닫는다
      if (c.open) { e.preventDefault(); close(); e.stopPropagation(); }
    }
    else if (e.key === 'Enter' && c.open) {
      if (!c.items.length) return;
      e.preventDefault();
      choose(c.active >= 0 ? c.active : 0);
    }
  });
  // 안전망 — 키보드·프로그램으로 포커스가 빠지면 닫는다(후보 클릭은 choose가 이미 닫음)
  c.input.addEventListener('blur', () => {
    setTimeout(() => { if (!c.menu.contains(document.activeElement)) close(); }, 90);
  });

  c.show = show; c.close = close;
  c.refresh = () => { if (c.open) paint(); };
  return c;
}

function comboCloseAll() {
  Object.keys(COMBO).forEach((k) => { if (COMBO[k]) COMBO[k].close(); });
}

/* 바깥 터치 — 후보 목록·입력창 밖을 누르면 즉시 닫는다 */
function comboOutside(e) {
  Object.keys(COMBO).forEach((k) => {
    const c = COMBO[k];
    if (!c || !c.open) return;
    if (c.input === e.target || c.menu.contains(e.target)) return;
    c.close();
  });
}

/** 학교 후보 — 이름 부분 일치('도개중'도 '도개중학교'로), 인원 많은 학교부터 */
function comboSchoolItems(q) {
  const teams = (SCHOOL.loaded && Array.isArray(SCHOOL.teams)) ? SCHOOL.teams : [];
  if (!q) return teams.slice(0, COMBO_LIMIT);
  const qb = q.replace(/학교$/, '');
  return teams.filter((t) => {
    const bare = t.name.replace(/학교$/, '');
    return t.name.includes(q) || (!!qb && bare.includes(qb));
  }).slice(0, COMBO_LIMIT);
}
function comboSchoolItemHTML(t) {
  return `<b>${esc(t.name)}</b><s>(${t.n}명)</s>`;
}

/** 내 선수 후보 — 이 체급 참가 선수만, 동명이인은 소속·번호로 구분 */
function comboSupportItems(q) {
  const cands = SUPPORT.level ? supportCandidates(SUPPORT.level) : [];
  if (!q) return cands.slice(0, COMBO_LIMIT);
  const { list } = supportLookup(q);
  return list.slice(0, COMBO_LIMIT);
}
function comboSupportItemHTML(c) {
  const meta = [c.team || '', c.num ? `${c.num}번` : ''].filter(Boolean).join(' · ');
  return `<b>${esc(c.name)}</b><s>(${esc(meta)})</s>`;
}

/** 입력값으로 참가 선수 찾기 — 이름이 정확히 같은 선수를 먼저, 없으면 이름·소속 부분 일치 */
function supportLookup(q) {
  const s = String(q || '').trim();
  const cands = supportCandidates(SUPPORT.level);
  if (!s) return { list: [], exact: [] };
  const exact = cands.filter((c) => c.name === s);
  if (exact.length) return { list: exact, exact };
  const low = s.toLowerCase();
  return { list: cands.filter((c) => `${c.name} ${c.team}`.toLowerCase().includes(low)).slice(0, 12), exact: [] };
}

/** 내 선수가 속한 경기 카드·이름을 은은하게 하이라이트 */
function highlightSupportInBracket() {
  const key = state.supportIdx != null ? String(state.supportIdx) : '';
  $$('#bracket .match').forEach((card) => {
    let hit = false;
    Array.from(card.querySelectorAll('.mrow')).forEach((row) => {
      const mine = !!key && row.dataset.idx === key;
      row.classList.toggle('mine', mine);
      if (mine) hit = true;
    });
    card.classList.toggle('mine', hit);
  });
}

/** 서포트 카드의 경기 줄을 누르면 나(A)와 그 상대(B)의 1:1 상세 분석으로 */
function openSupportMatch(meIdx, oppIdx) {
  if (!meIdx || !oppIdx) return;
  saveCurrentEntry();
  state.A = String(meIdx);
  state.B = String(oppIdx);
  state.asOfCtx = asOfFor(state.gid);
  state.asOf = state.asOfCtx;          // 서포트 카드와 같은 기준(이 대회 전)으로 계산
  state.tacSide = 'A';                 // 공략법 기본 탭 = 내 선수
  refreshPickCard('A'); refreshPickCard('B');
  showTab('matchup');                  // showTab이 runMatchup까지 호출한다
  pushHistory({ by: 0 });
}

/** 필승 서포트·상대 카드용 작은 영상 링크 — 실제 시합 영상이 없으면 빈 문자열 */
function miniVideoHTML(idx, cls) {
  const rv = recentVideos(idx)[0];
  const url = rv ? ytVideoURL(rv.v) : '';
  if (!url) return '';
  const w = videoWhere(rv);
  return `<a class="${cls || 'sr-vid'}" href="${url}" target="_blank" rel="noopener noreferrer"` +
    ` title="${esc(`${w} 실제 시합 영상`)}">▶ 영상</a>`;
}

function renderSupportBody() {
  const body = $('#supBody');
  if (!body) return;
  body.innerHTML = '';
  const level = SUPPORT.level;
  if (!level) return;
  const idx = state.supportIdx != null ? String(state.supportIdx) : null;
  if (!idx) {
    $('#supActions').classList.add('hidden');
    body.appendChild(el('div', 'sup-empty',
      '<b>내 이름을 넣어 보세요.</b> 이 체급 참가 선수 중에서 고르면 1회전부터 결승까지 만날 상대와 ' +
      '가장 주의할 선수, 라운드별 공략법을 정리해 드립니다.'));
    return;
  }
  const me = supportEntry(level, idx) || { idx, name: pName(idx), team: pTeam(idx), num: null };
  const path = supportPath(level, idx, state.gid);
  if (!path || !path.rows.length) {
    $('#supActions').classList.add('hidden');
    body.appendChild(el('div', 'sup-empty',
      `${esc(me.name)} 선수는 이 체급 대진표에서 자리를 찾지 못했습니다(참가 명단만 있고 대진이 비어 있을 수 있습니다).`));
    return;
  }
  $('#supActions').classList.remove('hidden');

  // 머리 — 내 선수 · 소속 · 체급 · 상태
  const metaBits = [me.team, level.levelName, me.num ? `${me.num}번` : ''].filter(Boolean);
  const head = el('div', 'sup-head');
  head.innerHTML = `<div class="sup-who"><b>${esc(me.name)}${dhBadgeHTML(idx)}</b><span>${esc(metaBits.join(' · '))}</span></div>` +
    `<span class="sup-state ${path.stateCls}">${esc(path.stateTxt)}</span>`;
  body.appendChild(head);

  // 최대 고비
  if (path.hurdle) {
    const h = path.hurdle;
    const hEl = el('div', 'sup-hurdle',
      '<span class="hwk">⚠️ 최대 고비</span>' +
      `<b>${esc(h.roundName)} ${esc(h.oppName)}${dhBadgeHTML(h.oppIdx)}</b>` +
      (h.oppTeam ? `<s>${esc(h.oppTeam)}</s>` : '') +
      '<span class="hmeta">' +
      `<span class="hp">예측 승률 ${Math.round(h.myP * 100)}%</span>` +
      (h.decided ? `<span class="hres ${h.won ? 'w' : 'l'}">실제 ${h.won ? '승' : '패'}</span>` : '') +
      '</span>' + miniVideoHTML(h.oppIdx, 'h-vid'));
    body.appendChild(hEl);
    const hvid = hEl.querySelector('.h-vid');
    if (hvid) hvid.addEventListener('click', (e) => e.stopPropagation());
  }

  // 라운드별 경로 — level.roundNames를 그대로 따라간다(128강 대회도 전 라운드)
  const road = el('div', 'sup-road');
  path.rows.forEach((r) => {
    const row = el('div', `sup-row ${r.status}${r.oppIdx ? ' tap' : ''}`);
    const pct = r.myP != null ? `${Math.round(r.myP * 100)}%` : '—';
    const pLabel = r.status === 'win' ? '확정 승' : r.status === 'loss' ? '확정 패'
      : r.status === 'bye' ? '부전' : r.status === 'wait' ? '미정' : '예측';
    const oppHTML = r.oppIdx
      ? `<div class="sr-opp"><span class="nm">${esc(r.oppName)}${dhBadgeHTML(r.oppIdx)}</span>` +
        `<span class="tm">${esc(r.oppTeam || '')}</span>${miniVideoHTML(r.oppIdx)}</div>` +
        `<div class="sr-chips">${supportChips(r.oppIdx).map(([c, t]) => `<span class="chip ${c}">${esc(t)}</span>`).join('')}</div>`
      : `<div class="sr-opp"><span class="nm dim">${r.status === 'bye' ? '부전 진출' : '상대 미정'}</span>` +
        `<span class="tm">${r.status === 'bye' ? '상대 없이 다음 라운드' : '앞 경기 결과에 따라'}</span></div>`;
    row.innerHTML = `<div class="sr-r">${esc(r.roundName)}</div>` +
      `<div class="sr-mid">${oppHTML}</div>` +
      `<div class="sr-p"><b>${pct}</b><span>${pLabel}</span></div>` +
      (r.oppIdx ? '<span class="sr-go" aria-hidden="true">›</span>' : '');
    if (r.oppIdx) {
      row.title = `${r.oppName} 선수와 1:1 상세 분석`;
      row.onclick = () => openSupportMatch(idx, r.oppIdx);
      row.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openSupportMatch(idx, r.oppIdx); } };
      row.setAttribute('role', 'button');
      row.tabIndex = 0;
      const rv = row.querySelector('.sr-vid');
      if (rv) rv.addEventListener('click', (e) => e.stopPropagation());
    }
    road.appendChild(row);
  });
  body.appendChild(road);

  if (path.refRow) {
    body.appendChild(el('div', 'sup-ref',
      `<span>${esc(path.refRow.roundName)} 참고</span> ${esc(path.refRow.text)} — 내가 올라갔다면 만났을 대진입니다.`));
  }
  body.appendChild(el('p', 'sup-foot',
    '승률은 1:1 매치업과 같은 계산식(이 대회 전 기준)이고, 주의·공략은 그 상대의 전산망 득점·실점 기술입니다. ' +
    '경기 줄을 누르면 1:1 상세 분석으로 이동합니다.'));
}

function renderSupport(level) {
  SUPPORT.level = level || null;
  const body = $('#supBody');
  if (!body) return;
  const cands = supportCandidates(level);
  const input = $('#supInput');
  if (input) input.placeholder = cands.length ? `선수 이름 입력 (참가 ${cands.length}명)` : '선수 이름을 입력하세요';
  if (COMBO.sup) COMBO.sup.refresh();          // v25 — 체급이 바뀌면 후보 목록도 새로
  const hint = $('#supHint');
  if (hint) hint.textContent = cands.length ? `참가 ${cands.length}명 · 이름을 고르면 결승까지` : '이름을 넣으면 결승까지 상대·공략';
  // 고른 선수가 이 체급에 없으면(대회·종별·체급 전환) 선택을 푼다
  if (state.supportIdx != null && !supportEntry(level, state.supportIdx)) {
    state.supportIdx = null;
    if (input) input.value = '';
    hideSupportCands();
  } else if (state.supportIdx != null && input && document.activeElement !== input) {
    const me = supportEntry(level, state.supportIdx);
    if (me) input.value = me.name;
  }
  const clearBtn = $('#supClear');
  if (clearBtn) clearBtn.classList.toggle('hidden', state.supportIdx == null);
  renderSupportBody();
}

/* ================================================================ v24 공략 카드 PNG
   서포트 카드를 1080px 세로형 이미지로 그려 카톡으로 바로 보낼 수 있게 저장한다.
   다크 네이비 배경 + 골드 테마, 글자는 크게(이름 68px·상대 34px·승률 36px).
   내용: 선수 이름·소속·체급·상태 / ⚠️ 최대 고비 / 라운드별 상대·예상 승률·좌우 방향·주의/공략 기술. */
function cardFont() {
  return '"Noto Sans KR", "Apple SD Gothic Neo", "Malgun Gothic", sans-serif';
}
function roundRect(g, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  g.beginPath();
  g.moveTo(x + rr, y);
  g.arcTo(x + w, y, x + w, y + h, rr);
  g.arcTo(x + w, y + h, x, y + h, rr);
  g.arcTo(x, y + h, x, y, rr);
  g.arcTo(x, y, x + w, y, rr);
  g.closePath();
}
function fitText(g, text, maxW) {
  let t = String(text == null ? '' : text);
  if (g.measureText(t).width <= maxW) return t;
  while (t.length > 1 && g.measureText(t + '…').width > maxW) t = t.slice(0, -1);
  return t + '…';
}
function wrapLines(g, text, maxW, maxLines) {
  const words = String(text || '').split(/\s+/).filter(Boolean);
  const lines = [];
  let cur = '';
  for (const w of words) {
    const next = cur ? `${cur} ${w}` : w;
    if (g.measureText(next).width <= maxW) { cur = next; continue; }
    if (cur) lines.push(cur);
    cur = w;
    if (lines.length === maxLines) break;
  }
  if (cur && lines.length < maxLines) lines.push(cur);
  return lines;
}

function supportCardCanvas(level, idx) {
  const me = supportEntry(level, idx) || { name: pName(idx), team: pTeam(idx), num: null };
  const path = supportPath(level, idx, state.gid);
  if (!path || !path.rows.length) return null;
  const W = 1080, PAD = 56;
  const F = cardFont();
  const rows = path.rows.map((r) => {
    const chips = r.oppIdx ? supportChips(r.oppIdx) : [];
    return { r, chipTxt: chips.map((x) => x[1]).join(' · ') };
  });
  const probe = document.createElement('canvas').getContext('2d');
  const innerW = W - PAD * 2 - 32;
  rows.forEach((x) => {
    probe.font = `600 21px ${F}`;
    x.chipLines = x.chipTxt ? wrapLines(probe, x.chipTxt, innerW - 150 - 130, 2) : [];
    x.h = 104 + (x.chipLines.length > 1 ? (x.chipLines.length - 1) * 27 : 0);
  });
  const HEAD = 300, HURDLE = 176, ROAD_T = 76, FOOT = 132;
  const roadH = rows.reduce((s, x) => s + x.h + 10, 0);
  const H = HEAD + HURDLE + ROAD_T + roadH + FOOT;

  const c = document.createElement('canvas');
  c.width = W; c.height = H;
  const g = c.getContext('2d');
  // 배경 — 다크 네이비 + 옥수수빛 광원
  const bg = g.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, '#0b1220'); bg.addColorStop(0.5, '#0d1728'); bg.addColorStop(1, '#091120');
  g.fillStyle = bg; g.fillRect(0, 0, W, H);
  const glow = g.createRadialGradient(W * 0.88, 0, 0, W * 0.88, 0, 760);
  glow.addColorStop(0, 'rgba(246,196,69,.17)'); glow.addColorStop(1, 'rgba(246,196,69,0)');
  g.fillStyle = glow; g.fillRect(0, 0, W, 560);
  // 금테두리 + 상단 골드 라인
  g.strokeStyle = 'rgba(246,196,69,.5)'; g.lineWidth = 3;
  roundRect(g, 24, 24, W - 48, H - 48, 30); g.stroke();
  g.fillStyle = '#f6c445'; roundRect(g, PAD, 58, 96, 8, 4); g.fill();

  g.textAlign = 'left'; g.textBaseline = 'alphabetic';
  g.fillStyle = '#f6c445'; g.font = `800 24px ${F}`;
  g.fillText('유도 승자예측 · 필승 공략 카드', PAD, 112);

  // 상태 배지(오른쪽 위)
  const stTxt = path.stateTxt || '결승까지 예상 경로';
  g.font = `800 24px ${F}`;
  const stW = Math.min(g.measureText(stTxt).width + 44, 360);
  const stX = W - PAD - stW;
  const stTone = path.stateCls === 'gold' ? ['rgba(246,196,69,.16)', 'rgba(246,196,69,.6)', '#fcd34d']
    : path.stateCls === 'silver' ? ['rgba(203,213,225,.12)', 'rgba(203,213,225,.5)', '#e2e8f0']
    : path.stateCls === 'bronze' ? ['rgba(217,141,95,.14)', 'rgba(217,141,95,.55)', '#e6a97f']
    : path.stateCls === 'out' ? ['rgba(148,163,184,.1)', 'rgba(148,163,184,.4)', '#94a3b8']
    : ['rgba(56,189,248,.13)', 'rgba(56,189,248,.45)', '#7dd3fc'];
  roundRect(g, stX, 84, stW, 46, 23);
  g.fillStyle = stTone[0]; g.fill();
  g.strokeStyle = stTone[1]; g.lineWidth = 2; g.stroke();
  g.fillStyle = stTone[2]; g.textAlign = 'center';
  g.fillText(fitText(g, stTxt, stW - 30), stX + stW / 2, 116);
  g.textAlign = 'left';

  // 이름 · 소속 · 체급
  g.fillStyle = '#e8eefc'; g.font = `900 68px ${F}`;
  g.fillText(fitText(g, me.name, W - PAD * 2 - 330), PAD, 200);
  const metaBits = [me.team, level.levelName, me.num ? `${me.num}번` : ''].filter(Boolean);
  g.fillStyle = '#8ea1c0'; g.font = `600 27px ${F}`;
  g.fillText(fitText(g, metaBits.join(' · '), W - PAD * 2 - 40), PAD, 246);

  g.strokeStyle = '#1e2c44'; g.lineWidth = 2;
  g.beginPath(); g.moveTo(PAD, HEAD); g.lineTo(W - PAD, HEAD); g.stroke();

  // 최대 고비
  const hy = HEAD + 16;
  roundRect(g, PAD, hy, W - PAD * 2, 150, 18);
  g.fillStyle = 'rgba(42,29,18,.92)'; g.fill();
  g.strokeStyle = '#6b4a1e'; g.lineWidth = 2; g.stroke();
  g.fillStyle = '#fbbf24'; g.font = `900 24px ${F}`;
  g.fillText('⚠️ 최대 고비', PAD + 26, hy + 44);
  const h = path.hurdle;
  if (h) {
    g.fillStyle = '#fff1d6'; g.font = `900 34px ${F}`;
    g.fillText(fitText(g, `${h.roundName} ${h.oppName}`, W - PAD * 2 - 300), PAD + 26, hy + 98);
    g.fillStyle = '#c9a97a'; g.font = `600 22px ${F}`;
    g.fillText(fitText(g, h.oppTeam || '', W - PAD * 2 - 300), PAD + 26, hy + 130);
    g.textAlign = 'right';
    g.fillStyle = '#fcd34d'; g.font = `900 36px ${F}`;
    g.fillText(`${Math.round(h.myP * 100)}%`, W - PAD - 26, hy + 98);
    g.fillStyle = '#c9a97a'; g.font = `700 19px ${F}`;
    g.fillText(h.decided ? (h.won ? '실제 승' : '실제 패') : '예측 승률', W - PAD - 26, hy + 126);
    g.textAlign = 'left';
  } else {
    g.fillStyle = '#c9a97a'; g.font = `700 24px ${F}`;
    g.fillText('경로 상 상대 미정', PAD + 26, hy + 110);
  }

  // 라운드별 경로
  const rtY = HEAD + HURDLE + 46;
  g.fillStyle = '#e8eefc'; g.font = `900 30px ${F}`;
  g.fillText('결승까지 경로', PAD, rtY);
  g.textAlign = 'right'; g.fillStyle = '#63748f'; g.font = `600 20px ${F}`;
  g.fillText('라운드별 상대 · 예측 승률 · 공략', W - PAD, rtY);
  g.textAlign = 'left';

  let y = HEAD + HURDLE + ROAD_T;
  rows.forEach((x) => {
    const r = x.r;
    roundRect(g, PAD, y, W - PAD * 2, x.h, 16);
    g.fillStyle = '#0e1828'; g.fill();
    g.lineWidth = 2;
    g.strokeStyle = r.status === 'win' ? '#6b541e' : r.status === 'loss' ? '#3a4256' : '#1e2c44';
    g.stroke();
    // 라운드 배지
    roundRect(g, PAD + 18, y + 26, 110, 46, 10);
    g.fillStyle = r.status === 'win' ? '#2a2312' : r.status === 'loss' ? '#1a1f2c' : '#12283f'; g.fill();
    g.strokeStyle = r.status === 'win' ? '#6b541e' : r.status === 'loss' ? '#3a4256' : '#1f4b6b'; g.stroke();
    g.fillStyle = r.status === 'win' ? '#fcd34d' : r.status === 'loss' ? '#cbd5e1' : '#9ad4ff';
    g.font = `900 24px ${F}`; g.textAlign = 'center';
    g.fillText(r.roundName, PAD + 73, y + 57);
    g.textAlign = 'left';
    // 상대 이름 · 소속
    const nx = PAD + 146;
    const nm = r.oppIdx ? r.oppName : (r.status === 'bye' ? '부전 진출' : '상대 미정');
    g.fillStyle = r.status === 'win' ? '#fcd34d' : r.status === 'loss' ? '#9fb0c9' : '#e8eefc';
    g.font = `800 34px ${F}`;
    const nmW = Math.min(g.measureText(nm).width, 420);
    g.fillText(fitText(g, nm, 420), nx, y + 52);
    if (r.oppTeam) {
      g.fillStyle = '#63748f'; g.font = `600 21px ${F}`;
      g.fillText(fitText(g, r.oppTeam, 330), nx + nmW + 14, y + 52);
    }
    // 공략 칩
    if (x.chipLines.length) {
      g.fillStyle = '#a5b4c8'; g.font = `600 21px ${F}`;
      x.chipLines.forEach((ln, i) => g.fillText(ln, nx, y + 84 + i * 27));
    }
    // 승률
    const pct = r.myP != null ? `${Math.round(r.myP * 100)}%` : '—';
    g.textAlign = 'right';
    g.fillStyle = r.status === 'win' ? '#fcd34d' : r.status === 'loss' ? '#9fb0c9' : '#7dd3fc';
    g.font = `900 36px ${F}`;
    g.fillText(pct, W - PAD - 24, y + 54);
    g.fillStyle = '#63748f'; g.font = `700 19px ${F}`;
    const lab = r.status === 'win' ? '확정 승' : r.status === 'loss' ? '확정 패'
      : r.status === 'bye' ? '부전' : r.status === 'wait' ? '미정' : '예측';
    g.fillText(lab, W - PAD - 24, y + 82);
    g.textAlign = 'left';
    y += x.h + 10;
  });

  // 꼬리말
  const fy = H - FOOT + 34;
  g.strokeStyle = '#1e2c44'; g.lineWidth = 2;
  g.beginPath(); g.moveTo(PAD, fy - 24); g.lineTo(W - PAD, fy - 24); g.stroke();
  g.fillStyle = '#8ea1c0'; g.font = `600 21px ${F}`;
  g.fillText('스포츠다이어리 유도 전산망 · 이 대회 전(as-of) 기준 · 좌우는 던지는 기술 방향', PAD, fy + 8);
  g.fillStyle = '#f6c445'; g.font = `800 22px ${F}`;
  g.fillText('유도 승자예측 v27 · https://is.gd/n6V8Qs', PAD, fy + 42);
  const today = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10).replace(/-/g, '.');
  g.textAlign = 'right'; g.fillStyle = '#63748f'; g.font = `600 20px ${F}`;
  g.fillText(today, W - PAD, fy + 42);
  g.textAlign = 'left';
  return c;
}

function saveSupportCard() {
  const level = SUPPORT.level;
  const idx = state.supportIdx != null ? String(state.supportIdx) : null;
  if (!level || !idx) { toast('먼저 내 선수를 골라 주세요.'); return; }
  let canvas = null;
  try { canvas = supportCardCanvas(level, idx); } catch (e) { canvas = null; }
  if (!canvas) { toast('이 선수의 공략 카드를 만들 수 없습니다.'); return; }
  const me = supportEntry(level, idx) || {};
  const safe = String(me.name || pName(idx) || '선수').replace(/[\\/:*?"<>|]/g, '');
  const done = (blob) => {
    if (!blob) { toast('이미지 저장에 실패했습니다.'); return; }
    const a = document.createElement('a');
    const href = URL.createObjectURL(blob);
    a.href = href;
    a.download = `${safe}_필승공략카드.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 8000);
    toast('공략 카드를 저장했습니다 — 카톡으로 바로 보내 보세요');
  };
  if (canvas.toBlob) canvas.toBlob(done, 'image/png');
  else done(null);
}

/* ================================================================ v24 우리 학교 모아보기
   지금 고른 대회의 전 종별·전 체급 대진표를 모두 받아, 한 학교 선수 전원을 한 화면에 모은다.
   · 상태: 우승/준우승/동메달/탈락/진행 중 몇 강/출전 대기
   · 다음(또는 마지막) 상대와 모델 예측 승률 — 서포트 카드와 같은 계산(supportPath/predictPA)
   · 줄을 누르면 그 체급 대진표로 이동하며 그 선수의 필승 서포트까지 선택된다 */
const SCHOOL = { gid: null, levels: [], teams: [], loading: null, loaded: false };

function schoolReset() {
  SCHOOL.gid = state.gid;
  SCHOOL.levels = [];
  SCHOOL.teams = [];
  SCHOOL.loaded = false;
  SCHOOL.loading = null;
  SCHOOL.rowsKey = '';
  SCHOOL.rowsReady = false;
  SCHOOL.token = (SCHOOL.token || 0) + 1;
}

/** v26 — 상단 대회·종별·체급을 '사용자가 직접' 바꾸면(select change) 우리 팀 검색어와 결과를 비운다.
    바꾼 체급의 메달리스트·대진표가 바로 보이게 하기 위해서다.
    openSchoolPlayer()처럼 코드로 체급을 옮길 때는 select의 change 이벤트가 나지 않으므로,
    우리 팀 목록에서 선수 줄을 눌러 이동하는 경우에는 검색어와 결과가 그대로 유지된다. */
function clearSchool() {
  if (COMBO.school) COMBO.school.close();     // 열려 있던 후보 목록도 함께 닫는다
  state.school = '';
  SCHOOL.rowsKey = '';                        // 같은 학교를 다시 넣어도 새로 계산
  SCHOOL.rowsReady = false;
  const inp = $('#schoolInput');
  if (inp) inp.value = '';
  renderSchool();
}

function schoolLoad() {
  if (SCHOOL.gid !== state.gid) schoolReset();
  if (SCHOOL.loaded) return Promise.resolve(SCHOOL);
  if (SCHOOL.loading) return SCHOOL.loading;
  const gid = state.gid;
  const t = DATA.tIndex[gid];
  SCHOOL.loading = (async () => {
    const out = [];
    if (t) {
      const lists = await Promise.all((t.divisions || []).map(async (dv, di) => {
        const data = await getBracket(gid, dv.code);
        if (!data) return [];
        const div = data.divisions ? data.divisions.find((d) => d.code === dv.code)
          : (data.division && data.division.code === dv.code ? data.division : null);
        if (!div) return [];
        return (div.levels || []).map((lv) => ({ level: lv, divCode: dv.code, divName: dv.name, divIdx: di }));
      }));
      lists.forEach((l) => out.push(...l));
    }
    if (SCHOOL.gid !== gid) return SCHOOL;      // 불러오는 사이 대회가 바뀌었다
    SCHOOL.levels = out;
    const cnt = {};
    out.forEach((e) => supportCandidates(e.level).forEach((cd) => {
      const tm = (cd.team || '').trim();
      if (tm) cnt[tm] = (cnt[tm] || 0) + 1;
    }));
    SCHOOL.teams = Object.keys(cnt).map((name) => ({ name, n: cnt[name] }))
      .sort((a, b) => (b.n - a.n) || a.name.localeCompare(b.name));
    SCHOOL.loaded = true;
    SCHOOL.loading = null;
    return SCHOOL;
  })().catch(() => { SCHOOL.loading = null; return SCHOOL; });
  return SCHOOL.loading;
}

/** 이 체급에서 그 선수의 현재 상태 + 다음(또는 마지막) 상대 */
function schoolStatus(level, idx) {
  const path = supportPath(level, idx, state.gid);
  if (!path || !path.rows.length) return { txt: '대진 없음', cls: 'out', next: '' };
  const key = String(idx);
  const ms = levelMedalSets(level, state.gid);
  const rows = path.rows;
  const last = rows[rows.length - 1];
  const R = level.rounds || rows.length;
  let txt = '', cls = 'wait';
  if (ms.gold === key) { txt = '🏆 우승'; cls = 'gold'; }
  else if (ms.silver === key) { txt = '🥈 준우승'; cls = 'silver'; }
  else if (ms.bronze.has(key)) { txt = '🥉 동메달'; cls = 'bronze'; }
  else if (path.noShow) { txt = '불참'; cls = 'out'; }
  else if (last.status === 'win' && last.round === R) { txt = '🏆 우승'; cls = 'gold'; }
  else if (last.status === 'loss') {
    if (last.round === R) { txt = '🥈 준우승'; cls = 'silver'; }
    else if (last.round === R - 1 && R >= 2) { txt = '🥉 동메달'; cls = 'bronze'; }
    else { txt = `${last.roundName} 탈락`; cls = 'out'; }
  } else {
    const nx0 = rows.find((r) => r.status === 'pred');
    if (nx0) { txt = `진행 중 · ${nx0.roundName}`; cls = 'live'; }
    else if (last.status === 'bye') { txt = '부전 진출'; cls = 'live'; }
    else { txt = '출전 대기'; cls = 'wait'; }
  }
  const nx = rows.find((r) => r.status === 'pred' && r.oppIdx);
  let next = '';
  if (path.noShow) next = '출전 명단에 있으나 이 대회 불참';
  else if (nx) {
    next = `다음 ${nx.roundName} ${nx.oppName}${nx.oppTeam ? ` (${nx.oppTeam})` : ''} · 예측 ${Math.round(nx.myP * 100)}%`;
  } else {
    const done = rows.slice().reverse().find((r) => r.oppIdx);
    if (done) {
      next = `마지막 ${done.roundName} ${done.oppName} · ` +
        (done.status === 'win' ? '승' : done.status === 'loss' ? '패' : '기록') +
        (done.myP != null ? ` (예측 ${Math.round(done.myP * 100)}%)` : '');
    }
  }
  return { txt, cls, next };
}

function renderSchool() {
  const body = $('#schoolBody'), input = $('#schoolInput'), hint = $('#schoolHint');
  if (!body) return;
  if (SCHOOL.gid !== state.gid) {
    schoolReset();
    if (input) input.value = '';
    state.school = '';
  }
  if (COMBO.school) COMBO.school.refresh();    // v25 — 학교 명단이 채워지면 후보 목록도 새로
  // v25 — 시합 전·진행 중에는 '메달 예측', 대회가 끝났으면 '최종 성적'
  const titleEl = $('#schoolTitle');
  if (titleEl) {
    const done = tournamentFinished();
    titleEl.textContent = done ? '🏆 우리 팀 최종 성적' : '🏅 우리 팀 메달 예측';
  }
  const q = String(state.school || '').trim();
  if (hint) hint.textContent = SCHOOL.loaded
    ? `이 대회 ${SCHOOL.teams.length}개 학교·팀` : '이 대회 전 종별·전 체급';
  if (!SCHOOL.loaded) {
    body.innerHTML = SCHOOL.loading
      ? '<p class="school-note">이 대회 전 종별·전 체급 명단을 불러오는 중…</p>'
      : '<p class="school-note">학교·팀 이름을 넣으면 이 대회 <b>전 종별·전 체급</b>에서 그 소속 선수 전원의 상태·다음 상대·4강확률을 모아 보여 드립니다.</p>';
    return;
  }
  const clearBtn = $('#schoolClear');
  if (clearBtn) clearBtn.classList.toggle('hidden', !q);
  if (!q) {
    const players = SCHOOL.levels.reduce((s, e) => s + (supportCandidates(e.level).length), 0);
    body.innerHTML = `<p class="school-note">이 대회 참가 학교·팀 <b>${SCHOOL.teams.length}</b>곳 · 선수 <b>${players}</b>명. 학교·팀 이름을 넣어 보세요.</p>`;
    return;
  }
  const hit = SCHOOL.teams.filter((t) => {
    const bare = t.name.replace(/학교$/, '');
    const qb = q.replace(/학교$/, '');
    return t.name.includes(q) || (qb && bare.includes(qb));
  });
  if (!hit.length) {
    body.innerHTML = `<p class="school-note">‘${esc(q)}’ 학교·팀이 이 대회 명단에 없습니다. 이름을 다시 확인해 주세요.</p>`;
    return;
  }
  const names = new Set(hit.map((t) => t.name));
  const levels = SCHOOL.levels.filter((e) =>
    supportCandidates(e.level).some((cd) => names.has((cd.team || '').trim())));
  if (!levels.length) {
    body.innerHTML = `<p class="school-note">‘${esc(q)}’ 선수가 이 대회 대진표에 아직 없습니다.</p>`;
    return;
  }
  // 예상 승률은 선수 상세(전적·기술·맞대결)가 있어야 정확하다 — 대진표와 같은 계산식을 쓰려면
  // 그 학교가 나가는 체급의 선수 상세를 먼저 받아 둔다(처음 한 번만).
  const key = hit.map((t) => t.name).join('|');
  if (SCHOOL.rowsKey !== key) {
    SCHOOL.rowsKey = key;
    SCHOOL.rowsReady = false;
    const token = (SCHOOL.token = (SCHOOL.token || 0) + 1);
    body.innerHTML = `<p class="school-note">‘${esc(q)}’ 선수들의 대진·예상 승률을 계산하는 중…</p>`;
    Promise.all(levels.map((e) => preloadLevelDetails(e.level)))
      .then(() => {
        if (token !== SCHOOL.token) return;
        SCHOOL.rowsReady = true;
        renderSchoolRows(names);
      })
      .catch(() => {
        if (token !== SCHOOL.token) return;
        SCHOOL.rowsReady = true;
        renderSchoolRows(names);
      });
    return;
  }
  if (!SCHOOL.rowsReady) return;      // 상세를 받는 중 — 끝나면 renderSchoolRows가 그린다
  renderSchoolRows(names);
}

/** 학교 선수 줄 그리기 — 상세가 다 도착한 뒤 schoolStatus(supportPath/predictPA)로 계산한다
    v25 — 각 줄에 그 선수의 4강(메달권) 진출 확률도 같이 — 시합 전 기준, 이미 4강 확정이면 100% */
function renderSchoolRows(names) {
  const body = $('#schoolBody');
  if (!body) return;
  const rows = [];
  const asOf = asOfFor(state.gid);
  SCHOOL.levels.forEach((e) => {
    const mine = supportCandidates(e.level)
      .filter((cd) => names.has((cd.team || '').trim()))
      .sort((a, b) => ((a.num || 9999) - (b.num || 9999)) || String(a.name).localeCompare(String(b.name)));
    if (!mine.length) return;
    let semi = null;
    try { semi = semiReachProbs(e.level, { asOf, pre: true }); } catch (err) { semi = null; }
    mine.forEach((cd) => {
      const key = String(cd.idx);
      const secured = semiSecured(e.level, cd.idx);
      const p = semi && semi.has(key) ? semi.get(key) : null;
      const pct = secured ? 100 : (p == null ? null : Math.round(p * 100));
      // 아주 낮아도 0으로 잘리면 '아예 불가능'처럼 보인다 — 1% 미만으로 표기
      const semiTxt = pct == null ? null : (pct === 0 && p > 0 ? '1% 미만' : `${pct}%`);
      rows.push({ e, cd, st: schoolStatus(e.level, cd.idx), semiTxt, semiFull: pct === 100 });
    });
  });
  if (!rows.length) {
    body.innerHTML = '<p class="school-note">이 대회 대진표에서 해당 학교 선수를 찾지 못했습니다.</p>';
    return;
  }
  const sum = { gold: 0, silver: 0, bronze: 0, live: 0, out: 0, wait: 0 };
  rows.forEach((r) => { sum[r.st.cls] = (sum[r.st.cls] || 0) + 1; });
  body.innerHTML = '';
  const bits = [];
  if (sum.gold) bits.push(`🏆${sum.gold}`);
  if (sum.silver) bits.push(`🥈${sum.silver}`);
  if (sum.bronze) bits.push(`🥉${sum.bronze}`);
  if (sum.live) bits.push(`진행 ${sum.live}`);
  if (sum.out) bits.push(`탈락 ${sum.out}`);
  const schoolNames = SCHOOL.teams.filter((t) => names.has(t.name)).map((t) => t.name);
  body.appendChild(el('div', 'school-sum',
    `<div class="school-sum-a"><b>${esc(schoolNames.join(' · '))}</b> · 출전 <b>${rows.length}</b>명</div>` +
    (bits.length ? `<div class="school-sum-b">${esc(bits.join(' · '))}</div>` : '')));
  let curDiv = '';
  rows.forEach(({ e, cd, st, semiTxt, semiFull }) => {
    if (e.divName !== curDiv) {
      curDiv = e.divName;
      body.appendChild(el('div', 'school-div', esc(curDiv)));
    }
    const b = el('button', 'school-row');
    b.type = 'button';
    b.innerHTML = `<span class="sl-lv">${esc(e.level.levelName)}</span>` +
      `<span class="sl-mid"><span class="sl-nm">${esc(cd.name)}${dhBadgeHTML(cd.idx)}</span>` +
      `<span class="sl-sub">${esc(st.next || '상대 미정')}</span>` +
      (semiTxt != null ? `<span class="sl-semi">4강확률 <b class="${semiFull ? 'full' : ''}">${semiTxt}</b></span>` : '') +
      '</span>' +
      `<span class="sl-state ${st.cls}">${esc(st.txt)}</span>`;
    b.title = `${cd.name} · ${e.divName} ${e.level.levelName} — 눌러서 이 체급 대진표·필승 서포트로`;
    b.onclick = () => openSchoolPlayer(e.divCode, e.level.levelCode, cd.idx);
    body.appendChild(b);
  });
  body.appendChild(el('p', 'school-foot',
    '상태·승률은 이 대회 전적 기준입니다. 4강확률은 8강(준준결승)을 이겨 4강(메달권)에 올라갈 모델 예측이고, ' +
    '이미 4강 자리를 확보한 선수는 100%로 표시합니다. 줄을 누르면 그 체급 대진표와 필승 서포트로 이동합니다.'));
}

function openSchoolPlayer(divCode, levelCode, idx) {
  const t = DATA.tIndex[state.gid];
  if (!t) return;
  const di = t.divisions.findIndex((d) => d.code === divCode);
  saveCurrentEntry();
  if (di >= 0) state.divisionIdx = di;
  state.levelCode = levelCode;
  state.supportIdx = String(idx);
  const tsel = $('#selTournament');
  if (tsel) tsel.value = state.gid;
  fillDivisions();
  state.supportIdx = String(idx);       // fillLevels→drawBracket→renderSupport이 선택을 유지한다
  drawBracket();
  pushHistory({ by: 0 });
  bracketDrawPromise.then(() => {
    renderSupportBody();
    const card = $('#supportCard');
    if (card) window.scrollTo({ top: card.getBoundingClientRect().top + window.scrollY - 96, behavior: 'smooth' });
  });
}

/** 예상 메달 — 대진표와 같은 트리에서 뽑아 상단 예상 메달과 하단 4강·결승이 어긋나지 않게 한다.
    · 진행 중·경기 전 체급: 대진표와 똑같이 이미 치른 결과(부전 포함)는 그대로 따르고 남은 경기만 예측
    · 이미 끝난 체급: 결과를 무시한 '대회 전 순수 예측'을 따로 보여 준다(확정 메달과 적중 대조용)
    · opts.forcePre: 끝났든 진행 중이든 상관없이 '대회 전 순수 예측'을 강제한다(v19 ① 시합 전 예상)
    · 대회 전 기준(as-of)이 있으면 그 대회 이전 기록만으로 계산한다 */
function modelMedals(level, asOf, opts) {
  const R = level.rounds;
  const forcePre = !!(opts && opts.forcePre);
  const preOnly = forcePre || !!(level.completed && !levelUnfinished(level) && !levelUpcoming(level));
  const slots = buildTree(level, preOnly ? { ignoreActual: true, asOf: asOf } : { asOf: asOf });
  const final = slots[R - 1] && slots[R - 1][0];
  const g = final && final.winner;
  const sv = final && final.winner ? (final.winner === final.left ? final.right : final.left) : null;
  const semis = R >= 2 ? (slots[R - 2] || []) : [];
  const br = semis.map((s) => (s.winner ? (s.winner === s.left ? s.right : s.left) : null)).filter(Boolean);
  return {
    gold: g ? { idx: g, name: pName(g) } : null,
    silver: sv ? { idx: sv, name: pName(sv) } : null,
    bronze: br.map((b) => ({ idx: b, name: pName(b) })),
    preOnly: preOnly,
  };
}

/** 대진표의 '불참자' 같은 자리표시자는 메달리스트로 쓰지 않는다 */
function isNoShow(name) {
  return /^불참|^미출전|^미정$/.test(String(name || '').trim());
}

/** 자리표시자(불참자·미출전·미정)가 한쪽이라도 낀 경기는 실제 경기가 아니다 */
function matchHasPlaceholder(m) {
  return !!(m && ((m.left && isNoShow(m.left.name)) || (m.right && isNoShow(m.right.name))));
}

/** 실제로 치른 경기인가 — 자동 진출(부전) 행·자리표시자 경기는 제외.
    v22 — 양쪽 다 실제 선수인데 상대 기권으로 '승(부전)'이 난 경기는 실제 경기다(승자 진출·패자 탈락).
    자동 진출은 수집 단계에서 bye로 표시되므로 method 문구로 다시 걸러내지 않는다. */
function isRealMatch(m) {
  return !!(m && m.winner && !m.bye && !matchHasPlaceholder(m));
}

/** 오늘(한국) 날짜 YYYY-MM-DD */
function todayStr() {
  const d = new Date(Date.now() + 9 * 3600 * 1000);
  return d.toISOString().slice(0, 10);
}

/** 대회가 완전히 끝났는가 — 마지막 경기일이 지났거나, 이 대회 전 체급 경기가 모두 끝났으면 true
    v25 — 우리 팀 섹션 제목을 '메달 예측'(시합 전·진행 중) ↔ '최종 성적'(대회 종료)으로 바꾼다 */
function tournamentFinished(gid) {
  const g = gid || state.gid;
  const t = DATA.tIndex[g];
  if (!t) return false;
  const day = String(t.lastGameDay || '').slice(0, 10);
  const today = todayStr();
  if (/^\d{4}-\d{2}-\d{2}$/.test(day) && day < today) return true;
  if (!SCHOOL.loaded || SCHOOL.gid !== g || !SCHOOL.levels.length) return false;
  // 마지막 날이 오늘인 대회 — 남은 경기가 하나도 없으면 끝난 것으로 본다
  return SCHOOL.levels.every((e) => {
    const lv = e.level;
    if (!lv) return true;
    if (levelUnfinished(lv)) return false;
    const d = String(lv.day || lv.drawDay || '').slice(0, 10);
    if (/^\d{4}-\d{2}-\d{2}$/.test(d) && d > today) return false;
    return true;
  });
}

/** 체급 경기일이 아직 오지 않았는가 — 대진만 편성된 상태 */
function levelUpcoming(level) {
  const day = String(level.day || level.drawDay || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return false;
  return day > todayStr();
}

/** 아직 치르지 않은 본경기가 남아 있는가(부전·자동 진출 제외) */
function levelUnfinished(level) {
  return !!(level && (level.matches || []).some((m) => !m.bye && !m.winner));
}

/** 확정 메달 — 실제 완료된 경기 결과만. 금·은=결승 승·패, 동=4강(준결승) 패자 2명 */
function actualMedals(level) {
  const R = level.rounds;
  const out = { gold: null, silver: null, bronze: [], decided: 0 };
  const matches = level.matches || [];
  // 같은 라운드·슬롯에 기록이 여러 건이면(전산망이 경기 전 자리표시자를 먼저 넣어 둔 경우)
  // 실제로 치른 경기(양쪽 실제 선수·자동 진출 아님)를 결승으로 본다.
  //  · 같은 결승 슬롯에 '승(부전)' 기록과 실제로 치른 결승(한판·기권…)이 함께 있으면 치른 결승을 고른다
  const finals = matches.filter((m) => m.round === R && !m.bye && m.winner);
  const final = finals.find((m) => isRealMatch(m) && !/부전/.test(String(m.method || '')))
    || finals.find(isRealMatch)
    || finals.find((m) => !matchHasPlaceholder(m))
    || finals[0] || null;
  const upcoming = levelUpcoming(level);
  const unfinished = levelUnfinished(level);
  const realFinal = isRealMatch(final);
  if (final) {
    const w = final.winner === 'L' ? final.left : final.right;
    const l = final.winner === 'L' ? final.right : final.left;
    const wOk = !!(w && (w.idx || w.name) && !isNoShow(w.name));
    // 실제 두 선수가 치른 결승이거나, 경기일이 지났고 미진행 경기가 없으며 실제 경기가 있는 체급에서만 확정
    const goldOk = wOk && (realFinal || (!upcoming && !unfinished && matches.some(isRealMatch)));
    if (goldOk) { out.gold = { idx: w.idx, name: w.name }; out.decided += 1; }
    if (goldOk && realFinal && l && (l.idx || l.name) && !isNoShow(l.name)) {
      out.silver = { idx: l.idx, name: l.name }; out.decided += 1;
    }
  }
  if (R >= 2) {
    const taken = new Set([out.gold && out.gold.idx, out.silver && out.silver.idx]
      .filter(Boolean).map(String));
    matches
      .filter((m) => m.round === R - 1 && !m.bye && m.winner && (isRealMatch(m) || (!upcoming && !unfinished)))
      .sort((a, b) => a.matchIndex - b.matchIndex)
      .slice(0, 2)
      .forEach((m) => {
        const l = m.winner === 'L' ? m.right : m.left;
        if (!l || !(l.idx || l.name) || isNoShow(l.name) || taken.has(String(l.idx))) return;
        out.bronze.push({ idx: l.idx, name: l.name });
        taken.add(String(l.idx));
        out.decided += 1;
      });
  }
  return out;
}

/** 예상 vs 확정 같은 선수인가 (PlayerIDX 우선, 없으면 이름) */
function samePerson(a, b) {
  if (!a || !b) return false;
  if (a.idx && b.idx) return String(a.idx) === String(b.idx);
  return !!(a.name && b.name && a.name === b.name);
}

/** 체급 경기가 완전히 끝났는가 — 금메달이 확정됐거나 실제 경기가 모두 끝난 상태.
    v19 ② 진행 중 실시간 예상 섹션을 감출지 판단하는 기준 */
function levelFinished(level, act) {
  const a = act || actualMedals(level);
  if (a.gold) return true;
  // 결승 상대가 자리표시자(불참)라 금메달이 '확정'으로 잡히지 않아도
  // 결승 승자가 있고 미진행 경기·예정일이 남아 있지 않으면 끝난 체급이다
  const finals = (level.matches || []).filter((m) => m.round === level.rounds && !m.bye && m.winner);
  return !!(finals.length && !levelUnfinished(level) && !levelUpcoming(level));
}

/** 3단 메달리스트 (v19)
    · ① 시합 전 예상: 실제 결과를 무시한 '대회 전 순수 예측'
    · ② 진행 중 실시간 예상: 이미 치른 결과는 따르고 남은 대진만 예측 — 끝난 체급에서는 숨긴다
    · ③ 종료 후 확정: 실제 경기 결과 + ① 시합 전 예상 대비 적중 배지 */
function renderMedals(level) {
  const rowPre = $('#medalRowPre');
  const rowLive = $('#medalRowLive');
  const arow = $('#medalRowActual');
  if (!rowPre || !rowLive || !arow) return;
  rowPre.innerHTML = '';
  rowLive.innerHTML = '';
  arow.innerHTML = '';
  const asOf = asOfFor(state.gid);
  const pre = modelMedals(level, asOf, { forcePre: true });
  const act = actualMedals(level);

  const chip = (icon, label, person, state) => {
    const c = el('div', 'medal-chip' + (state === 'pending' ? ' pending' : ''));
    const known = person && (pName(person.idx) || person.name);
    const nm = known && !isNoShow(known) ? known : (person ? '—' : '경기 전');
    const tm = person && person.idx ? (pTeam(person.idx) || '') : (state === 'pending' ? '' : label);
    c.innerHTML = `<div class="m">${icon}</div><div class="nm">${esc(nm)}</div>` +
      `<div class="tm">${esc(tm)}</div>` +
      (state === 'hit' ? '<span class="hit">적중</span>' : '') +
      (state === 'miss' ? '<span class="miss">빗나감</span>' : '');
    return c;
  };

  const paint = (row, m, st) => {
    row.appendChild(chip('🥇', '금', m.gold, st && st.gold));
    row.appendChild(chip('🥈', '은', m.silver, st && st.silver));
    row.appendChild(chip('🥉', '동', m.bronze[0], st && st.bronze && st.bronze[0]));
    row.appendChild(chip('🥉', '동', m.bronze[1], st && st.bronze && st.bronze[1]));
  };

  // ① 시합 전 예상 — 대회 전 기록만으로 계산한 순수 예측
  paint(rowPre, pre);
  const preBasis = $('#medalPreBasis');
  if (preBasis) preBasis.textContent = '대회 전 순수 예측'
    + (asOf ? ` · ${dateLabel(asOf.sdate)} 이전 기록 기준` : '');

  // ② 진행 중 실시간 예상 — 끝난 체급에서는 섹션 자체를 감춘다
  const finished = levelFinished(level, act);
  const secLive = $('#medalSecLive');
  if (secLive) secLive.classList.toggle('hidden', finished);
  if (!finished) {
    paint(rowLive, modelMedals(level, asOf));
    const started = (level.matches || []).some((m) => m.winner && !m.bye && !matchHasPlaceholder(m));
    const liveBasis = $('#medalLiveBasis');
    if (liveBasis) {
      liveBasis.textContent = started
        ? '실제 경기 결과 반영 · 남은 대진 실시간 예측'
        : '경기 시작 전 · 시합 전 예상과 동일';
    }
  }

  // ③ 종료 후 확정 — ① 시합 전 예상과 대조해 적중 배지
  let hits = 0;
  if (!act.decided) {
    arow.innerHTML = '<p class="none-txt">아직 확정된 메달이 없습니다 (경기 전·진행 중)</p>';
  } else {
    const stateOf = (p, a) => {
      if (!a) return 'pending';
      return samePerson(p, a) ? 'hit' : 'miss';
    };
    const g = stateOf(pre.gold, act.gold);
    const s = stateOf(pre.silver, act.silver);
    const b1 = stateOf(pre.bronze[0], act.bronze[0]);
    const b2 = stateOf(pre.bronze[1], act.bronze[1]);
    [g, s, b1, b2].forEach((x) => { if (x === 'hit') hits += 1; });
    // 결선은 치렀는데 상대가 불참(자리표시자)이면 '경기 전'이 아니라 '—'
    const finalPlayed = (level.matches || []).some((m) => m.round === level.rounds && !m.bye && m.winner);
    paint(arow, { gold: act.gold, silver: act.silver || (finalPlayed ? { name: '—' } : null), bronze: act.bronze },
      { gold: g, silver: s, bronze: [b1, b2] });
  }
  const actBasis = $('#medalActualBasis');
  if (actBasis) actBasis.textContent = act.decided
    ? `실제 결과 · ${act.decided}/4 확정 · 시합 전 예상 적중 ${hits}`
    : '실제 경기 결과';
}

/* ---------------------------------------------------------------- player DB */
function divisionFilters() {
  const seen = {};
  DATA.tournaments.forEach((t) => (t.divisions || []).forEach((dv) => {
    if (dv.code && !seen[dv.code]) seen[dv.code] = dv.name;
  }));
  // 주요 종별을 앞에 두고, 나머지(학년별·생활체육 등)는 코드 순
  const main = ['21001', '21002', '31001', '31002', '11001', '11002', '41001', '41002', '51001', '51002'];
  return Object.entries(seen).sort((a, b) => {
    const ia = main.indexOf(a[0]), ib = main.indexOf(b[0]);
    if (ia !== ib) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    return a[0].localeCompare(b[0]);
  });
}

function renderDb() {
  const filters = $('#dbFilters');
  if (!filters.dataset.ready) {
    const opts = [['all', '전체'], ...divisionFilters(), ['memo', '내 메모']];
    opts.forEach(([k, label]) => {
      const c = el('button', 'chip' + (state.dbFilter === k ? ' on' : ''), label);
      c.dataset.k = k;
      c.onclick = () => {
        state.dbFilter = k;
        state.dbLevel = 'all';
        $$('#dbFilters .chip').forEach((x) => x.classList.toggle('on', x.dataset.k === k));
        renderDbLevels();
        renderDbList();
      };
      filters.appendChild(c);
    });
    filters.dataset.ready = '1';
  }
  renderDbLevels();
  renderDbList();
}

/** 종별 코드 → 이름 */
function divisionName(code) {
  for (const t of DATA.tournaments) {
    const dv = (t.divisions || []).find((d) => d.code === code);
    if (dv) return dv.name;
  }
  return '';
}

/** 체급 정렬용 숫자 (-45kg → 45, +90kg → 1090) */
function levelOrder(lv) {
  const m = /^([+-]?)(\d+)/.exec(lv || '');
  if (!m) return 9999;
  return (m[1] === '+' ? 1000 : 0) + parseInt(m[2], 10);
}

/* 대한유도회 공인 엘리트 정규 체급 — 생활체육·시·도 대회에서 임의로 생긴 비공인 체급은
   체급 칩과 랭킹에서 제외한다. (학년별 종별은 같은 연령대의 정규 체급을 적용) */
const ELITE_LEVELS = {
  '21001': ['-45kg', '-48kg', '-51kg', '-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '+90kg'],
  '21002': ['-42kg', '-45kg', '-48kg', '-52kg', '-57kg', '-63kg', '-70kg', '+70kg'],
  '31001': ['-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '-100kg', '+100kg'],
  '31002': ['-48kg', '-52kg', '-57kg', '-63kg', '-70kg', '-78kg', '+78kg'],
  '11001': ['-32kg', '-36kg', '-42kg', '-48kg', '-54kg', '-60kg', '-66kg', '+66kg'],
  '11002': ['-32kg', '-36kg', '-42kg', '-48kg', '-54kg', '+54kg'],
  '41001': ['-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '-100kg', '+100kg'],
  '51001': ['-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '-100kg', '+100kg'],
  '51003': ['-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '-100kg', '+100kg'],
  '41002': ['-48kg', '-52kg', '-57kg', '-63kg', '-70kg', '-78kg', '+78kg'],
  '51002': ['-48kg', '-52kg', '-57kg', '-63kg', '-70kg', '-78kg', '+78kg'],
  '51004': ['-48kg', '-52kg', '-57kg', '-63kg', '-70kg', '-78kg', '+78kg'],
  // 학년별 종별
  '21011': ['-45kg', '-48kg', '-51kg', '-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '+90kg'],
  '21012': ['-45kg', '-48kg', '-51kg', '-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '+90kg'],
  '21013': ['-45kg', '-48kg', '-51kg', '-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '+90kg'],
  '21014': ['-45kg', '-48kg', '-51kg', '-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '+90kg'],
  '31011': ['-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '-100kg', '+100kg'],
  '31012': ['-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '-100kg', '+100kg'],
  '31013': ['-55kg', '-60kg', '-66kg', '-73kg', '-81kg', '-90kg', '-100kg', '+100kg'],
  '11015': ['-32kg', '-36kg', '-42kg', '-48kg', '-54kg', '-60kg', '-66kg', '+66kg'],
  '11016': ['-32kg', '-36kg', '-42kg', '-48kg', '-54kg', '+54kg'],
};

/** 종별의 공인 체급 목록 (모르는 종별·생활체육부는 null → 제한 없음) */
function eliteLevelList(code) {
  return ELITE_LEVELS[code] || null;
}


/** lvst 키("종별코드|체급") 분해 — 예: '21001|-48kg' → ['21001', '-48kg'] */
function splitLvKey(key) {
  const s = String(key || '');
  const i = s.indexOf('|');
  return i < 0 ? ['', s] : [s.slice(0, i), s.slice(i + 1)];
}
/** 그 종별(코드)의 시즌 엘리트 기록이 있는가 — 종별은 절대 섞지 않는다 */
function inDivision(p, code) {
  if (!p || !p.lvst) return false;
  return Object.keys(p.lvst).some((k) => splitLvKey(k)[0] === String(code));
}
/** 그 종별·체급의 시즌 기록 키 */
const lvKeyOf = (code, lv) => `${code}|${lv}`;

/** 스포츠다이어리 공식 입상 랭킹 — {season, rows} 또는 null.
    전산망 종별(예: 21001 남자중학부) 안에서 이미 학교급이 갈려 있어 초등부가 섞이지 않는다. */
function officialRanking(code, lv) {
  const r = DATA.rankings;
  const d = r && r.divisions && r.divisions[code];
  const l = d && d.levels && d.levels[lv];
  if (!l || !(l.rows || []).length) return null;
  return { season: r.season, sdate: r.sdate, edate: r.edate, rows: l.rows };
}

/** 선택한 종별에 실제로 선수가 있는 체급 목록 (eliteOnly: 생활체육 전적만 있는 선수 제외,
    공인 정규 체급만) */
function levelsOfDivision(code, eliteOnly) {
  const cnt = {};
  const allowed = eliteLevelList(code);
  Object.keys(DATA.players).forEach((i) => {
    const p = DATA.players[i];
    if (!p || !p.n) return;
    if (eliteOnly && !isElitePlayer(p)) return;
    if (eliteOnly) {
      // 시즌(2026) 엘리트 기록이 있는 '그 종별' 체급마다 센다 — 한 선수가 여러 체급에 오를 수 있다
      Object.keys(p.lvst || {}).forEach((key) => {
        const [c, lv] = splitLvKey(key);
        if (c !== String(code)) return;
        if (allowed && !allowed.includes(lv)) return;
        cnt[lv] = (cnt[lv] || 0) + 1;
      });
      return;
    }
    if (!p.tg || p.tg !== code) return;
    if (!p.lv) return;
    if (allowed && !allowed.includes(p.lv)) return;   // 비공인 체급(-52kg 남중 등) 제외
    cnt[p.lv] = (cnt[p.lv] || 0) + 1;
  });
  // 공식 랭킹에만 있는 체급도 칩으로 보여 준다(우리 DB에 상세가 없는 선수만 있는 체급 포함)
  if (eliteOnly) {
    const off = DATA.rankings && DATA.rankings.divisions && DATA.rankings.divisions[code];
    Object.keys((off && off.levels) || {}).forEach((lv) => {
      const n = ((off.levels[lv] || {}).rows || []).length;
      if (!n) return;
      if (allowed && !allowed.includes(lv)) return;
      cnt[lv] = n;                       // 체급 칩 숫자는 공식 랭킹 인원을 보여 준다
    });
  }
  return Object.keys(cnt)
    .sort((a, b) => levelOrder(a) - levelOrder(b) || a.localeCompare(b))
    .map((lv) => [lv, cnt[lv]]);
}

/** 생활체육부 종별인가 — 이 종별만 자체 랭킹을 그대로 보여 준다 */
function isRecreationalDivision(code) {
  return /생활체육/.test(divisionName(code) || '');
}

/** 엘리트 선수인가 — 당해 시즌 전국 엘리트 출전 기록이 없으면(el=0) 랭킹 후보에서 빠진다.
    (el 필드가 없는 예전 players.json은 전원 포함으로 처리) */
function isElitePlayer(p) {
  return !!p && p.el !== 0;
}

/** 공인 정규 체급 선수인가 — 생활체육·시·도 대회에서 생긴 비공인 체급(-52kg 남중 등)은 랭킹에서 빠진다 */
function isOfficialLevelPlayer(p) {
  if (!p) return false;
  const keys = p.lvst ? Object.keys(p.lvst) : [];
  if (!keys.length) {
    const allowed = eliteLevelList(p.tg);
    return !allowed || allowed.includes(p.lv);
  }
  return keys.some((k) => {
    const [c, lv] = splitLvKey(k);
    const allowed = eliteLevelList(c);
    return !allowed || allowed.includes(lv);
  });
}

/** 체급 선택 칩 — 종별을 고를 때만 보인다(전체 종별은 통합 랭킹) */
function renderDbLevels() {
  const bar = $('#dbLevels');
  if (!bar) return;
  const isDiv = state.dbFilter !== 'all' && state.dbFilter !== 'memo';
  bar.innerHTML = '';
  if (!isDiv) { bar.classList.add('hidden'); state.dbLevel = 'all'; return; }
  bar.classList.remove('hidden');
  const eliteOnly = !isRecreationalDivision(state.dbFilter);
  const lvls = levelsOfDivision(state.dbFilter, eliteOnly);
  const total = lvls.reduce((s, [, n]) => s + n, 0);
  if (!lvls.some(([lv]) => lv === state.dbLevel)) state.dbLevel = 'all';
  const opts = [['all', `전체 체급 ${total}`], ...lvls.map(([lv, n]) => [lv, `${lv} ${n}`])];
  opts.forEach(([k, label]) => {
    const c = el('button', 'chip lv' + (state.dbLevel === k ? ' on' : ''), label);
    c.dataset.k = k;
    c.onclick = () => {
      state.dbLevel = k;
      $$('#dbLevels .chip').forEach((x) => x.classList.toggle('on', x.dataset.k === k));
      renderDbList();
    };
    bar.appendChild(c);
  });
}

/** 랭킹 점수 — 수집기가 넣어 둔 rk(전국 엘리트 입상·보정 승률·경기량).
    없으면(실시간으로 새로 들어온 선수 등) 보정 승률·경기량으로만 매긴다. */
function fallbackRank(p) {
  const games = ((p && p.w) || 0) + ((p && p.l) || 0);
  const vol = 1 - Math.exp(-games / 14);
  const sample = 0.5 + 0.5 * Math.min(1, games / 6);
  return Math.round(100 * (0.42 * smoothedRate(p) + 0.18 * vol) * sample * 10) / 10;
}
const rankScoreOf = (p) => (p && p.rk != null ? p.rk : fallbackRank(p));
/** 통산(참고용) 점수 — 생활체육부 종별 랭킹에 쓴다 */
const allScoreOf = (p) => (p && p.rka != null ? p.rka : rankScoreOf(p));
const gamesOf = (p) => ((p && p.w) || 0) + ((p && p.l) || 0);
const byRank = (x, y) => rankScoreOf(DATA.players[y]) - rankScoreOf(DATA.players[x])
  || (((DATA.players[y].sw || 0) + (DATA.players[y].sl || 0)) - ((DATA.players[x].sw || 0) + (DATA.players[x].sl || 0)))
  || gamesOf(DATA.players[y]) - gamesOf(DATA.players[x])
  || String(DATA.players[x].n || '').localeCompare(String(DATA.players[y].n || ''));
const byRankAll = (x, y) => allScoreOf(DATA.players[y]) - allScoreOf(DATA.players[x])
  || gamesOf(DATA.players[y]) - gamesOf(DATA.players[x])
  || String(DATA.players[x].n || '').localeCompare(String(DATA.players[y].n || ''));
/** 랭킹 기준 시즌 연도 (2026) */
const seasonYear = () => (DATA.meta && DATA.meta.season) || 2026;

function memoOf(idx) {
  try { return JSON.parse(localStorage.getItem('judo.memo.' + idx) || 'null'); } catch (e) { return null; }
}
function saveMemo(idx, obj) { localStorage.setItem('judo.memo.' + idx, JSON.stringify(obj)); }

/** 스포츠다이어리 공식 입상 랭킹(종별·체급) — 순위·금은동 메달과 우리 DB 시즌 전적을 함께 보여 준다.
    공동 순위(1,2,3,4,4,6…)는 전산망 그대로다. */
function renderOfficialRanking(code, lv, off) {
  const list = $('#dbList');
  const head = el('div', 'db-rank-head');
  head.innerHTML = `<b>${esc(String(off.season))} 공식 입상 랭킹</b> ${off.rows.length}명`
    + ` <span class="hint">${esc(divisionName(code) || code)} · ${esc(lv)} · 스포츠다이어리 전산망</span>`;
  list.appendChild(head);
  off.rows.forEach((row) => {
    const p = DATA.players[row.i];
    const rk = row.r;
    const rankHtml = `<div class="rank${rk <= 3 ? ' r' + rk : ''}">`
      + `${rk <= 3 ? ['🥇', '🥈', '🥉'][rk - 1] : rk}</div>`;
    const lvRow = p && p.lvst ? p.lvst[lvKeyOf(code, lv)] : null;
    const recLine = lvRow ? `${lvRow.w}승${lvRow.l}패` : (p ? '시즌 전적 없음' : '수집 기록 없음');
    const r = el('div', 'p-row');
    r.innerHTML = `${rankHtml}<div class="ava">${esc((row.n || '?').slice(0, 1))}</div>
      <div class="info"><div class="n">${esc(row.n)}</div>
      <div class="m">${esc([row.t, lv].filter(Boolean).join(' · '))}</div></div>
      <div class="rec"><div class="r">🥇${row.g} 🥈${row.s} 🥉${row.b}</div>
      <div class="s">${esc(recLine)}</div></div>`;
    if (p) r.onclick = () => openPlayer(row.i);
    list.appendChild(r);
  });
  list.appendChild(el('p', 'db-src-note',
    `스포츠다이어리 공식 입상 랭킹(${off.season} 시즌) — 금·은·동 메달 합산 순위, 공동 순위 그대로. `
    + `오른쪽 우리 DB 전적은 이 종별·체급의 ${off.season} 시즌 엘리트 경기만 셉니다.`));
}

function renderDbList() {
  const list = $('#dbList');
  $('#dbDetail').classList.add('hidden');
  list.classList.remove('hidden');
  list.innerHTML = '';
  let ids = [];
  let ranked = false;
  const q = state.dbQuery.trim().toLowerCase();
  const isDiv = state.dbFilter !== 'all' && state.dbFilter !== 'memo';
  const lvSel = isDiv ? state.dbLevel : 'all';
  const eliteOnly = state.dbFilter === 'all' || !isRecreationalDivision(state.dbFilter);
  // 종별+체급을 고르면 스포츠다이어리 공식 입상 랭킹을 1순위로 그대로 보여 준다.
  if (!q && isDiv && lvSel !== 'all' && eliteOnly) {
    const off = officialRanking(state.dbFilter, lvSel);
    if (off) { renderOfficialRanking(state.dbFilter, lvSel, off); return; }
  }
  if (state.dbFilter === 'memo') {
    ids = Object.keys(localStorage)
      .filter((k) => k.startsWith('judo.memo.'))
      .map((k) => k.slice(10))
      .filter((i) => DATA.players[i]);
  } else if (q) {
    // 검색은 Top 20 제한 없이 전체 DB에서 찾는다(종별·체급 필터는 무시).
    // 생활체육 선수도 검색은 되지만, 엘리트 선수를 먼저 보여 준다.
    ids = Object.keys(DATA.players).filter((i) => {
      const p = DATA.players[i];
      if (!p || !p.n) return false;
      return (p.n + ' ' + (p.t || '') + ' ' + (p.lv || '')).toLowerCase().includes(q);
    });
    ids.sort((a, b) => (Number(isElitePlayer(DATA.players[b])) - Number(isElitePlayer(DATA.players[a]))) || byRank(a, b));
    ids = ids.slice(0, 300);
  } else {
    ids = Object.keys(DATA.players).filter((i) => {
      const p = DATA.players[i];
      if (!p || !p.n) return false;
      if (isDiv) {
        // 종별 소속은 프로필(tg)이 아니라 그 시즌에 실제로 뛴 종별 기록(lvst)으로 정한다.
        // 그래야 초등부 기록이 중학부 목록으로 넘어오지 않는다.
        if (eliteOnly) {
          if (!inDivision(p, state.dbFilter)) return false;
        } else if (p.tg !== state.dbFilter) return false;
      }
      if (isDiv && lvSel !== 'all') {
        if (eliteOnly) {
          // 그 종별·체급에서 이번 시즌 엘리트 경기를 뛴 선수만(종별+체급별 독립 랭킹)
          if (!(p.lvst && p.lvst[lvKeyOf(state.dbFilter, lvSel)])) return false;
        } else if (p.lv !== lvSel) return false;
      }
      // 당해 시즌 엘리트 출전 기록이 없는 선수·비공인 체급 선수는 랭킹에서 제외(생활체육부 종별은 그대로)
      if (eliteOnly && !isElitePlayer(p)) return false;
      if (eliteOnly && !isOfficialLevelPlayer(p)) return false;
      return true;
    });
    const scoreAt = (i) => {
      const p = DATA.players[i];
      if (!eliteOnly) return allScoreOf(p);
      const key = lvSel !== 'all' ? lvKeyOf(state.dbFilter, lvSel) : '';
      return (key && p.lvst && p.lvst[key]) ? p.lvst[key].rk : rankScoreOf(p);
    };
    ids.sort((a, b) => scoreAt(b) - scoreAt(a)
      || ((DATA.players[b].sw || 0) + (DATA.players[b].sl || 0)) - ((DATA.players[a].sw || 0) + (DATA.players[a].sl || 0))
      || String(DATA.players[a].n || '').localeCompare(String(DATA.players[b].n || '')));
    ids = ids.slice(0, 20);        // 랭킹 Top 20
    ranked = ids.length > 0;
  }
  // 목록 머리 — 무엇을 어떤 순서로 보여주는지
  if (state.dbFilter !== 'memo') {
    const head = el('div', 'db-rank-head');
    if (q) {
      head.innerHTML = `검색 결과 <b>${ids.length}</b>명 <span class="hint">전체 DB · 엘리트 우선 · 랭킹점수 순</span>`;
    } else {
      const label = isDiv ? `${divisionName(state.dbFilter) || ''} ${lvSel !== 'all' ? '· ' + lvSel : '· 전체 체급'}` : '전체 종별';
      head.innerHTML = eliteOnly
        ? `<b>${seasonYear()} 시즌 랭킹</b> Top ${ids.length} <span class="hint">${esc(label)} · 전국 엘리트 성적 기준</span>`
        : `랭킹 <b>Top ${ids.length}</b> <span class="hint">${esc(label)} · 통산 입상 + 보정 승률 + 경기량</span>`;
    }
    list.appendChild(head);
  }
  if (!ids.length) {
    list.appendChild(el('p', 'none-txt', state.dbFilter === 'memo'
      ? '저장된 메모가 없습니다. 선수를 열어 잡기·현장 메모를 남겨 보세요.'
      : '조건에 맞는 선수가 없습니다.'));
    return;
  }
  ids.forEach((idx, i) => {
    const p = DATA.players[idx];
    const m = memoOf(idx);
    const row = el('div', 'p-row');
    const rk = i + 1;
    const lvRow = (lvSel !== 'all' && p.lvst && p.lvst[lvKeyOf(state.dbFilter, lvSel)]) ? p.lvst[lvKeyOf(state.dbFilter, lvSel)] : null;
    const rowW = lvRow ? (lvRow.w || 0) : (p.sw || 0);
    const rowL = lvRow ? (lvRow.l || 0) : (p.sl || 0);
    const rowScore = lvRow ? lvRow.rk : (isRecreationalDivision(state.dbFilter) ? allScoreOf(p) : rankScoreOf(p));
    const rankHtml = ranked ? `<div class="rank${rk <= 3 ? ' r' + rk : ''}">${rk <= 3 ? ['🥇', '🥈', '🥉'][rk - 1] : rk}</div>` : '';
    // 종별을 고른 목록에서는 머리말에 종별이 이미 있어 행에서는 생략한다
    const divLabel = isDiv ? '' : (p.sdiv || p.div || '');
    row.innerHTML = `${rankHtml}<div class="ava">${esc((p.n || '?').slice(0, 1))}</div>
      <div class="info"><div class="n">${esc(p.n)} ${m ? '<span style="font-size:10px;color:#f6c445">✎메모</span>' : ''}
      ${m && m.grip ? `<span style="font-size:10px;color:#38bdf8">${m.grip === 'right' ? '우잡기' : '좌잡기'}</span>` : ''}</div>
      <div class="m">${esc([p.t, divLabel, lvSel !== 'all' ? lvSel : (p.slv || p.lv)].filter(Boolean).join(' · '))}${esc(nameHint(p))}</div></div>
      <div class="rec"><div class="r">${ranked ? `${rowW}승${rowL}패` : (p.w == null ? '—' : `${p.w}승${p.l}패`)}</div>
      <div class="s">${ranked ? ((rowW + rowL) ? `승률 ${Math.round(rowW * 100 / (rowW + rowL))}%` : '시즌 전적 없음') + ` · ${rowScore}점`
        : (p.rate != null ? `승률 ${p.rate}%` : '기록 없음')}</div></div>`;
    row.onclick = () => openPlayer(idx);
    list.appendChild(row);
  });
}

async function openPlayer(idx, opts = {}) {
  const box = $('#dbDetail');
  const list = $('#dbList');
  if (!opts.fromPop) {
    saveCurrentEntry();                       // 목록 스크롤 위치를 이전 항목에 저장
    state.modal = { type: 'dbdetail', idx };
    pushHistory({ by: 0 });                   // 상세는 항상 맨 위부터 보여준다
  }
  list.classList.add('hidden');
  box.classList.remove('hidden');
  const p = DATA.players[idx] || {};
  const d = await getDetail(idx);
  const m = memoOf(idx) || { grip: '', note: '' };
  box.innerHTML = '';

  const back = el('button', 'btn sec', '← 목록');
  back.style.width = 'fit-content';
  back.onclick = () => closeDbDetail();
  box.appendChild(back);

  const head = el('div', 'card detail-head');
  head.innerHTML = `<div class="ava">${esc((p.n || '?').slice(0, 1))}</div>
    <div><h2>${esc(p.n)}</h2><p>${esc([p.t, p.sdiv || p.div, p.slv || p.lv].filter(Boolean).join(' · '))}${p.b ? ` · ${p.b}년생` : ''}</p></div>`;
  box.appendChild(head);

  // v27 — 실제 시합 영상(전산망 확인)만 연결. 없으면 아무것도 그리지 않는다.
  const vidHTML = videoListHTML(idx);
  if (vidHTML) box.appendChild(el('div', 'vidwrap', vidHTML));

  const stats = el('div', 'card rec-duo');
  const w = p.w, l = p.l;
  const mp = methodProfile(p);
  const season = seasonYear();
  const sW = p.sw != null ? p.sw : null, sL = p.sl != null ? p.sl : null;
  const sGames = (sW || 0) + (sL || 0);
  const sRate = sGames ? Math.round(sW * 100 / sGames) : null;
  const sMed = medalTally(d && d.med, season);
  const cMed = medalTally(d && d.med, null);
  const medalLine = (t) => `${t.gold ? `🥇${t.gold}` : '🥇0'} ${t.silver ? `🥈${t.silver}` : '🥈0'} ${t.bronze ? `🥉${t.bronze}` : '🥉0'}`;
  stats.innerHTML = `
    <div class="rec-col season">
      <div class="rec-head">${season} 시즌 <span>올해 전적</span></div>
      <div class="rec-big">${sW == null ? '—' : `<b>${sW}</b>승 ${sL}패`}</div>
      <div class="rec-line">${sRate == null ? '시즌 경기 기록 없음' : `승률 <b>${sRate}%</b> · ${sGames}경기`}</div>
      <div class="rec-line">${season} 입상 ${medalLine(sMed)}</div>
    </div>
    <div class="rec-col career">
      <div class="rec-head">통산 <span>2023~ 전산망</span></div>
      <div class="rec-big">${w == null ? '—' : `<b>${w}</b>승 ${l}패`}</div>
      <div class="rec-line">${p.rate == null ? '기록 없음' : `승률 <b>${p.rate}%</b>`} · 한판승 <b>${Math.round(mp.ippon * 100)}%</b></div>
      <div class="rec-line">통산 입상 ${medalLine(cMed)}</div>
    </div>`;
  box.appendChild(stats);

  if (d && d.skills && (d.skills.win.length || d.skills.loss.length)) {
    const sk = el('div', 'card');
    sk.innerHTML = '<h2 class="card-h">기술별 득실점 <span class="hint">iSkillResult</span></h2>';
    // 좌/우 기술 성향 — 비율 바 + 성향 배지
    const lt = lrTendency(d);
    if (lt) {
      const box = el('div', 'lr-detail');
      box.innerHTML = `<div class="lr-top"><span class="lr-cap">좌/우 기술 성향</span>${lrBadge(d)}` +
        `<span class="lr-basis">${lt.useGain ? '던지는 기술' : '실점'} ${lt.basis}회 기준</span></div>` +
        lrBar(d) +
        `<div class="lr-num">득점 좌 ${lt.gl} · 우 ${lt.gr} / 실점 좌 ${lt.ll} · 우 ${lt.rr}</div>`;
      sk.appendChild(box);
    }
    const mk = (rows, cls, total, kind) => {
      const wrap = el('div', 'skill-bars');
      const mx = Math.max(1, ...rows.map((r) => r[1]));
      rows.slice(0, 8).forEach(([t, n]) => {
        const lrc = lrSideText(d, t, kind);
        wrap.appendChild(el('div', `sb ${cls}`,
          `<span class="t">${esc(t)}</span>` +
          `<span class="bar"><i style="width:${n / mx * 100}%"></i></span><span class="n">${n}</span>` +
          (lrc ? `<span class="lr-sub">${esc(lrc)}</span>` : '')));
      });
      if (!rows.length) wrap.appendChild(el('p', 'none-txt', '기록 없음'));
      return wrap;
    };
    sk.appendChild(el('h3', 'mini-h sideA-t', `득점 ${d.skills.wt}회`));
    sk.appendChild(mk(d.skills.win, 'win', d.skills.wt, 'win'));
    const t2 = el('h3', 'mini-h sideB-t', `실점 ${d.skills.lt}회`);
    t2.style.marginTop = '10px';
    sk.appendChild(t2);
    sk.appendChild(mk(d.skills.loss, 'loss', d.skills.lt, 'loss'));
    if (lt) sk.appendChild(el('p', 'lr-tip', '누르기·조르기·되치기 등 굳히기 기술은 좌/우 구분이 없어 비율 계산에서 빠집니다.'));
    box.appendChild(sk);
  } else {
    const sk = el('div', 'card');
    sk.innerHTML = '<h2 class="card-h">기술별 득실점</h2><p class="none-txt">전산망에 이 선수의 기술 기록이 없습니다(출전 기록 부족).</p>';
    box.appendChild(sk);
  }

  const med = el('div', 'card');
  med.innerHTML = '<h2 class="card-h">입상 이력 · 최근 성적</h2>';
  const rows = (d && d.ach && d.ach.length ? d.ach : (d && d.med) || []).slice(0, 12);
  if (!rows.length) med.innerHTML += '<p class="none-txt">입상 기록이 없습니다.</p>';
  else {
    const tbl = el('table', 'tbl');
    rows.forEach((a) => {
      const cls = a.r === '금메달' ? 'r-gold' : a.r === '은메달' ? 'r-silver' : a.r === '동메달' ? 'r-bronze' : '';
      tbl.innerHTML += `<tr><td>${esc(a.y || '')}</td><td><span class="${cls}">${esc(a.r || '')}</span> ${esc(a.l || '')}</td><td>${esc((a.n || '').slice(0, 34))}</td></tr>`;
    });
    med.appendChild(tbl);
  }
  box.appendChild(med);

  // memo
  const memo = el('div', 'card memo-box');
  memo.innerHTML = `<h2 class="card-h">내 메모 <span class="hint">이 기기에만 저장(localStorage)</span></h2>
    <div class="memo-grip">
      <button data-grip="right" class="${m.grip === 'right' ? 'on' : ''}">우잡기</button>
      <button data-grip="left" class="${m.grip === 'left' ? 'on' : ''}">좌잡기</button>
      <button data-grip="" class="${!m.grip ? 'on' : ''}">미정</button>
    </div>
    <textarea id="memoNote" placeholder="현장 메모 (예: 왼손 잡이, 발기술 약함, 3분 이후 지도 실수)">${esc(m.note || '')}</textarea>
    <div class="memo-actions"><button class="btn" id="memoSave">저장</button><span class="memo-saved hidden" id="memoSaved">저장됨</span></div>`;
  box.appendChild(memo);
  let grip = m.grip || '';
  memo.querySelectorAll('.memo-grip button').forEach((b) => {
    b.onclick = () => {
      grip = b.dataset.grip;
      memo.querySelectorAll('.memo-grip button').forEach((x) => x.classList.toggle('on', x === b));
    };
  });
  memo.querySelector('#memoSave').onclick = () => {
    saveMemo(idx, { grip, note: memo.querySelector('#memoNote').value.trim(), at: new Date().toISOString() });
    const s = memo.querySelector('#memoSaved');
    s.classList.remove('hidden');
    setTimeout(() => s.classList.add('hidden'), 1500);
    toast('메모를 저장했습니다.');
  };
  if (!opts.fromPop) window.scrollTo({ top: 0, behavior: 'smooth' });
}

/* ================================================================ 실시간(Live) 전산망
   대진표 화면에서 새로고침(⟳)을 누르면, GitHub Actions가 정적 JSON을 올리기를
   기다리지 않고 스포츠다이어리 유도 전산망의 경기 결과·대진표를 브라우저에서
   직접 POST로 받아 즉시 대진표와 예상 메달리스트를 다시 계산한다.

   검증(2026-12-02): judo.sportsdiary.co.kr의 JSON 엔드포인트는 HTTPS이고
   `Access-Control-Allow-Origin: *`(allow-headers: Content-Type)를 돌려주므로
   CORS 프록시 없이 GitHub Pages에서 직접 호출된다. 공개 프록시(corsproxy.io·
   codetabs·allorigins)는 POST/프록시 응답이 모두 실패해 폴백으로 쓰지 않는다.
   직접 호출이 실패하면 정적 JSON 갱신 결과만 반영하고 그 사실을 토스트로 알린다.
*/
const SD_HOST = 'https://judo.sportsdiary.co.kr';
const LIVE = { lastAt: 0, busy: false, ok: false, err: '' };

function hhmm(ms) {
  const d = new Date(ms);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}
function hhmmss(ms) {
  const d = new Date(ms);
  return [d.getHours(), d.getMinutes(), d.getSeconds()]
    .map((n) => String(n).padStart(2, '0')).join(':');
}

/* v17 — 대진표에 들어오거나 체급·종별·대회를 바꿀 때마다 최신 전산망을 자동으로 받아온다.
   · 화면은 로컬 데이터로 먼저 그린 뒤, 응답이 오면 drawBracket()으로 부드럽게 갱신한다(스피너 없음)
   · 체급 키별 6초 쓰로틀: 짧은 연속 탭 전환만 막고, 다른 체급은 항상 새로 받는다
   · seq 토큰: 체급을 빠르게 바꿔도 늦게 도착한 이전 체급 응답이 새 화면을 덮지 않는다 */
const LIVE_SYNC = {
  seq: 0,
  throttleMs: 6000,     // 짧은 연속 탭 전환을 막는 최소 간격
  freshMs: 60000,       // 방금(1분 안에) 성공적으로 받아온 체급은 다시 부르지 않는다
  checkingKey: '',
  skipKey: '',          // v21 — 경기 종료·경기 전이라 자동 확인을 건너뛴 체급
  skipWhy: '',          // 'finished' | 'upcoming'
  attemptByKey: Object.create(null),   // key -> 마지막 요청 시각(ms)
  doneByKey: Object.create(null),      // key -> 마지막 성공 시각(ms)
  errByKey: Object.create(null),       // key -> 실패 사유
};

/** 전산망 JSON API POST — 8초 타임아웃, 실패는 예외로 */
async function sdPost(path, body, timeoutMs) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs || 8000);
  try {
    const res = await fetch(SD_HOST + path, {
      method: 'POST',
      mode: 'cors',
      credentials: 'omit',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const txt = await res.text();
    const arr = JSON.parse(txt);
    return Array.isArray(arr) ? arr : [];
  } finally {
    clearTimeout(timer);
  }
}

function sdMethod(nm) {
  const r = /\(([^)]+)\)/.exec(nm || '');
  return r ? r[1] : '';
}
function bracketSizeOf(n) { let s = 2; while (s < n) s *= 2; return Math.max(s, 2); }
function roundOfSize(size, r) { const p = size >> (r - 1); return p <= 2 ? '결승' : `${p}강`; }

/** scripts/sync_sportsdiary.py build_level_bracket()의 브라우저 포트
    (경기 결과 GGameResultList + 대진 슬롯 GGameSearchList → 체급 대진·메달) */
function buildLiveLevel(div, lv, games, playerCount, draw) {
  const size = bracketSizeOf(Math.max(playerCount || 0, draw.length, 2));
  const rounds = Math.max(1, Math.round(Math.log2(size)));
  const players = {};
  draw.forEach((d) => { players[String(d.num)] = { num: d.num, idx: d.idx, name: d.name, team: d.team || '' }; });
  const matches = [];
  games.forEach((g) => {
    const ln = String(g.LPlayerNum || '').trim();
    const rn = String(g.RPlayerNum || '').trim();
    [['L', ln], ['R', rn]].forEach(([side, num]) => {
      // 101 미만은 슬롯 번호가 아니라 자리표시자(#0 불참자)다 — 선수 목록에 넣지 않는다
      if (!/^\d+$/.test(num) || Number(num) < 101) return;
      const old = players[num] || {};
      players[num] = {
        num: parseInt(num, 10),
        idx: g[side + 'PlayerIDX'] || old.idx || '',
        name: g[side + 'PlayerName'] || old.name || '',
        team: old.team || '',
      };
    });
    // v18 — 슬롯 번호는 101부터 시작한다. 0(#0 불참자 자리표시자)·101 미만을 그대로 빼면
    // s = 0-101 = -101 이 되면서 라운드 역산이 끝까지 밀려 결승 자리에 꽂히던 버그.
    const nums = [ln, rn].filter((x) => /^\d+$/.test(x) && Number(x) >= 101)
      .map(Number).sort((a, b) => a - b);
    const rndOf = parseInt(g.Round, 10);          // 서버가 주는 회전(1부터). 부전 경기는 대개 비어 있다
    let rnd = 1;
    let mindex = 0;
    if (nums.length === 2) {
      const s = nums[0] - 101;
      const t = nums[1] - 101;
      rnd = rounds;
      for (let r = 1; r <= rounds; r++) {
        if (Math.floor(s / Math.pow(2, r)) === Math.floor(t / Math.pow(2, r))) { rnd = r; break; }
      }
      mindex = Math.floor(s / Math.pow(2, rnd));
    } else if (nums.length === 1) {
      // 한쪽만 실제 선수(#0 불참자 vs #143 최윤) — 남은 시드와 서버 회전으로 제자리를 찾는다
      rnd = (rndOf >= 1 && rndOf <= rounds) ? rndOf : 1;
      mindex = Math.floor((nums[0] - 101) / Math.pow(2, rnd));
    }
    mindex = Math.min(Math.max(0, mindex), Math.max(0, (size >> rnd) - 1));
    const lres = g.LPlayerResultNm || '';
    const rres = g.RPlayerResultNm || '';
    // 승은 '승(한판)·승(부전)…'으로만 온다. '패(부전)'·'불참'은 이긴 쪽이 아니다
    const winner = /^승/.test(lres) ? 'L' : (/^승/.test(rres) ? 'R' : null);
    // 부전(자동 진출)로 볼 경기 — 자리표시자(#0 불참자)·빈 자리가 낀 행, 또는 승자가 없는 '불참/불참' 행.
    // v22 — 결과 문구만 보고 부전으로 묶지 않는다. 양쪽 다 실제 선수(번호 101+, 이름 있음)이고 승자가 있으면
    //   '승(부전)·승(기권)'도 실제 대진이다(상대가 기권해 이긴 경기). 예전에는 이 행까지 bye로 묶여
    //   두 선수가 다 있는데도 '부전 진출'(회색 비활성 카드)로 뜨고 완료 경기 수에서 빠졌다(제주컵 529 -81kg 32강 등).
    const phNum = (x) => /^\d+$/.test(x) && Number(x) < 101;
    const lname = g.LPlayerName || (players[ln] || {}).name || '';
    const rname = g.RPlayerName || (players[rn] || {}).name || '';
    const realSide = (num, nm) => /^\d+$/.test(num) && Number(num) >= 101 && !isNoShow(nm);
    const bothReal = realSide(ln, lname) && realSide(rn, rname);
    const byeText = /부전|불참/.test(lres) || /부전|불참/.test(rres);
    const byeRow = !!(phNum(ln) || phNum(rn) || !ln || !rn || (byeText && !(bothReal && winner)));
    const side = (s2, num) => ({
      num: (/^\d+$/.test(num) && Number(num) >= 101) ? parseInt(num, 10) : null,
      idx: g[s2 + 'PlayerIDX'] || (players[num] || {}).idx || '',
      name: g[s2 + 'PlayerName'] || (players[num] || {}).name || '',
      team: (players[num] || {}).team || '',
      jumsu: g[s2 + 'Jumsu'] != null ? String(g[s2 + 'Jumsu']) : '',
      result: g[s2 + 'PlayerResultNm'] || '',
    });
    matches.push({
      gameNum: parseInt(g.GameNum || 0, 10) || 0,
      round: rnd,
      matchIndex: Math.max(0, mindex),
      date: (g.GameDay || '').slice(0, 10),
      left: side('L', ln),
      right: side('R', rn),
      winner,
      method: sdMethod(lres || rres),
      roundName: roundOfSize(size, rnd),
      bye: byeRow ? true : null,
    });
  });

  // 1회전 슬롯 채우기 — 아직 경기가 없는 대진(부전 포함)도 그대로 세운다
  if (draw.length) {
    const bySlot = {};
    matches.forEach((m) => { if (m.round === 1) bySlot[m.matchIndex] = m; });
    const pairs = {};
    draw.forEach((d) => {
      const k = Math.floor((d.num - 101) / 2);
      if (k < 0) return;
      if (!pairs[k]) pairs[k] = {};
      pairs[k][((d.num - 101) % 2 === 0) ? 'L' : 'R'] = d;
    });
    Object.keys(pairs).map(Number).sort((a, b) => a - b).forEach((k) => {
      const sides = pairs[k];
      if (bySlot[k]) {
        const m = bySlot[k];
        ['L', 'R'].forEach((sd) => {
          const d = sides[sd];
          if (!d) return;
          const slot = sd === 'L' ? m.left : m.right;
          if (!slot.idx) Object.assign(slot, { num: d.num, idx: d.idx, name: d.name, team: d.team || '' });
        });
        return;
      }
      const L = sides.L || null;
      const R = sides.R || null;
      const mk = (d) => (d
        ? { num: d.num, idx: d.idx, name: d.name, team: d.team || '', jumsu: '', result: '' }
        : { num: null, idx: '', name: '', team: '' });
      const bye = !!L !== !!R;
      matches.push({
        gameNum: 0, round: 1, matchIndex: k,
        date: (L || R).day || '',
        left: mk(L), right: mk(R),
        winner: bye ? (L ? 'L' : 'R') : null,
        method: '', roundName: roundOfSize(size, 1),
        bye: bye ? true : null, draw: true,
      });
    });
    matches.sort((a, b) => (a.round - b.round) || (a.matchIndex - b.matchIndex) || (a.gameNum - b.gameNum));
  }

  // 메달: 결승 승자 금, 패자 은, 준결승 패자 동2 — 자리표시자(불참자)가 낀 결승은 확정하지 않는다
  const medals = {};
  // 결승 자리에 자리표시자·부전 기록이 먼저 있을 수 있다 — 실제로 치른 결승을 우선한다
  //  · 같은 결승 슬롯에 '승(부전)' 기록과 실제로 치른 결승(한판·기권…)이 함께 있으면 치른 결승을 고른다
  const finals = matches.filter((m) => m.round === rounds);
  const final = finals.find((m) => isRealMatch(m) && !/부전/.test(String(m.method || '')))
    || finals.find(isRealMatch)
    || finals.find((x) => !x.bye && !matchHasPlaceholder(x))
    || null;
  const unfinished = matches.some((m) => !m.bye && !m.winner);
  const finalReal = isRealMatch(final);
  if (final && final.winner && !final.bye && !unfinished && !matchHasPlaceholder(final)) {
    const win = final.winner === 'L' ? final.left : final.right;
    const lose = final.winner === 'L' ? final.right : final.left;
    medals.gold = { idx: win.idx, name: win.name, num: win.num };
    if (finalReal && lose && !isNoShow(lose.name)) medals.silver = { idx: lose.idx, name: lose.name, num: lose.num };
  }
  const bronze = [];
  matches.forEach((m) => {
    if (m.round === rounds - 1 && m.round >= 1 && m.winner) {
      const lose = m.winner === 'L' ? m.right : m.left;
      if (lose && !isNoShow(lose.name)) bronze.push({ idx: lose.idx, name: lose.name, num: lose.num });
    }
  });
  if (bronze.length) medals.bronze = bronze;

  return {
    levelCode: lv.code, levelName: lv.name,
    teamGb: div.code, teamGbName: div.name, rglidx: lv.rglidx,
    playerCount: playerCount, bracketSize: size, rounds: rounds,
    roundNames: Array.from({ length: rounds }, (_, i) => roundOfSize(size, i + 1)),
    players: Object.values(players).sort((a, b) => a.num - b.num),
    matches: matches,
    medals: medals,
    completed: !!(final && final.winner && !final.bye && finalReal && !unfinished),
    draw: draw.length > 0,
    drawDay: (draw[0] && draw[0].day) || '',
    live: true,
  };
}

/** 대진 레벨 객체 찾기 — 실시간으로 받은 것 우선, 없으면 저장된 대진 JSON */
function findLevel(gid, divCode, levelCode) {
  const key = liveKeyOf(gid, divCode, levelCode);
  if (DATA.liveLevels[key]) return DATA.liveLevels[key];
  const br = DATA.brackets[`${gid}/${divCode}`] || DATA.brackets[String(gid)];
  const div = br ? (br.divisions ? br.divisions.find((d) => d.code === divCode)
    : (br.division && br.division.code === divCode ? br.division : null)) : null;
  return (div && div.levels ? div.levels.find((l) => l.levelCode === levelCode) : null) || null;
}

/** 지금 화면의 체급을 로컬 데이터로 찾는다 */
function localLevelInfo() {
  const t = DATA.tIndex[state.gid];
  const dv = t && t.divisions[state.divisionIdx];
  if (!dv || !state.levelCode) return null;
  const lvMeta = dv.levels.find((l) => l.code === state.levelCode) || null;
  return { lvMeta: lvMeta, level: findLevel(state.gid, dv.code, state.levelCode), key: currentLiveKey() };
}

/** 이 체급은 자동으로 전산망을 다시 볼 필요가 없다 — 이미 끝났거나(금메달 확정·미진행 경기 없음)
    아직 경기 전인 체급. v21: 끝난 체급을 열 때마다 5개 API를 부르며 '⟳ 전산망 확인 중…'을
    띄우고 화면을 다시 그리던 것을 멈춘다. 수동 ⟳ 은 언제든 강제로 최신을 확인한다. */
function liveSyncUnneeded() {
  const info = localLevelInfo();
  if (!info) return '';
  const level = info.level;
  const lvMeta = info.lvMeta;
  if (level && (level.matches || []).length) {
    if (levelUpcoming(level)) return 'upcoming';
    // 금메달이 정해졌어도 3·4위전 같은 미진행 경기가 남았으면 '진행 중'이므로 확인한다.
    // 체급 색인(lvMeta)이 '종료'가 아니면(경기 수가 낡았거나 진행 중으로 남아 있으면)
    // 상태 줄과 배지가 어긋나므로 한 번은 받아와 색인을 맞춘다.
    if (!levelUnfinished(level) && levelFinished(level)
      && (!lvMeta || (lvMeta.completed && lvMeta.matches > 0))) return 'finished';
    return '';
  }
  // 대진 JSON을 아직 못 읽었을 때는 체급 색인(lvMeta)으로만 보수적으로 판단한다
  // — 색인이 '종료'이고 경기일이 지났으면 끝난 체급으로 본다
  if (lvMeta && lvMeta.completed && lvMeta.matches > 0) {
    const day = String(lvMeta.day || '').slice(0, 10);
    if (!day || day <= todayStr()) return 'finished';
  }
  return '';
}

/** 체급 데이터의 내용 지문 — 전산망에서 받아온 결과가 화면과 같은지 비교해 불필요한 재그리기를 막는다 */
function levelSig(level) {
  if (!level) return '';
  const ms = (level.matches || []).map((m) => `${m.round}.${m.matchIndex}:${m.winner || ''}:${m.bye ? 'b' : ''}`
    + `:${(m.left && m.left.idx) || ''}/${(m.right && m.right.idx) || ''}`
    + `:${(m.left && m.left.jumsu) || ''}/${(m.right && m.right.jumsu) || ''}`);
  const med = level.medals || {};
  return [level.completed ? 1 : 0, level.playerCount || 0, (level.players || []).length,
    (med.gold && (med.gold.idx || med.gold.name)) || '',
    (med.silver && (med.silver.idx || med.silver.name)) || '',
    ms.join('|')].join('#');
}

/** 대회·종별·체급 하나를 전산망에서 지금 다시 받아 온다 */
async function fetchLiveLevel(gid, div, levelCode) {
  const catalog = await sdPost('/ajax/judo_OS/Management/LevelInfo_sum_NowGame_day.ashx',
    { SportsGb: 'judo', TeamGb: div.code, GameTitleIDX: String(gid), strGameDay: '' });
  const cat = catalog.find((x) => String(x.Level) === String(levelCode));
  if (!cat) throw new Error('전산망 체급 목록에 없음');
  const sex = cat.Sex || 'Man';
  const base = { SportsGb: 'judo', GameTitleIDX: String(gid), TeamGb: div.code, Sex: sex,
    Level: String(levelCode), GroupGameGb: 'sd040001' };
  const [info, drawL, drawR] = await Promise.all([
    sdPost('/ajax/judo_os/GGameLevelInfo.ashx', base),
    sdPost('/ajax/judo_os/GGameSearchList.ashx', { ...base, LeftRightGb: 'sd030001' }),
    sdPost('/ajax/judo_os/GGameSearchList.ashx', { ...base, LeftRightGb: 'sd030002' }),
  ]);
  const meta = info[0] || {};
  const rglidx = meta.RGameLevelidx || '';
  // 경기 결과는 RGameLevelidx가 필요하다 — info를 먼저 받은 뒤 다시 부른다
  const rows = await sdPost('/ajax/judo_os/GGameResultList.ashx', { ...base, RGameLevelidx: String(rglidx) });
  const played = rows.filter((g) => g.GameNum && String(g.GameNum) !== '0');
  const draw = [];
  [drawL, drawR].forEach((arr, i) => {
    const lr = i === 0 ? 'sd030001' : 'sd030002';
    arr.forEach((x) => {
      const num = String(x.PlayerNum || '').trim();
      if (!/^\d+$/.test(num) || !x.UserName) return;
      draw.push({
        num: parseInt(num, 10), idx: x.UserIDX || '', name: x.UserName || '',
        team: x.SchoolName || '', lr: lr, totRound: x.TotRound || '',
        day: (x.GameDay || '').slice(0, 10),
        weightFail: (x.WeightFailYN || '') === 'Y',
      });
    });
  });
  draw.sort((a, b) => a.num - b.num);
  const playerCount = parseInt(meta.PlayerCnt || 0, 10) || 0;
  const level = buildLiveLevel(div, { code: levelCode, name: cat.LevelNm || levelCode, rglidx: rglidx },
    played, playerCount, draw);
  level._games = played.length;
  // v27 — 저장 JSON에 있던 실제 시합 영상(vid)을 실시간 재구성 결과에 다시 붙인다
  //        (전산망 API에는 영상 링크가 없어 그대로 두면 방금 동기화한 화면에서 영상 배지가 사라진다)
  try {
    const saved = findLevel(gid, div.code, levelCode);
    if (saved && saved !== level && Array.isArray(saved.matches)) {
      const vmap = {};
      saved.matches.forEach((m) => { if (m && m.vid && m.gameNum) vmap[m.gameNum] = m.vid; });
      if (Object.keys(vmap).length) {
        level.matches.forEach((m) => { if (m && vmap[m.gameNum]) m.vid = vmap[m.gameNum]; });
      }
    }
  } catch (e) { /* 영상 병합 실패는 화면을 막지 않는다 */ }
  return level;
}

function liveKeyOf(gid, divCode, levelCode) {
  return (gid && divCode && levelCode) ? `${gid}/${divCode}/${levelCode}` : '';
}
/** 지금 대진표에 떠 있는 체급의 키('대회/종별/체급') */
function currentLiveKey() {
  const t = DATA.tIndex[state.gid];
  const dv = t && t.divisions[state.divisionIdx];
  return dv ? liveKeyOf(state.gid, dv.code, state.levelCode) : '';
}

/** 전산망 동기화 상태 배지 — 확인 중 / 방금 동기화(HH:MM:SS) / 실패는 저장 데이터 */
function liveBadgeInfo() {
  const key = currentLiveKey();
  if (!key) return null;
  if (LIVE_SYNC.checkingKey === key) {
    return { cls: 'checking', txt: '⟳ 전산망 확인 중…',
      title: '스포츠다이어리 전산망에서 최신 경기 결과·메달을 받아오는 중입니다' };
  }
  const done = LIVE_SYNC.doneByKey[key];
  if (done) {
    const fresh = Date.now() - done < 3 * 60 * 1000;
    return { cls: 'ok', txt: `● ${fresh ? '방금 ' : ''}전산망 동기화 (${hhmmss(done)})`,
      title: `마지막 전산망 동기화 ${hhmmss(done)}` };
  }
  // v21 — 끝난(또는 경기 전) 체급은 자동 확인을 건너뛰고 저장 데이터로 그대로 그린다
  if (LIVE_SYNC.skipKey === key) {
    const up = LIVE_SYNC.skipWhy === 'upcoming';
    return { cls: 'ok', txt: up ? '● 경기 전 · 저장 데이터' : '● 이미 끝난 체급 · 저장 데이터',
      title: up
        ? '아직 경기 전인 체급이라 전산망 자동 확인을 건너뜁니다 · ⟳ 를 누르면 지금 확인합니다'
        : '이미 끝난 체급이라 전산망 자동 확인을 건너뜁니다 · ⟳ 를 누르면 지금 확인합니다' };
  }
  const err = LIVE_SYNC.errByKey[key];
  if (err) return { cls: 'err', txt: '전산망 확인 실패 · 저장 데이터', title: err };
  return null;
}
function liveBadgeHTML() {
  const b = liveBadgeInfo();
  return b ? `<span id="liveSyncBadge" class="live-badge ${b.cls}" title="${esc(b.title)}">${b.txt}</span>` : '';
}
function renderLiveSyncBadge() {
  const box = $('#levelInfo');
  if (!box) return;
  const b = liveBadgeInfo();
  const node = $('#liveSyncBadge');
  if (!b) { if (node) node.remove(); return; }
  if (!node) {
    const span = document.createElement('span');
    span.id = 'liveSyncBadge';
    box.appendChild(span);
    span.className = `live-badge ${b.cls}`;
    span.title = b.title;
    span.textContent = b.txt;
    return;
  }
  node.className = `live-badge ${b.cls}`;
  node.title = b.title;
  node.textContent = b.txt;
}

/** 대회·종별·체급 하나를 전산망에서 받아 DATA에 반영한다(화면은 건드리지 않는다) */
async function syncLevelNow(gid, divIdx, levelCode) {
  const t = DATA.tIndex[gid];
  if (!t) throw new Error('대회 없음');
  const dv = t.divisions[divIdx];
  if (!dv) throw new Error('종별 없음');
  if (!levelCode) throw new Error('체급 없음');
  const key = liveKeyOf(gid, dv.code, levelCode);
  const prevSig = levelSig(findLevel(gid, dv.code, levelCode));
  const level = await fetchLiveLevel(gid, dv, levelCode);
  // 선수 DB에 없는 신규 선수는 이름·소속만 등록해 둔다(상세는 없음 → 예측은 기본값으로 안전 처리)
  let added = 0;
  (level.players || []).forEach((p) => {
    if (!p.idx) return;
    if (!DATA.players[p.idx]) {
      DATA.players[p.idx] = { n: p.name, t: p.team || '', det: 0, live: 1 };
      added += 1;
    } else if (!DATA.players[p.idx].t && p.team) {
      DATA.players[p.idx].t = p.team;
    }
  });
  if (added) {
    computeNameCounts();
    // 새 선수가 생기면 그 선수가 낀 대진의 예측 캐시(선수 없음 → 기본값)를 버린다
    MEMO.view.clear();
    MEMO.pa.clear();
  }

  DATA.liveLevels[key] = level;
  DATA.liveAt[key] = Date.now();
  // 대회 색인(체급 정보 줄·대진표 분기)도 실시간 값으로 맞춘다
  const lvMeta = dv.levels.find((l) => l.code === levelCode);
  const gameN = level.matches.filter((m) => m.gameNum).length;
  if (lvMeta) {
    lvMeta.players = level.playerCount || lvMeta.players;
    lvMeta.matches = gameN;
    lvMeta.slots = level.matches.length;
    lvMeta.draw = !!level.draw;
    lvMeta.day = level.drawDay || lvMeta.day;
    lvMeta.completed = !!level.completed;
    lvMeta.live = 1;
  }
  // 지금 그 종별을 보고 있을 때만 체급 드롭다운 라벨(참가·경기 수)도 바꾼다
  if (state.gid === gid && state.divisionIdx === divIdx) {
    const opt = Array.from(document.querySelectorAll('#selLevel option')).find((o) => o.value === levelCode);
    if (opt) {
      const tail = gameN ? `·${gameN}경기` : (level.draw ? '·대진 편성' : '');
      opt.textContent = `${level.levelName} (${level.playerCount}명${tail})`;
    }
  }
  LIVE.lastAt = Date.now();
  LIVE.ok = true;
  LIVE.err = '';
  updateSyncline();
  return { key: key, level: level, games: gameN, players: level.players.length, newPlayers: added,
    completed: !!level.completed, changed: levelSig(level) !== prevSig };
}

/** 지금 보고 있는 대회·종별·체급을 실시간으로 다시 받아 반영한다(수동 ⟳) */
async function liveRefreshLevel(gid) {
  const t = DATA.tIndex[gid];
  const dv = t && t.divisions[state.divisionIdx];
  if (!dv) throw new Error('종별 없음');
  if (!state.levelCode) throw new Error('체급 없음');
  return syncLevelNow(gid, state.divisionIdx, state.levelCode);
}

function updateSyncline() {
  if (!DATA.meta) return;
  const when = (DATA.meta.updatedAt || '').replace('T', ' ').slice(0, 16);
  $('#syncline').textContent =
    `전산망 동기화 ${when} · 대회 ${DATA.meta.counts.tournaments} · 경기 ${DATA.meta.counts.matches.toLocaleString()}` +
    (LIVE.lastAt ? ` · 실시간 확인 ${hhmm(LIVE.lastAt)}` : '');
}

/** 대진표 진입·체급 변경 시 자동 동기화 예약 — 먼저 로컬 데이터를 그린 뒤 백그라운드로 받아온다 */
function scheduleLiveSync(reason) {
  if (state.tab !== 'bracket') return;
  const key = currentLiveKey();
  if (!key) return;
  // v21 — 이미 끝난(또는 경기 전) 체급은 전산망을 부르지 않는다. 화면은 저장 데이터로 그대로.
  const why = liveSyncUnneeded();
  if (why) {
    LIVE_SYNC.skipKey = key;
    LIVE_SYNC.skipWhy = why;
    LIVE_SYNC.checkingKey = '';
    renderLiveSyncBadge();
    bracketDrawPromise.then(() => renderLiveSyncBadge()).catch(() => {});
    return;
  }
  LIVE_SYNC.skipKey = '';
  const now = Date.now();
  // 방금(1분 안) 성공적으로 받아온 체급은 다시 부르지 않는다 — 진행 중 체급도 1분이면 충분하다
  if (now - (LIVE_SYNC.doneByKey[key] || 0) < LIVE_SYNC.freshMs) {
    renderLiveSyncBadge();
    return;
  }
  if (now - (LIVE_SYNC.attemptByKey[key] || 0) < LIVE_SYNC.throttleMs) {
    renderLiveSyncBadge();          // 6초 안의 같은 체급 재진입은 API를 또 부르지 않는다
    return;
  }
  const seq = ++LIVE_SYNC.seq;
  const job = { gid: state.gid, divIdx: state.divisionIdx, levelCode: state.levelCode, key: key, reason: reason || '' };
  LIVE_SYNC.attemptByKey[key] = now;
  LIVE_SYNC.checkingKey = key;
  delete LIVE_SYNC.errByKey[key];
  renderLiveSyncBadge();
  // 로컬 렌더(정적 JSON·상세)가 끝난 다음에 백그라운드 호출 — 화면을 막지 않는다
  bracketDrawPromise.then(() => runLiveSync(job, seq)).catch(() => {});
}

async function runLiveSync(job, seq) {
  if (seq !== LIVE_SYNC.seq || LIVE_SYNC.checkingKey !== job.key) return;   // 더 새로운 선택이 있으면 양보
  if (state.tab !== 'bracket' || currentLiveKey() !== job.key) return;      // 화면이 이미 다른 체급이면 버린다
  // 대진 JSON을 읽은 뒤 다시 판단한다 — 첫 진입 때는 색인으로만 봤기 때문
  const why = liveSyncUnneeded();
  if (why) {
    LIVE_SYNC.skipKey = job.key;
    LIVE_SYNC.skipWhy = why;
    LIVE_SYNC.checkingKey = '';
    renderLiveSyncBadge();
    return;
  }
  try {
    const r = await syncLevelNow(job.gid, job.divIdx, job.levelCode);
    LIVE_SYNC.doneByKey[job.key] = Date.now();
    delete LIVE_SYNC.errByKey[job.key];
    if (seq !== LIVE_SYNC.seq) return;               // 응답이 늦게 와도 최신 선택만 반영한다
    LIVE_SYNC.checkingKey = '';
    if (state.tab === 'bracket' && currentLiveKey() === job.key) {
      renderLiveSyncBadge();
      if (!r.changed) {
        // 실제 경기 데이터에 변화가 없으면 대진표를 다시 그리지 않는다(끊김 없음)
        const t = DATA.tIndex[job.gid];
        const dv = t && t.divisions[job.divIdx];
        const lvMeta = dv && dv.levels.find((l) => l.code === job.levelCode);
        if (lvMeta && r.level) updateLevelStatus(lvMeta, r.level);
      } else {
        // renderBracket()는 가로 스크롤을 0으로 되돌린다 — 자동 갱신이 보던 라운드를 튕기지 않게 위치를 살린다
        const scroller = $('#bracketScroll');
        const keepX = scroller ? Math.round(scroller.scrollLeft) : 0;
        await drawBracket();                            // 최신 경기 결과·확정/예상 메달로 부드럽게 교체
        if (scroller && state.tab === 'bracket' && currentLiveKey() === job.key) {
          scroller.scrollLeft = keepX;
          updateBracketEdges();
        }
      }
    }
    if (seq === LIVE_SYNC.seq) renderLiveSyncBadge();
  } catch (e) {
    if (seq !== LIVE_SYNC.seq) return;
    delete LIVE_SYNC.doneByKey[job.key];
    LIVE_SYNC.errByKey[job.key] = (e && (e.message || String(e))) || '전산망 조회 실패';
    LIVE_SYNC.checkingKey = '';
    renderLiveSyncBadge();
  }
}

/* ---------------------------------------------------------------- wiring */
/** 선수 DB 상세 닫기 — 상세가 히스토리 항목이면 뒤로가기로 닫는다 */
function closeDbDetail(opts = {}) {
  const onModalEntry = !!(history.state && history.state.modal && history.state.modal.type === 'dbdetail');
  if (!opts.fromPop && onModalEntry) { history.back(); return; }
  state.modal = null;
  $('#dbDetail').classList.add('hidden');
  $('#dbList').classList.remove('hidden');
  renderDbList();
}

/* 새로고침(⟳): ① GitHub Actions가 올린 정적 JSON을 캐시버스팅으로 다시 읽고
   ② 대진표를 보고 있으면 그 대회·종별·체급을 전산망에서 실시간으로 다시 받아
   대진표·예상 메달리스트를 즉시 다시 그린다. */
let refreshing = false;
async function refreshEverything() {
  if (refreshing) return;
  refreshing = true;
  const btn = $('#btnRefresh');
  const t0 = performance.now();
  btn.classList.add('spinning');
  btn.disabled = true;
  btn.setAttribute('aria-busy', 'true');
  toast('최신 전산망 확인 중…', 60000);
  let live = null;
  let liveErr = '';
  try {
    CACHE_BUST = Date.now();
    await loadCore();
    DATA.brackets = {};
    renderQuickRow();
    if (state.tab === 'bracket' && state.gid && state.levelCode) {
      const key = currentLiveKey();
      LIVE_SYNC.seq += 1;                    // 진행 중인 자동 동기화는 버린다(강제 갱신이 우선)
      LIVE_SYNC.checkingKey = key;
      LIVE_SYNC.attemptByKey[key] = Date.now();
      delete LIVE_SYNC.errByKey[key];
      renderLiveSyncBadge();
      try {
        live = await liveRefreshLevel(state.gid);
        LIVE_SYNC.doneByKey[key] = Date.now();
        delete LIVE_SYNC.errByKey[key];
      } catch (e) {
        liveErr = (e && (e.message || String(e))) || '실시간 조회 실패';
        LIVE.ok = false;
        LIVE.err = liveErr;
        delete LIVE_SYNC.doneByKey[key];
        LIVE_SYNC.errByKey[key] = liveErr;
      }
      LIVE_SYNC.checkingKey = '';
      renderLiveSyncBadge();
    }
    if (state.gid) await drawBracket();
    if (state.tab === 'db') renderDbList();
    if (state.A && state.B) runMatchup();
    const secs = ((performance.now() - t0) / 1000).toFixed(1);
    if (live) {
      const done = live.completed ? ' · 대회 종료' : '';
      toast(`전산망 최신 반영 완료 (방금 전) · 경기 ${live.games}건${done} · ${secs}초`, 3200);
    } else if (liveErr) {
      toast(`저장 데이터 갱신 완료 · 실시간 조회 실패(${liveErr})`, 4200);
    } else {
      toast(`전산망 최신 반영 완료 (방금 전) · ${secs}초`, 2600);
    }
  } catch (e) {
    toast('새로고침 실패 — 잠시 후 다시 시도해 주세요.', 4000);
  } finally {
    refreshing = false;
    btn.classList.remove('spinning');
    btn.disabled = false;
    btn.removeAttribute('aria-busy');
  }
}

function bind() {
  $$('.tabbtn').forEach((b) => {
    b.onclick = () => {
      // 하단 탭에서 1:1 매치업을 직접 열면 '오늘 전체 기준'이 기본값이다
      if (b.dataset.tab === 'matchup' && state.tab !== 'matchup') { state.asOf = null; state.asOfCtx = null; }
      // 이미 대진표를 보고 있어도 탭을 다시 누르면 최신 전산망을 확인한다(6초 쓰로틀)
      if (b.dataset.tab === 'bracket' && state.tab === 'bracket') scheduleLiveSync('tab-again');
      setTab(b.dataset.tab);
    };
  });
  // 대문(홈) — 카테고리 카드·상단 로고로 이동
  const goHome = () => setTab('home');
  $$('#tab-home .home-card').forEach((c) => { c.onclick = () => setTab(c.dataset.go); });
  const brand = $('#brandHome');
  if (brand) {
    brand.onclick = goHome;
    brand.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); goHome(); }
    };
  }
  $('#pickA').onclick = () => openPicker('A');
  $('#pickB').onclick = () => openPicker('B');
  $('#asofOn').onclick = () => {
    if (!state.asOfCtx || state.asOf) return;
    state.asOf = state.asOfCtx;
    runMatchup();
    saveCurrentEntry();
  };
  $('#asofOff').onclick = () => {
    if (!state.asOf) return;
    state.asOf = null;
    runMatchup();
    saveCurrentEntry();
  };
  $('#pickerClose').onclick = closePicker;
  $('#pickerOverlay').onclick = (e) => { if (e.target.id === 'pickerOverlay') closePicker(); };
  $('#pickerInput').addEventListener('input', (e) => renderPickerResults(e.target.value));
  $('#dbSearch').addEventListener('input', (e) => { state.dbQuery = e.target.value; renderDbList(); });
  // v25 — 학교·선수 입력창: 네이티브 datalist 대신 직접 그린 다크 드롭다운
  COMBO.school = comboAttach({
    input: $('#schoolInput'), menu: $('#schoolMenu'),
    getItems: comboSchoolItems,
    itemHTML: comboSchoolItemHTML,
    emptyHTML: (q) => (!SCHOOL.loaded
      ? '이 대회 학교 명단을 불러오는 중…'
      : (q ? `‘${esc(q)}’ 학교·팀이 이 대회 명단에 없습니다.` : '학교 · 팀 이름을 입력하세요.')),
    onPick: (t) => {
      state.school = t.name;
      const inp = $('#schoolInput');
      if (inp) inp.value = t.name;
      renderSchool();
    },
  });
  COMBO.sup = comboAttach({
    input: $('#supInput'), menu: $('#supMenu'),
    getItems: comboSupportItems,
    itemHTML: comboSupportItemHTML,
    emptyHTML: (q) => (!SUPPORT.level
      ? '먼저 대회·종별·체급을 고르세요.'
      : (q ? `‘${esc(q)}’ — 이 체급 참가 선수 명단에 없습니다.` : '선수 이름을 입력하세요.')),
    onPick: (c) => selectSupport(c.idx),
  });
  document.addEventListener('pointerdown', comboOutside, true);
  document.addEventListener('touchstart', comboOutside, true, { passive: true });

  // v23 — 대진표 '내 선수 맞춤 필승 서포트' 이름 입력 (v25: 후보 목록은 커스텀 드롭다운)
  const supInput = $('#supInput');
  if (supInput) {
    supInput.addEventListener('input', () => {
      const q = supInput.value;
      if (!q.trim()) { if (COMBO.sup) COMBO.sup.close(); return; }
      const { exact } = supportLookup(q);
      if (exact.length === 1) { selectSupport(exact[0].idx); return; }   // 전체 이름을 다 적으면 바로 고른다
    });
    supInput.addEventListener('change', () => {
      const { list } = supportLookup(supInput.value);
      if (list.length === 1) selectSupport(list[0].idx);
    });
  }
  const supClear = $('#supClear');
  if (supClear) supClear.onclick = () => clearSupport();
  const supSave = $('#supSaveImg');
  if (supSave) supSave.onclick = () => saveSupportCard();
  // v24 — 우리 학교 모아보기: 처음 초점을 받을 때 그 대회 전 체급 명단을 불러온다
  const schoolInput = $('#schoolInput');
  if (schoolInput) {
    const kick = () => schoolLoad().then(renderSchool).catch(() => {});
    schoolInput.addEventListener('focus', kick);
    schoolInput.addEventListener('click', kick);
    schoolInput.addEventListener('input', () => {
      state.school = schoolInput.value;
      renderSchool();
      kick();
    });
    schoolInput.addEventListener('change', () => {
      state.school = schoolInput.value;
      schoolLoad().then(renderSchool).catch(() => {});
    });
  }
  const schoolClear = $('#schoolClear');
  if (schoolClear) schoolClear.onclick = () => clearSchool();   // v26 — ✕ 도 같은 초기화를 쓴다
  $('#btnRefresh').onclick = () => refreshEverything();
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closePicker();
  });
}

async function init() {
  try { if ('scrollRestoration' in history) history.scrollRestoration = 'manual'; } catch (e) { /* 무시 */ }
  bind();
  initVisitCounter();          // 대문 방문자 수 — 데이터 로딩을 기다리지 않는다
  try {
    await loadCore();
  } catch (e) {
    $('#syncline').textContent = '데이터 로드 실패 — 새로고침해 주세요';
    toast('데이터 로드 실패: ' + e.message, 5000);
    return;
  }
  renderQuickRow();
  renderBracketTab();
  renderDb();
  // 처음에는 선수 A·B를 비워 두고 사용자가 직접 검색해 고르게 한다
  state.A = null;
  state.B = null;
  refreshPickCard('A');
  refreshPickCard('B');
  // 초기 화면 상태를 히스토리 첫 항목으로 기록 — 이후 전환은 pushState로 쌓인다
  history.replaceState(currentSnapshot(), '');
  if ('serviceWorker' in navigator) {
    // 새 버전 배포 시(특히 네이버 인앱 브라우저의 옛 캐시) 자동으로 새 파일로 바꾼다.
    //  - updateViaCache:'none' → sw.js 자체도 HTTP 캐시를 쓰지 않고 항상 확인
    //  - controllerchange → 새 워커가 제어를 넘겨받으면 한 번만 새로고침
    const hadController = !!navigator.serviceWorker.controller;
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (!hadController) return;           // 첫 설치(제어권 인수)는 새로고침 불필요
      let last = 0;
      try { last = Number(sessionStorage.getItem('judo.sw.reloadAt') || 0); } catch (e) { /* 무시 */ }
      if (Date.now() - last < 10000) return; // 새로고침 루프 방지
      try { sessionStorage.setItem('judo.sw.reloadAt', String(Date.now())); } catch (e) { /* 무시 */ }
      location.reload();
    });
    navigator.serviceWorker.register('sw.js', { updateViaCache: 'none' }).then((reg) => {
      reg.update().catch(() => {});
      // 앱을 다시 열 때마다(그리고 30분마다) 새 버전이 있는지 확인한다.
      setInterval(() => reg.update().catch(() => {}), 30 * 60 * 1000);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') reg.update().catch(() => {});
      });
    }).catch(() => {});
  }
}

document.addEventListener('DOMContentLoaded', init);
