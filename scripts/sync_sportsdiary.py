#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
스포츠다이어리 유도 전산망(judo.sportsdiary.co.kr) 수집기
=========================================================
정적 JSON DB를 만들어 GitHub Pages 앱이 브라우저에서 바로 읽게 한다.
(CORS 때문에 브라우저에서 직접 호출할 수 없으므로 서버측에서 모아 JSON으로 굽는다.)

수집 경로
  1) 대회 목록      POST /M_Player/Ajax/analysis-Search-MatchTitle.asp
  2) 종별/체급 목록  POST /ajax/judo_OS/Management/LevelInfo_sum_NowGame_day.ashx
  3) 체급 정보       POST /ajax/judo_os/GGameLevelInfo.ashx        (RGameLevelidx, 참가인원)
  4) 대진표/경기결과  POST /ajax/judo_os/GGameResultList.ashx
  5) 선수 프로필     POST /M_Player/Ajax/analysis-match-result.asp          (출생연도·소속)
  6) 통산 전적       POST /M_Player/Ajax/analysis-match-result-total.asp    (48전 28승 20패(58%))
  7) 대회별 성적     POST /M_Player/Ajax/analysis-match-result-gameresult.asp
  8) 기술별 득실점   POST /M_Player/Ajax/analysis-match-result-skillresult.asp (iSkillResult)
  9) 입상 이력       POST /M_Player/Ajax/record-srch-winner.asp
 10) 경기 기술로그   POST /M_Player/Ajax/record-film-DetailScore-Sch.asp

주의
  - 선수 식별은 반드시 PlayerIDX(=UserIDX)로 한다. 동명이인(도개중 이유찬 44065 /
    도개고 이유찬 22871)이 있어 이름으로는 절대 합치지 않는다.
  - 수집 실패·자료 없음은 "기록 없음"으로 남기고 숫자를 지어내지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(ROOT, ".cache-sd")
UA = ("Mozilla/5.0 (Linux; Android 13; SM-G991N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")
HOST = "https://judo.sportsdiary.co.kr"
KST = timezone(timedelta(hours=9))

DIVISIONS = [("21001", "남자중학부"), ("31001", "남자고등부")]
# 생활체육·시도 단위 대회는 제외하고 전국 규모 엘리트 대회만 수집한다.
ELITE_HINTS = ("전국", "연맹전", "회장기", "청소년유도선수권", "소년체육대회", "체육대회")
EXCLUDE_HINTS = ("생활체육", "동호인", "시장배", "시장기", "교육감배", "회장배", "시회장배",
                 "시장기", "구청장", "군수배", "KATA", "테스트", "대학", "어린이")

_cache_lock = threading.Lock()
STATS = {"req": 0, "err": 0, "cached": 0}
# 상세 파일을 대량으로 채울 때는 이미 받아 둔 응답을 길게 재사용한다(서버 부담·시간 절약).
CACHE_TTL_FLOOR = 0


# --------------------------------------------------------------------------- net
def _cache_path(key: str) -> str:
    return os.path.join(CACHE, hashlib.sha1(key.encode()).hexdigest() + ".txt")


def _http(url: str, data: bytes | None, headers: dict, timeout: int = 40, retries: int = 3) -> str:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (500, 502, 503, 504):
                time.sleep(0.8 * (attempt + 1))
                continue
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.8 * (attempt + 1))
    raise last  # type: ignore[misc]


def _cached(key: str, ttl: float, producer):
    path = _cache_path(key)
    if ttl > 0 and os.path.exists(path):
        age = time.time() - os.path.getmtime(path)
        if age < ttl:
            with _cache_lock:
                STATS["cached"] += 1
            with open(path, encoding="utf-8") as f:
                return f.read()
    txt = producer()
    os.makedirs(CACHE, exist_ok=True)
    with _cache_lock:
        STATS["req"] += 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)
    return txt


def post_form(path: str, data: dict, ref: str, ttl: float = 0) -> str:
    ttl = max(ttl, CACHE_TTL_FLOOR)
    def go():
        body = urllib.parse.urlencode(data).encode()
        return _http(HOST + path, body, {
            "Referer": HOST + ref,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "User-Agent": UA,
        })

    return _cached("form|" + path + "|" + json.dumps(data, sort_keys=True, ensure_ascii=False), ttl, go)


def post_json(path: str, obj: dict, ref: str = "https://judo.sportsdiary.co.kr/", ttl: float = 0) -> str:
    def go():
        return _http(HOST + path, json.dumps(obj).encode(), {
            "Referer": ref,
            "Content-Type": "application/json; charset=UTF-8",
            "User-Agent": UA,
            "X-Requested-With": "XMLHttpRequest",
        })

    return _cached("json|" + path + "|" + json.dumps(obj, sort_keys=True, ensure_ascii=False), ttl, go)


def hexidx(v) -> str:
    """전적 조회 API는 선수ID를 아스키 16진 문자열로 요구한다."""
    return "".join("%02x" % ord(c) for c in str(v))


# ------------------------------------------------------------------- endpoint wrappers
def fetch_tournaments(year: int) -> list[dict]:
    h = post_form("/M_Player/Ajax/analysis-Search-MatchTitle.asp",
                  {"SDate": str(year), "EnterType": ""},
                  "/M_Player/Analysis/analysis-match-result.asp", ttl=86400)
    out = []
    for m in re.finditer(r"<option value='(\d+)'>([^<]*)</option>", h):
        gid, name = m.group(1), m.group(2).strip()
        if gid == "00" or not name:
            continue
        out.append({"id": gid, "name": re.sub(r"\s+", " ", name), "year": year})
    return out


def fetch_level_catalog(team_gb: str, gid: str) -> list[dict]:
    raw = post_json("/ajax/judo_OS/Management/LevelInfo_sum_NowGame_day.ashx",
                    {"SportsGb": "judo", "TeamGb": team_gb, "GameTitleIDX": str(gid), "strGameDay": ""},
                    ttl=86400)
    try:
        arr = json.loads(raw)
    except Exception:  # noqa: BLE001
        return []
    return [x for x in arr if x.get("Level") and x.get("LevelNm")]


def fetch_level_info(gid: str, team_gb: str, sex: str, level: str) -> dict | None:
    raw = post_json("/ajax/judo_os/GGameLevelInfo.ashx",
                    {"SportsGb": "judo", "GameTitleIDX": str(gid), "TeamGb": team_gb,
                     "Sex": sex, "Level": level, "GroupGameGb": "sd040001"}, ttl=600)
    try:
        arr = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    return arr[0] if arr else None


def fetch_results(gid: str, team_gb: str, sex: str, level: str, rglidx: str) -> list[dict]:
    raw = post_json("/ajax/judo_os/GGameResultList.ashx",
                    {"SportsGb": "judo", "GameTitleIDX": str(gid), "TeamGb": team_gb,
                     "Sex": sex, "Level": level, "GroupGameGb": "sd040001",
                     "RGameLevelidx": str(rglidx)}, ttl=600)
    try:
        arr = json.loads(raw)
    except Exception:  # noqa: BLE001
        return []
    return [g for g in arr if g.get("GameNum") and g.get("GameNum") != "0"]


# ------------------------------------------------------------------ 실제 시합 영상(v27)
# GGameResultList의 recordVideoSeq가 '0'이 아니거나 MediaLink가 유튜브 주소인 경기는
# match_video_info.asp가 실제 유튜브 영상과 '경기 시작 시각'을 돌려준다.
#   {"state":"SUCCESS","video_info":[{"game_sTime":"2026-12-03 09:48:56",
#     "url_video":"https://www.youtube.com/watch?v=lMHjcbIvw0o",
#     "video_sTime":"2026-12-03 09:01:17"}]}
# 영상 링크는 '유튜브ID@시작초'로 짧게 남긴다(시작초 = game_sTime - video_sTime).
VIDEO_API = "/M_Player/Ajax/record_video/match_video_info.asp"
VIDEO_REF = "https://judo.sportsdiary.co.kr/M_Player/tournament/tourney.asp"


def yt_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/|live/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else ""


def parse_video(raw: str, media_link: str = "") -> str | None:
    """match_video_info.asp 응답 → '유튜브ID@시작초' (영상이 없으면 None)"""
    try:
        j = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    if str(j.get("state") or "").upper() != "SUCCESS":
        return None
    info = (j.get("video_info") or [{}])[0] or {}
    vid = yt_id(info.get("url_video") or "") or yt_id(media_link)
    if not vid:
        return None
    sec = 0
    try:
        gs = datetime.strptime(str(info.get("game_sTime") or ""), "%Y-%m-%d %H:%M:%S")
        vs = datetime.strptime(str(info.get("video_sTime") or ""), "%Y-%m-%d %H:%M:%S")
        sec = max(0, int((gs - vs).total_seconds()))
    except Exception:  # noqa: BLE001
        sec = 0
    return f"{vid}@{sec}"


def fetch_video(rglidx, game_num, media_link: str = "", ttl: float = 900) -> str | None:
    """경기 1건의 실제 시합 영상 — 실패·영상 없음은 None(지어내지 않는다)"""
    try:
        raw = post_json(VIDEO_API, {"gameLevelIdx": str(rglidx), "groupGameNum": "0",
                                    "gameNum": str(game_num)}, ref=VIDEO_REF, ttl=ttl)
    except Exception:  # noqa: BLE001
        with _cache_lock:
            STATS["err"] += 1
        return None
    return parse_video(raw, media_link)


def has_video_row(g: dict) -> bool:
    """GGameResultList 한 행이 실제 영상을 가질 수 있는 경기인지(부전·불참 제외)"""
    if not g.get("GameNum") or str(g.get("GameNum")) == "0":
        return False
    seq = str(g.get("recordVideoSeq") or "0").strip()
    link = str(g.get("MediaLink") or "").strip()
    return (seq not in ("", "0")) or bool(yt_id(link))


def fetch_videos(rglidx, games: list[dict], prev: dict[int, str] | None = None,
                 workers: int = 8, ttl: float = 900) -> dict[int, str]:
    """경기 여러 건의 영상 링크를 병렬로 조회한다.

    prev(이미 알고 있는 gameNum→vid)에 있는 경기는 다시 묻지 않는다 — 30분 주기 수집에서
    같은 경기를 계속 조회하지 않도록. 실패한 경기는 조용히 건너뛴다.
    """
    prev = prev or {}
    out: dict[int, str] = {}
    todo = []
    for g in games:
        if not has_video_row(g):
            continue
        gn = int(g.get("GameNum"))
        if gn in prev:
            out[gn] = prev[gn]
        else:
            todo.append((gn, str(g.get("MediaLink") or "")))
    if not todo:
        return out
    with ThreadPoolExecutor(max_workers=max(2, workers)) as ex:
        futs = {ex.submit(fetch_video, rglidx, gn, ml, ttl): gn for gn, ml in todo}
        for f, gn in futs.items():
            try:
                v = f.result()
            except Exception:  # noqa: BLE001
                v = None
            if v:
                out[gn] = v
    return out


def fetch_draw(gid: str, team_gb: str, sex: str, level: str) -> list[dict]:
    """대진표 슬롯 배치(GGameSearchList). 경기가 아직 시작되지 않은 체급도
    PlayerNum(=브래킷 슬롯 101~) 순서로 참가자가 이미 배치되어 있다.
    LeftRightGb: sd030001=좌(상위 절반), sd030002=우(하위 절반)."""
    rows: list[dict] = []
    for lr in ("sd030001", "sd030002"):
        raw = post_json("/ajax/judo_os/GGameSearchList.ashx",
                        {"SportsGb": "judo", "GameTitleIDX": str(gid), "TeamGb": team_gb,
                         "Sex": sex, "Level": level, "GroupGameGb": "sd040001",
                         "LeftRightGb": lr},
                        ref="https://judo.sportsdiary.co.kr/M_Player/tournament/tourney.asp",
                        ttl=600)
        try:
            arr = json.loads(raw)
        except Exception:  # noqa: BLE001
            continue
        for x in arr:
            num = str(x.get("PlayerNum") or "").strip()
            if not num.isdigit() or not x.get("UserName"):
                continue
            rows.append({
                "num": int(num), "idx": x.get("UserIDX") or "", "name": x.get("UserName") or "",
                "team": x.get("SchoolName") or "", "lr": lr,
                "totRound": x.get("TotRound") or "", "day": (x.get("GameDay") or "")[:10],
                "weightFail": (x.get("WeightFailYN") or "") == "Y",
            })
    rows.sort(key=lambda r: r["num"])
    return rows


def fetch_total(idx: str) -> dict:
    """통산 전적 문자열 → {wins, losses, games, winRate}"""
    txt = post_form("/M_Player/Ajax/analysis-match-result-total.asp",
                    {"SDate": "", "EDate": "", "iPlayerIDX": hexidx(idx), "GameTitleIDX": ""},
                    "/M_Player/Analysis/analysis-match-result.asp", ttl=43200)
    txt = txt.strip()
    m = re.search(r"(\d+)전\s*(\d+)승\s*(\d+)패(?:\((\d+)%\))?", txt)
    if not m:
        return {"raw": txt[:40] or None}
    return {"games": int(m.group(1)), "wins": int(m.group(2)),
            "losses": int(m.group(3)), "winRate": int(m.group(4) or 0), "raw": txt}


def _arrays(html: str, names: list[str]) -> dict:
    out = {}
    for n in names:
        m = re.search(r"var\s+" + n + r"\d?\s*=\s*'([^']*)'", html)
        if not m:
            m = re.search(r'var\s+' + n + r'\d?\s*=\s*"([^"]*)"', html)
        out[n] = m.group(1).split("^")[1:] if m else []
    return out


def fetch_profile(idx: str) -> dict:
    html = post_form("/M_Player/Ajax/analysis-match-result.asp",
                     {"SDate": "", "EDate": "", "iPlayerIDX": hexidx(idx), "GameTitleIDX": ""},
                     "/M_Player/Analysis/analysis-match-result.asp", ttl=43200)
    name = re.search(r"<h3>\s*([^<\s]+)\s*<span class=\"en-name\">", html)
    team = re.search(r"<dt>소속</dt>\s*<dd>\s*<ul>\s*<li>\s*([^<]+?)\s*</li>", html)
    birth = re.search(r"<dt>출생 연도</dt>\s*<dd>\s*(\d{4})", html)
    many = re.search(r"iSpecialtyDtlName5arr\[max_index\]|iManyPointNm", html)
    return {
        "name": name.group(1).strip() if name else None,
        "team": team.group(1).strip() if team else None,
        "birth": int(birth.group(1)) if birth else None,
    }


def fetch_gameresults(idx: str) -> list[dict]:
    html = post_form("/M_Player/Ajax/analysis-match-result-gameresult.asp",
                     {"SDate": "", "EDate": "", "iPlayerIDX": hexidx(idx), "GameTitleIDX": ""},
                     "/M_Player/Analysis/analysis-match-result.asp", ttl=43200)
    a = _arrays(html, ["iGameTitleName", "iTitleResultName", "iLevelName", "iGameYear", "iGroupGameGbName"])
    n = max(len(a["iGameTitleName"]), len(a["iTitleResultName"]))
    rows = []
    for i in range(n):
        def g(k):
            return a[k][i] if i < len(a[k]) else ""
        if not g("iGameTitleName"):
            continue
        rows.append({"tournament": g("iGameTitleName"), "result": g("iTitleResultName"),
                     "level": g("iLevelName"), "year": g("iGameYear"), "type": g("iGroupGameGbName")})
    return rows


SKILL_NAMES = None


def fetch_skills(idx: str) -> dict:
    """iSkillResult: 기술별 득점(iJumsu2)/실점(iJumsu3) 카운트."""
    html = post_form("/M_Player/Ajax/analysis-match-result-skillresult.asp",
                     {"SDate": "", "EDate": "", "iPlayerIDX": hexidx(idx), "GameTitleIDX": ""},
                     "/M_Player/Analysis/analysis-match-result.asp", ttl=43200)
    names = re.search(r"iSpecialtyDtlName2\s*=\s*'([^']*)'", html)
    win = re.search(r"iJumsu2\s*=\s*'([^']*)'", html)
    lose = re.search(r"iJumsu3\s*=\s*'([^']*)'", html)
    if not (names and win and lose):
        return {"win": [], "loss": [], "empty": True}
    names = names.group(1).split("^")[1:]
    w = [int(x or 0) for x in win.group(1).split("^")[1:]]
    l = [int(x or 0) for x in lose.group(1).split("^")[1:]]
    rows_w = [{"tech": n, "n": w[i] if i < len(w) else 0} for i, n in enumerate(names)]
    rows_l = [{"tech": n, "n": l[i] if i < len(l) else 0} for i, n in enumerate(names)]
    rows_w = sorted([r for r in rows_w if r["n"] > 0], key=lambda r: -r["n"])
    rows_l = sorted([r for r in rows_l if r["n"] > 0], key=lambda r: -r["n"])
    return {"win": rows_w, "loss": rows_l,
            "winTotal": sum(r["n"] for r in rows_w), "lossTotal": sum(r["n"] for r in rows_l)}


# --------------------------------------------------------------- 좌/우 기술별 득실점
# 표(table.skill-part)의 td는 비어 있고, 값은 응답 끝의 <script>에
#   득점 Rname1(좌/우)·Rname2(기술명)·Rname3(횟수), 실점 mRname1~3
# 으로 '^'로 이어 붙여 내려온다. 누르기·조르기·꺾기·되치기·굳히기는 좌/우 구분이
# 없어 이 배열에 아예 없다(iSkillResult 합계에는 들어 있다).
LR_SINCE = "2023-01-01"
LR_NO_SIDE = re.compile(r"누르기|조르기|꺾기|되치기|굳히기")


def _js_str_array(html: str, var: str) -> list[str]:
    m = re.search(r"var\s+" + var + r"\s*=\s*\"([^\"]*)\"", html)
    if not m:
        return []
    return m.group(1).split("^")[1:]


def parse_lr_skills(html: str) -> dict:
    """analysis-match-skill.asp 응답 → {lr:[좌득,우득,좌실,우실], lr_list:[[기술,좌득,우득,좌실,우실]…]}"""
    rows: dict[str, list[int]] = {}

    def add(sides, names, counts, col):
        for side, name, cnt in zip(sides, names, counts):
            name = (name or "").strip()
            if not name or LR_NO_SIDE.search(name):
                continue
            try:
                n = int(cnt or 0)
            except ValueError:
                continue
            if n <= 0:
                continue
            r = rows.setdefault(name, [0, 0, 0, 0])
            if side == "왼쪽":
                r[col] += n
            elif side == "오른쪽":
                r[col + 1] += n

    add(_js_str_array(html, "Rname1"), _js_str_array(html, "Rname2"),
        _js_str_array(html, "Rname3"), 0)
    add(_js_str_array(html, "mRname1"), _js_str_array(html, "mRname2"),
        _js_str_array(html, "mRname3"), 2)
    lr = [0, 0, 0, 0]
    for v in rows.values():
        for i in range(4):
            lr[i] += v[i]
    lst = sorted(rows.items(), key=lambda kv: -(kv[1][0] + kv[1][1] + kv[1][2] + kv[1][3]))
    return {"lr": lr, "lr_list": [[k] + v for k, v in lst], "empty": not rows}


def fetch_lr_skills(idx: str) -> dict:
    """좌/우 기술별 득실점 — app.js lrBadge()/lrLine()이 그대로 읽는 형태."""
    html = post_form("/M_Player/Ajax/analysis-match-skill.asp",
                     {"SDate": LR_SINCE, "EDate": f"{datetime.now(KST).year + 1}-12-31",
                      "iPlayerIDX": hexidx(idx), "GameTitleIDX": ""},
                     "/M_Player/Analysis/analysis-match-result.asp", ttl=86400)
    return parse_lr_skills(html)


def fetch_medals(idx: str, since: str = "2023-01-01") -> list[dict]:
    html = post_form("/M_Player/Ajax/record-srch-winner.asp",
                     {"SDate": since, "EDate": "", "GroupGameGb": "sd040001", "TeamGb": "",
                      "Level": "", "Selschgubun": "schuser", "Txtname": hexidx(idx)},
                     "/M_Player/Record/record-srch-winner.asp", ttl=43200)
    a = _arrays(html, ["iGameScoreIDX", "iGameTitleIDX", "iTeamNm", "iTitleResultName",
                       "iTeamGbName", "iLevelName", "iGroupGameGbName"])
    # 대회명은 본문 섹션(<section id="대회ID"><h3><span>기간</span><span>대회명</span>)에 있다.
    # 수집 목록에 없는 대회(예: 선발전·전국대회)도 이름과 연도를 여기서 얻는다.
    secs = {}
    for mm in re.finditer(r'<section id="(\d+)">\s*<h3>\s*<span>([^<]*)</span>\s*<span>([^<]*)</span>',
                          html):
        secs[mm.group(1)] = {"range": mm.group(2).strip(), "name": mm.group(3).strip()}
    rows = []
    for i, gid in enumerate(a["iGameTitleIDX"]):
        def g(k):
            return a[k][i] if i < len(a[k]) else ""
        sec = secs.get(str(gid), {})
        name = sec.get("name", "")
        ym = re.search(r"(20\d\d)", name or "")
        rows.append({"gid": gid, "result": g("iTitleResultName"), "division": g("iTeamGbName"),
                     "level": g("iLevelName"), "team": g("iTeamNm"), "scoreIdx": g("iGameScoreIDX"),
                     "name": name, "year": ym.group(1) if ym else ""})
    return rows


def fetch_match_log(idx: str, score_idx: str) -> dict | None:
    """한 대회 한 경기의 기술 로그(시간·선수·기술·판정)."""
    if not score_idx:
        return None
    html = post_form("/M_Player/Ajax/record-film-DetailScore-Sch.asp",
                     {"iPlayerIDX": hexidx(idx), "iGameScoreIDX": score_idx},
                     "/M_Player/Record/record-srch-win.asp")
    if "상세 스코어" not in html:
        return None
    res = re.search(r'iPlayerResultName = "([^"]*)"', html)
    left = re.search(r'id="DP_Edit_LPlayer">([^<]*)<', html)
    right = re.search(r'id="DP_Edit_RPlayer">([^<]*)<', html)
    lt = re.search(r'id="DP_Edit_LPlayer">[\s\S]{0,300}?class="player-school"[^>]*>([^<]*)<', html)
    rt = re.search(r'id="DP_Edit_RPlayer">[\s\S]{0,300}?class="player-school"[^>]*>([^<]*)<', html)
    events = []
    for m in re.finditer(
            r'var iResultName = "([^"]*)";\s*var iSpecialtyDtlName = "([^"]*)";\s*'
            r'var iCheckTime = "([^"]*)";\s*var iUserName = "([^"]*)";\s*'
            r'var iLRPlayerType1 = "([^"]*)";\s*var iOverTime = "([^"]*)"', html):
        names = m.group(1).split("^")[1:]
        techs = m.group(2).split("^")[1:]
        times = m.group(3).split("^")[1:]
        users = m.group(4).split("^")[1:]
        sides = m.group(5).split("^")[1:]
        overs = m.group(6).split("^")[1:]
        for i in range(len(times)):
            events.append({
                "t": times[i] if i < len(times) else "",
                "player": users[i] if i < len(users) else "",
                "side": sides[i] if i < len(sides) else "",
                "type": names[i] if i < len(names) else "",
                "tech": (techs[i] if i < len(techs) else "").strip("()"),
                "over": (overs[i] if i < len(overs) else "") == "1",
            })
    return {
        "result": res.group(1) if res else "",
        "left": {"name": left.group(1) if left else "", "team": lt.group(1) if lt else ""},
        "right": {"name": right.group(1) if right else "", "team": rt.group(1) if rt else ""},
        "events": events,
    }


# ------------------------------------------------------------------ parsing helpers
def method_from(nm: str) -> str:
    """'승(한판)' → '한판'"""
    m = re.search(r"\(([^)]+)\)", nm or "")
    return m.group(1) if m else ""


def bracket_size(player_count: int) -> int:
    n = 2
    while n < player_count:
        n *= 2
    return max(n, 2)


def round_of(size: int, round_no: int) -> str:
    """라운드 표기: 64강 → 32강 → … → 4강 → 결승"""
    players = size >> (round_no - 1)
    return "결승" if players <= 2 else f"{players}강"


def build_level_bracket(gid: str, div: dict, level: dict, games: list[dict], player_count: int,
                        draw: list[dict] | None = None,
                        videos: dict[int, str] | None = None) -> dict:
    """경기 결과(GGameResultList) + 대진 슬롯(GGameSearchList)을 합쳐 브래킷을 만든다.
    아직 경기가 없는 1회전 슬롯도 대진표에 그대로 세운다(부전 슬롯 포함)."""
    draw = draw or []
    size = bracket_size(max(player_count or 0, len(draw), 2))
    rounds = max(1, size.bit_length() - 1)
    players: dict[str, dict] = {}
    for d in draw:
        players[str(d["num"])] = {"num": d["num"], "idx": d["idx"], "name": d["name"],
                                   "team": d.get("team") or ""}
    matches = []
    for g in games:
        ln, rn = str(g.get("LPlayerNum") or "").strip(), str(g.get("RPlayerNum") or "").strip()
        for num, side in ((ln, "L"), (rn, "R")):
            # 101 미만은 슬롯 번호가 아니라 자리표시자(#0 불참자)다 — 선수 목록에 넣지 않는다
            if not num.isdigit() or int(num) < 101:
                continue
            old = players.get(str(num)) or {}
            players[str(num)] = {
                "num": int(num),
                "idx": g.get(side + "PlayerIDX", "") or old.get("idx", ""),
                "name": g.get(side + "PlayerName", "") or old.get("name", ""),
                "team": old.get("team", ""),  # GGameResultList에는 소속이 없어 대진표 값을 쓴다
            }
        # 라운드: 서버 Round가 부전/기권 경기에서 비어 있어 슬롯 번호로 역산한다.
        # 두 선수의 슬롯이 처음으로 같은 2^r 블록에 들어가는 r이 그 경기의 라운드다.
        # v18 — 슬롯 번호는 101부터다. 0(#0 불참자)·101 미만을 그대로 빼면 s=-101이 되어
        # 라운드 역산이 끝까지 밀리며 결승 자리에 꽂히던 버그(2026 제주컵 529 -73kg R02 G18).
        nums = sorted(int(x) for x in (ln, rn) if x.isdigit() and int(x) >= 101)
        try:
            rnd_of = int(g.get("Round") or 0)   # 서버 회전(1부터). 부전 경기는 대개 비어 있다
        except (TypeError, ValueError):
            rnd_of = 0
        if len(nums) == 2:
            s, t = nums[0] - 101, nums[1] - 101
            rnd = next((r for r in range(1, rounds + 1) if s >> r == t >> r), rounds)
            mindex = s >> rnd
        elif len(nums) == 1:
            # 한쪽만 실제 선수(#0 불참자 vs #143 최윤) — 남은 시드와 서버 회전으로 제자리를 찾는다
            rnd = rnd_of if 1 <= rnd_of <= rounds else 1
            mindex = (nums[0] - 101) >> rnd
        else:
            rnd, mindex = 1, 0
        mindex = max(0, min(mindex, (size >> rnd) - 1))
        lres = g.get("LPlayerResultNm") or ""
        rres = g.get("RPlayerResultNm") or ""
        # 승은 '승(한판)·승(부전)…'으로만 온다. '패(부전)'·'불참'은 이긴 쪽이 아니다
        winner = "L" if lres.startswith("승") else ("R" if rres.startswith("승") else None)
        # 부전(자동 진출) 행 — 자리표시자(#0 불참자)·빈 자리가 끼거나 승자가 없는 '불참/불참' 행.
        # v22 — 결과 문구만 보고 부전으로 묶지 않는다. 양쪽 다 실제 선수(번호 101+·이름 있음)이고
        #        승자가 있으면 '승(부전)·승(기권)'도 실제 대진이다(상대 기권으로 이긴 경기).
        ph_num = any(x.isdigit() and int(x) < 101 for x in (ln, rn))
        lname = str(g.get("LPlayerName") or (players.get(ln) or {}).get("name") or "")
        rname = str(g.get("RPlayerName") or (players.get(rn) or {}).get("name") or "")
        real_side = (lambda num, nm: num.isdigit() and int(num) >= 101
                     and not _placeholder_side({"name": nm}))
        both_real = real_side(ln, lname) and real_side(rn, rname)
        bye_text = ("부전" in lres or "불참" in lres or "부전" in rres or "불참" in rres)
        bye_row = bool(ph_num or not ln or not rn or (bye_text and not (both_real and winner)))
        gn_cur = int(g.get("GameNum") or 0)
        vid_cur = (videos or {}).get(gn_cur) if not bye_row else None
        matches.append({
            "gameNum": gn_cur,
            "round": rnd,
            "matchIndex": mindex,
            "date": (g.get("GameDay") or "")[:10],
            "left": {"num": int(ln) if ln.isdigit() and int(ln) >= 101 else None,
                     "idx": g.get("LPlayerIDX", "") or (players.get(str(ln)) or {}).get("idx", ""),
                     "name": g.get("LPlayerName", "") or (players.get(str(ln)) or {}).get("name", ""),
                     "team": (players.get(str(ln)) or {}).get("team", ""),
                     "jumsu": g.get("LJumsu", ""), "result": lres},
            "right": {"num": int(rn) if rn.isdigit() and int(rn) >= 101 else None,
                      "idx": g.get("RPlayerIDX", "") or (players.get(str(rn)) or {}).get("idx", ""),
                      "name": g.get("RPlayerName", "") or (players.get(str(rn)) or {}).get("name", ""),
                      "team": (players.get(str(rn)) or {}).get("team", ""),
                      "jumsu": g.get("RJumsu", ""), "result": rres},
            "winner": winner,
            "method": method_from(lres or rres),
            "roundName": round_of(size, rnd),
            "bye": True if bye_row else None,
            # v27 — 실제 시합 영상이 확인된 경기만 '유튜브ID@시작초'를 남긴다(없으면 키 없음)
            **(({"vid": vid_cur}) if vid_cur else {}),
        })

    # --- 대진 슬롯 채우기: 1회전 (101,102), (103,104) … 짝 중 아직 경기 기록이 없는 슬롯
    if draw:
        by_slot = {m["matchIndex"]: m for m in matches if m["round"] == 1}
        pairs: dict[int, dict[str, dict]] = {}
        for d in draw:
            k = (d["num"] - 101) // 2
            if k < 0:
                continue
            pairs.setdefault(k, {})["L" if (d["num"] - 101) % 2 == 0 else "R"] = d
        for k in sorted(pairs):
            sides = pairs[k]
            if k in by_slot:
                m = by_slot[k]
                for side, d in sides.items():
                    sl = "left" if side == "L" else "right"
                    if not m[sl].get("idx"):
                        m[sl].update(num=d["num"], idx=d["idx"], name=d["name"], team=d.get("team") or "")
                continue
            L, R = sides.get("L"), sides.get("R")
            sides_out = {}
            for side, d in (("L", L), ("R", R)):
                sides_out[side] = ({"num": d["num"], "idx": d["idx"], "name": d["name"],
                                    "team": d.get("team") or "", "jumsu": "", "result": ""}
                                   if d else {"num": None, "idx": "", "name": "", "team": ""})
            bye = bool(L) != bool(R)
            matches.append({
                "gameNum": 0, "round": 1, "matchIndex": k,
                "date": (L or R).get("day", ""),
                "left": sides_out["L"], "right": sides_out["R"],
                "winner": ("L" if L else "R") if bye else None,
                "method": "", "roundName": round_of(size, 1),
                "bye": True if bye else None,
                "draw": True,
            })
        matches.sort(key=lambda m: (m["round"], m["matchIndex"], m["gameNum"]))

    # 메달: 결승 승자 금, 패자 은, 준결승 패자 동2
    #  · 자리표시자(불참자·미정)만 끼고 치른 결승은 실제 경기가 아니다 — 메달을 확정하지 않는다.
    #  · 이 체급에서 실제로 치른 경기가 하나도 없으면(대진만 편성) 아직 메달이 없다.
    medals = {}
    finals = [m for m in matches if m["round"] == rounds and not m.get("bye")]
    # 경기 전 자리표시자 기록과 실제 경기 기록이 같은 슬롯에 함께 있는 경우 → 실제 경기를 결승으로
    final = (next((m for m in finals if _real_match(m)), None)
             or next((m for m in finals
                      if not (_placeholder_side(m.get("left")) or _placeholder_side(m.get("right")))), None)
             or (finals[0] if finals else None))
    played = any(_real_match(m) for m in matches)
    if final and final["winner"] and not final.get("bye"):
        if _placeholder_side(final.get("left")) or _placeholder_side(final.get("right")):
            if not played:
                final = None          # 아직 치른 경기가 없는 체급 — 결승 기록은 대진 자동 채움일 뿐
    if final and final["winner"] and not final.get("bye"):
        win_side = final["left"] if final["winner"] == "L" else final["right"]
        lose_side = final["right"] if final["winner"] == "L" else final["left"]
        if not _placeholder_side(win_side):
            medals["gold"] = {"idx": win_side["idx"], "name": win_side["name"], "num": win_side["num"]}
            if not _placeholder_side(lose_side):
                medals["silver"] = {"idx": lose_side["idx"], "name": lose_side["name"], "num": lose_side["num"]}
    bronze = []
    taken = {str((medals.get(k) or {}).get("idx")) for k in ("gold", "silver") if medals.get(k)}
    for m in matches:
        if m["round"] == rounds - 1 and m["round"] >= 1:
            loser = m["right"] if m["winner"] == "L" else m["left"]
            if m["winner"] and not _placeholder_side(loser) and str(loser["idx"]) not in taken:
                bronze.append({"idx": loser["idx"], "name": loser["name"], "num": loser["num"]})
                taken.add(str(loser["idx"]))
    if bronze:
        medals["bronze"] = bronze

    return {
        "levelCode": level["code"], "levelName": level["name"],
        "teamGb": div["code"], "teamGbName": div["name"], "rglidx": level.get("rglidx"),
        "playerCount": player_count, "bracketSize": size, "rounds": rounds,
        "roundNames": [round_of(size, r) for r in range(1, rounds + 1)],
        "players": sorted(players.values(), key=lambda p: p["num"]),
        "matches": matches,
        "medals": medals,
        "completed": bool(final and final["winner"] and not final.get("bye")),
        "draw": bool(draw),
        "drawDay": (draw[0].get("day") if draw else "") or "",
    }


# ---------------------------------------------------------------------- collection
def fetch_divisions(gid: str) -> list[tuple[str, str]]:
    """대회에 등록된 종별(TeamGb) 목록 — 남초·여초 … 남녀 일반부까지."""
    try:
        raw = post_json("/ajax/judo_OS/management/DirTeamNowGame.ashx",
                        {"SportsGb": "judo", "GameTitleIDX": str(gid)}, ttl=3600)
        arr = json.loads(raw)
        out = [(str(x["TeamGb"]), str(x.get("TeamGbNm") or "")) for x in arr if x.get("TeamGb")]
        if out:
            return out
    except Exception:  # noqa: BLE001
        pass
    return list(DIVISIONS)


def load_prev(gid: str) -> dict | None:
    """이전 수집본 — 종별 분할 파일(matches/{gid}/{TeamGb}.json) 또는 예전 통합 파일."""
    pdir = os.path.join(DATA, "matches", gid)
    if os.path.isdir(pdir):
        divisions, last_day, name, year = [], "", None, None
        for fp in sorted(os.listdir(pdir)):
            if not fp.endswith(".json"):
                continue
            try:
                with open(os.path.join(pdir, fp), encoding="utf-8") as f:
                    chunk = json.load(f)
            except Exception:  # noqa: BLE001
                continue
            if chunk.get("division"):
                divisions.append(chunk["division"])
            name = name or chunk.get("name")
            year = year or chunk.get("year")
            if (chunk.get("lastGameDay") or "") > last_day:
                last_day = chunk["lastGameDay"]
        if divisions:
            return {"id": gid, "name": name, "year": year, "divisions": divisions,
                    "lastGameDay": last_day,
                    "gameCount": sum(1 for dv in divisions for l in dv["levels"]
                                     for m in l["matches"] if m.get("gameNum"))}
    path = os.path.join(DATA, "matches", f"{gid}.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            return None
    return None


def write_tournament(data: dict) -> None:
    """종별 단위로 파일을 쪼개 저장한다 — 앱은 선택한 종별 파일만 받는다."""
    pdir = os.path.join(DATA, "matches", data["id"])
    os.makedirs(pdir, exist_ok=True)
    for dv in data["divisions"]:
        chunk = {"id": data["id"], "name": data["name"], "year": data["year"],
                 "lastGameDay": data.get("lastGameDay") or "", "division": dv}
        with open(os.path.join(pdir, dv["code"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(chunk, f, ensure_ascii=False, separators=(",", ":"))
    legacy = os.path.join(DATA, "matches", f"{data['id']}.json")
    if os.path.exists(legacy):
        os.remove(legacy)


def prev_videos(prev: dict | None) -> dict[str, dict[int, str]]:
    """이전 수집본에서 이미 확인된 경기 영상 {체급코드: {gameNum: 'ID@초'}}"""
    out: dict[str, dict[int, str]] = {}
    if not prev:
        return out
    for _dv, lv in _iter_levels(prev):
        m = {int(x["gameNum"]): x["vid"] for x in (lv.get("matches") or [])
             if x.get("vid") and x.get("gameNum")}
        if m:
            out[str(lv.get("levelCode"))] = m
    return out


def collect_all(refresh_recent_days: int = 45, skip_old: bool = True,
                only: set[str] | None = None, level_workers: int = 1) -> dict:
    now = datetime.now(KST)
    tournaments: dict[str, dict] = {}
    for year in (now.year, now.year - 1):
        for t in fetch_tournaments(year):
            if any(x in t["name"] for x in EXCLUDE_HINTS):
                continue
            if not any(x in t["name"] for x in ELITE_HINTS):
                continue
            tournaments[t["id"]] = t
    if only:
        tournaments = {g: t for g, t in tournaments.items() if g in only}

    print(f"[i] 대상 대회 {len(tournaments)}개", flush=True)

    # 대회별 종별·체급·경기 수집
    collected: dict[str, dict] = {}
    ordered = sorted(tournaments.items(), key=lambda kv: -int(kv[0]))
    for n, (gid, t) in enumerate(ordered, 1):
        prev = load_prev(gid)
        if skip_old and prev:
            last = prev.get("lastGameDay") or ""
            fresh = bool(last) and (now.date() - datetime.fromisoformat(last).date()).days <= refresh_recent_days
            # 경기가 한 건도 없는 대회(개최 전·대진만 편성)는 매번 갱신한다.
            if not fresh and last:
                collected[gid] = prev
                continue
        known_v = prev_videos(prev)
        data = {"id": gid, "name": t["name"], "year": t["year"], "divisions": []}
        last_day = ""
        for div_code, div_name in fetch_divisions(gid):
            div = {"code": div_code, "name": div_name, "levels": []}
            try:
                catalog = fetch_level_catalog(div_code, gid)
            except Exception as e:  # noqa: BLE001
                print(f"  ! {gid} {div_name} 목록 실패 {e}", flush=True)
                catalog = []
            def collect_one(cat, div_code=div_code, div=div):
                level = {"code": cat["Level"], "name": cat["LevelNm"]}
                sex = cat.get("Sex") or "Man"
                try:
                    info = fetch_level_info(gid, div_code, sex, cat["Level"])
                except Exception:  # noqa: BLE001
                    info = None
                if not info:
                    return None
                level.update(rglidx=info.get("RGameLevelidx"), playerCount=int(info.get("PlayerCnt") or 0),
                             gameType=info.get("GameType"))
                try:
                    games = fetch_results(gid, div_code, sex, cat["Level"], level["rglidx"])
                except Exception as e:  # noqa: BLE001
                    print(f"  ! {gid} {level['name']} 결과 실패 {e}", flush=True)
                    games = []
                try:
                    draw = fetch_draw(gid, div_code, sex, cat["Level"])
                except Exception as e:  # noqa: BLE001
                    print(f"  ! {gid} {level['name']} 대진표 실패 {e}", flush=True)
                    draw = []
                if not games and not level["playerCount"] and not draw:
                    return None
                # v27 — 실제 시합 영상(match_video_info.asp). 이미 아는 경기는 다시 묻지 않는다.
                try:
                    vmap = fetch_videos(level["rglidx"], games,
                                        prev=known_v.get(str(level["code"])) or {},
                                        workers=max(2, min(4, level_workers if level_workers > 1 else 4)))
                except Exception as e:  # noqa: BLE001
                    print(f"  ! {gid} {level['name']} 영상 실패 {e}", flush=True)
                    vmap = {}
                return build_level_bracket(gid, div, level, games, level["playerCount"], draw, vmap)

            if level_workers > 1 and len(catalog) > 1:
                with ThreadPoolExecutor(max_workers=level_workers) as ex:
                    brackets = list(ex.map(collect_one, catalog))
            else:
                brackets = [collect_one(cat) for cat in catalog]
            for bracket in brackets:
                if not bracket:
                    continue
                div["levels"].append(bracket)
                for m in bracket["matches"]:
                    if m["date"] and m["date"] > last_day:
                        last_day = m["date"]
            if div["levels"]:
                data["divisions"].append(div)
        data["lastGameDay"] = last_day
        data["gameCount"] = sum(1 for dd in data["divisions"] for ll in dd["levels"]
                               for mm in ll["matches"] if mm.get("gameNum"))
        write_tournament(data)
        collected[gid] = data
        print(f"[{n}/{len(tournaments)}] {gid} {t['name'][:34]} "
              f"divs={len(data['divisions'])} levels={sum(len(d['levels']) for d in data['divisions'])} "
              f"games={data['gameCount']} "
              f"vids={sum(1 for dd in data['divisions'] for ll in dd['levels'] for mm in ll['matches'] if mm.get('vid'))}",
              flush=True)
    return collected


def pick_featured(collected: dict[str, dict]) -> str | None:
    best = None
    for gid, d in collected.items():
        if d.get("gameCount"):
            if best is None or (d.get("lastGameDay") or "") > (collected[best].get("lastGameDay") or ""):
                best = gid
    return best


RECENT_MEDAL_DAYS = (datetime.now(KST) - timedelta(days=120)).strftime("%Y-%m-%d")
DOGAE_IDS = ("43391", "44065", "45337")  # 박준현·이유찬·장호진 (도개중, USER.md 사업/가족 맥락)


def gather_players(collected: dict[str, dict], featured: str | None) -> tuple[dict[str, dict], set[str]]:
    """모든 경기 참가자(가벼운 색인)와, 상세 기록을 수집할 대상(deep)을 나눈다."""
    ids: dict[str, dict] = {}
    deep: set[str] = set()

    def add(idx: str, name: str, div: dict, lv: dict):
        if not idx or not name:
            return
        cur = ids.get(idx)
        if cur is None:
            ids[idx] = {"idx": idx, "name": name, "division": div["name"], "level": lv["levelName"],
                        "teamGb": div["code"], "levelCode": lv["levelCode"]}
        elif cur.get("level") != lv["levelName"] and not cur.get("levels"):
            cur["levels"] = sorted({cur.get("level") or "", lv["levelName"]} - {""})

    # 종별·체급 라벨은 '가장 최근에 출전한 대회' 기준 — 대회 ID가 큰 것부터 본다.
    # (load 순서가 오래된 대회부터인 경우에도 표시가 과거 종별로 고정되지 않게)
    for gid, d in sorted(collected.items(), key=lambda kv: -int(kv[0]) if str(kv[0]).isdigit() else 0):
        for div in d["divisions"]:
            for lv in div["levels"]:
                for m in lv["matches"]:
                    add(m["left"]["idx"], m["left"]["name"], div, lv)
                    add(m["right"]["idx"], m["right"]["name"], div, lv)
                if gid == featured:
                    for p in lv["players"]:
                        add(p["idx"], p["name"], div, lv)
                        deep.add(p["idx"])
                medals = lv.get("medals") or {}
                recent = (d.get("lastGameDay") or "") >= RECENT_MEDAL_DAYS
                for key in ("gold", "silver"):
                    if recent and medals.get(key, {}).get("idx"):
                        deep.add(medals[key]["idx"])
                for b in (medals.get("bronze", []) or []) if recent else []:
                    if b.get("idx"):
                        deep.add(b["idx"])
    deep |= {i for i in DOGAE_IDS}
    return ids, deep


def enrich_players(ids: dict[str, dict], featured_players: set[str], workers: int = 6,
                   include_all: bool = True) -> dict[str, dict]:
    targets = [k for k in ids if include_all or k in featured_players]
    lock = threading.Lock()
    done = [0]

    def work(idx: str):
        rec = dict(ids[idx])
        try:
            rec["profile"] = fetch_profile(idx)
        except Exception:  # noqa: BLE001
            rec["profile"] = {}
        try:
            rec["total"] = fetch_total(idx)
        except Exception:  # noqa: BLE001
            rec["total"] = {}
        try:
            rec["skills"] = fetch_skills(idx)
        except Exception:  # noqa: BLE001
            rec["skills"] = {"win": [], "loss": [], "empty": True}
        try:
            rec["achievements"] = fetch_gameresults(idx)
        except Exception:  # noqa: BLE001
            rec["achievements"] = []
        try:
            rec["medals"] = fetch_medals(idx)
        except Exception:  # noqa: BLE001
            rec["medals"] = []
        with lock:
            done[0] += 1
            if done[0] % 50 == 0:
                print(f"    선수 {done[0]}/{len(targets)}", flush=True)
        return idx, rec

    out: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for idx, rec in ex.map(work, targets):
            out[idx] = rec
    return out


def build_h2h(collected: dict[str, dict]) -> dict:
    pairs: dict[str, list] = {}
    def key(a: str, b: str) -> str:
        return f"{a}-{b}" if a <= b else f"{b}-{a}"

    for gid, d in collected.items():
        for div in d["divisions"]:
            for lv in div["levels"]:
                for m in lv["matches"]:
                    li, ri = m["left"]["idx"], m["right"]["idx"]
                    if not (li and ri and m["winner"]):
                        continue
                    winner_idx = li if m["winner"] == "L" else ri
                    loser_idx = ri if m["winner"] == "L" else li
                    wname = m["left"]["name"] if m["winner"] == "L" else m["right"]["name"]
                    lname = m["right"]["name"] if m["winner"] == "L" else m["left"]["name"]
                    pairs.setdefault(key(li, ri), []).append({
                        "gid": gid, "tournament": d["name"], "date": m["date"],
                        "level": lv["levelName"], "division": div["name"],
                        "winner": winner_idx, "winnerName": wname,
                        "loser": loser_idx, "loserName": lname,
                        "method": m["method"], "round": m["roundName"],
                    })
    for v in pairs.values():
        v.sort(key=lambda x: x["date"], reverse=True)
    return pairs


# ------------------------------------------------------------- 랭킹 점수(선수 DB Top 20)
# 1승 0패(승률 100%)가 1등으로 올라오지 않도록,
#   전국 엘리트 대회 입상 점수(최근성 가중) 40% + 보정 승률 42% + 경기량 18%
# 에 1~5경기 표본 페널티를 곱해 0~100점으로 만든다. 계산식은 app.js의
# formScore()/smoothedRate()와 같은 규칙을 쓴다.
MEDAL_W = {"금메달": 3, "은메달": 2, "동메달": 1}
# app.js isEliteTournament()와 같은 규칙(v14) — 수집 목록에 없는 과거 대회도 이름으로 판별한다.
ELITE_NOT_NATIONAL = re.compile(r"생활체육|생체|동호인|시장배|시장기|교육감|구청장|군수|KATA|테스트|동아리")
ELITE_REGION = re.compile(r"서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남"
                         r"|제주특별|수원|성남|안양|광명|시흥|파주|하남|화성|과천|김포|남양주|오산|평택"
                         r"|의정부|춘천|청주|천안|전주|창원|포항|구미|호서")
ELITE_REGIONAL_TITLE = re.compile(r"회장기|회장배|시장기|시장배|교육감|지사배|체육대회|체육대축전"
                                  r"|도민체전|기념|체육회장배")
ELITE_QUALIFIER = re.compile(r"선발전|선발대회|예선|평가전|평가대회")
ELITE_FINALS = re.compile(r"전국유도대회|국제유도대회|Jeju\s*cup|연맹전|전국청소년유도선수권"
                          r"|문화체육관광부장관|전국체육고등학교|전국소년체육대회|전국체육대회|YMCA|교보생명"
                          r"|청풍기|양구평화컵|철원컵|김천컵|제주컵|용인대|양평몽양컵|순천만국가정원컵")
ELITE_NATIONAL = re.compile(r"전국|국제|International|Jeju", re.I)


def is_elite_name(nm: str | None) -> bool:
    """전국 엘리트 본선 대회인가 (시·도 회장기·광역시 체육대회·선발전·생활체육 제외).

    v14: 이름 규칙만으로 판별하므로 수집 범위(2025~2026) 밖의 과거(2024년 등)
    전국 대회 입상도 빠지지 않는다."""
    if not nm:
        return False
    nm = re.sub(r"\s+", " ", nm).strip()
    if not nm:
        return False
    if ELITE_NOT_NATIONAL.search(nm):
        return False
    if ELITE_REGION.search(nm) and ELITE_REGIONAL_TITLE.search(nm):
        return False
    if ELITE_QUALIFIER.search(nm) and not re.search(r"겸|및", nm):
        return False
    return bool(ELITE_NATIONAL.search(nm) or ELITE_FINALS.search(nm))


def _recency(date_str: str) -> float:
    if not date_str:
        return 0.35
    try:
        d = datetime.fromisoformat(date_str[:10]).date()
    except Exception:  # noqa: BLE001
        return 0.35
    days = (datetime.now(KST).date() - d).days
    if days <= 365:
        return 1.0
    if days <= 730:
        return 0.65
    return 0.35


def past_meta(name: str, year: str | int | None) -> dict:
    """수집 목록에 없는 과거 대회의 가상 항목 (app.js pastTournament())."""
    ym = re.search(r"(20\d\d)", name or "")
    y = (ym.group(1) if ym else str(year or ""))
    return {"name": name, "lastGameDay": f"{y}-07-01" if y else "", "year": y or None}


def elite_form(detail: dict | None, tmeta: dict[str, dict], tname: dict[str, dict]) -> float:
    """상세 파일의 입상 이력 → 전국 엘리트 대회만 0~1 점수 (app.js formScore().norm)."""
    if not detail:
        return 0.0
    pts = 0.0
    for m in detail.get("med") or []:
        w = MEDAL_W.get(m.get("r"))
        if not w:
            continue
        t = tmeta.get(str(m.get("g"))) if m.get("g") else tname.get(m.get("n") or "")
        if not t:
            # 수집 목록에 없는 과거 대회 — 이름 규칙으로 전국 엘리트만 인정
            if is_elite_name(m.get("n")) and not re.search(r"생활체육|동호인", (m.get("d") or "") + " " + (m.get("n") or "")):
                t = past_meta(m.get("n") or "", m.get("y"))
            else:
                continue
        elif not is_elite_name(t.get("name")):
            continue
        if re.search(r"생활체육|동호인", (m.get("d") or "") + " " + (m.get("n") or "")):
            continue
        date = t.get("lastGameDay") or (f"{m.get('y')}-07-01" if m.get("y") else "")
        pts += w * _recency(date)
    for a in detail.get("ach") or []:
        if a.get("r") in MEDAL_W or not re.search(r"8강|16강", a.get("r") or ""):
            continue
        t = tname.get(a.get("n") or "")
        if not t:
            if not is_elite_name(a.get("n")):
                continue
            t = past_meta(a.get("n") or "", a.get("y"))
        elif not is_elite_name(t.get("name")):
            continue
        pts += 0.15 * _recency(t.get("lastGameDay") or (f"{a.get('y')}-07-01" if a.get("y") else ""))
    return 1 - math.exp(-pts / 4) if pts > 0 else 0.0


def rank_score(entry: dict, form: float) -> float:
    w, l = entry.get("w"), entry.get("l")
    games = (w or 0) + (l or 0)
    rate = ((w + 2) / (w + l + 6)) if (w is not None and l is not None) else 0.25
    vol = 1 - math.exp(-games / 14)
    sample = 0.5 + 0.5 * min(1.0, games / 6)   # 1~5경기 표본은 하위 배치
    return round(100 * (0.40 * form + 0.42 * rate + 0.18 * vol) * sample, 1)


def _placeholder_side(side: dict | None) -> bool:
    """대진표 자리표시자(불참자·미출전·미정)인가"""
    nm = str((side or {}).get("name") or "").strip()
    return nm.startswith("불참") or nm.startswith("미출전") or nm == "미정"


def _real_match(m: dict) -> bool:
    """실제로 치른 경기인가 — 부전(자동 진출)·자리표시자 경기는 제외.

    v22 — bye 표시가 정확해졌으므로(양쪽 실제 선수 + 승자가 있으면 bye 아님) 부전 문구는
    실제 대진에서도 나온다. 다만 시즌 전적 집계(season_rank_stats)는 기권승을 빼는 기존 기준을
    그대로 두기 위해 여기서는 method 문구까지 본다. 메달 판정은 이 함수 없이 bye·자리표시자로 한다.
    """
    if not m or m.get("bye") or not m.get("winner"):
        return False
    if _placeholder_side(m.get("left")) or _placeholder_side(m.get("right")):
        return False
    return "부전" not in str(m.get("method") or "")


def elite_player_ids(tindex: list[dict]) -> set[str]:
    """생활체육 전적만 있는 선수를 가려내기 위한 '엘리트 선수' 집합.

    전국 엘리트 대회(is_elite_name) 대진에 출전했거나, 상세 파일의 입상·성적에
    전국 엘리트 대회 기록이 있으면 엘리트 선수로 본다. 생활체육부(종별명에 '생활체육')와
    생활체육 대회 기록만 있는 선수는 여기에 들어오지 않는다.
    """
    elite: set[str] = set()
    for t in tindex:
        if not is_elite_name(t.get("name")):
            continue
        for dv in t.get("divisions") or []:
            code = dv.get("code")
            if not code or ELITE_NOT_NATIONAL.search(dv.get("name") or ""):
                continue
            path = os.path.join(DATA, "matches", str(t["id"]), f"{code}.json")
            if not os.path.exists(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:  # noqa: BLE001
                continue
            for lv in (d.get("division") or {}).get("levels") or []:
                if ELITE_NOT_NATIONAL.search(lv.get("levelName") or ""):
                    continue
                for p in lv.get("players") or []:
                    if p.get("idx"):
                        elite.add(str(p["idx"]))
                for m in lv.get("matches") or []:
                    for side in ("left", "right"):
                        i = (m.get(side) or {}).get("idx")
                        if i and not _placeholder_side(m.get(side)):
                            elite.add(str(i))
    # 상세 파일의 입상·성적에 남은 전국 엘리트 대회 기록
    tmeta = {str(t["id"]): t for t in tindex}
    det_dir = os.path.join(DATA, "player")
    if os.path.isdir(det_dir):
        for name in os.listdir(det_dir):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(det_dir, name), encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:  # noqa: BLE001
                continue
            idx = str(d.get("i") or name[:-5])
            if idx in elite:
                continue
            for m in d.get("med") or []:
                g = str(m.get("g")) if m.get("g") else ""
                nm = (tmeta.get(g) or {}).get("name") or m.get("n")
                if is_elite_name(nm):
                    elite.add(idx)
                    break
            else:
                for a in d.get("ach") or []:
                    if is_elite_name(a.get("n")):
                        elite.add(idx)
                        break
    return elite


# 대한유도회 공인 엘리트 정규 체급 — 생활체육·시·도 대회에서 생긴 비공인 체급은 랭킹에서 제외한다.
ELITE_LEVELS = {
    "21001": ["-45kg", "-48kg", "-51kg", "-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "+90kg"],
    "21002": ["-42kg", "-45kg", "-48kg", "-52kg", "-57kg", "-63kg", "-70kg", "+70kg"],
    "31001": ["-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "-100kg", "+100kg"],
    "31002": ["-48kg", "-52kg", "-57kg", "-63kg", "-70kg", "-78kg", "+78kg"],
    "11001": ["-32kg", "-36kg", "-42kg", "-48kg", "-54kg", "-60kg", "-66kg", "+66kg"],
    "11002": ["-32kg", "-36kg", "-42kg", "-48kg", "-54kg", "+54kg"],
    "41001": ["-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "-100kg", "+100kg"],
    "51001": ["-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "-100kg", "+100kg"],
    "51003": ["-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "-100kg", "+100kg"],
    "41002": ["-48kg", "-52kg", "-57kg", "-63kg", "-70kg", "-78kg", "+78kg"],
    "51002": ["-48kg", "-52kg", "-57kg", "-63kg", "-70kg", "-78kg", "+78kg"],
    "51004": ["-48kg", "-52kg", "-57kg", "-63kg", "-70kg", "-78kg", "+78kg"],
    "21011": ["-45kg", "-48kg", "-51kg", "-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "+90kg"],
    "21012": ["-45kg", "-48kg", "-51kg", "-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "+90kg"],
    "21013": ["-45kg", "-48kg", "-51kg", "-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "+90kg"],
    "21014": ["-45kg", "-48kg", "-51kg", "-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "+90kg"],
    "31011": ["-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "-100kg", "+100kg"],
    "31012": ["-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "-100kg", "+100kg"],
    "31013": ["-55kg", "-60kg", "-66kg", "-73kg", "-81kg", "-90kg", "-100kg", "+100kg"],
    "11015": ["-32kg", "-36kg", "-42kg", "-48kg", "-54kg", "-60kg", "-66kg", "+66kg"],
    "11016": ["-32kg", "-36kg", "-42kg", "-48kg", "-54kg", "+54kg"],
}


# 종별 코드 → 학교급. 초등부 랭킹에 중학생이, 중학부 랭킹에 초등학생이 섞이지 않게
# 소속 학교급과 어긋나는 기록은 그 종별 랭킹에서 빼는 안전장치에 쓴다.
DIV_SCHOOL = {
    "11001": "elem", "11002": "elem", "11015": "elem", "11016": "elem",
    "21001": "mid", "21002": "mid", "21011": "mid", "21012": "mid",
    "21013": "mid", "21014": "mid",
    "31001": "high", "31002": "high", "31011": "high", "31012": "high", "31013": "high",
}


def school_kind(team: str | None) -> str:
    """소속명에서 학교급을 읽는다 — '초등학교'|'중학교'|'고등학교'. 클럽·체육관·시청 등은 ''."""
    t = re.sub(r"\s+", "", team or "")
    if "초등학교" in t:
        return "elem"
    if "중고등학교" in t or "중·고등학교" in t or "중고교" in t:
        return ""            # 중·고 통합교는 학년을 알 수 없어 제한하지 않는다
    if "중학교" in t:
        return "mid"
    if "고등학교" in t:
        return "high"
    return ""


def school_ok(code: str, team: str | None) -> bool:
    """종별 학교급과 소속 학교급이 어긋나면 False.

    스포츠다이어리 프로필의 종별(tg)이 실제 출전 종별과 다르게 잡히거나(예: 삼양초등학교
    박도윤이 남자중학부로 표기) 초등학생이 중학부 대회에 이름을 올린 경우에도, 초·중·고
    랭킹이 서로 섞이지 않게 막는다. 소속이 클럽·체육관 등이면 판단하지 않고 통과시킨다.
    """
    want = DIV_SCHOOL.get(str(code))
    if not want:
        return True
    got = school_kind(team)
    return (not got) or got == want


def division_names(tindex: list[dict]) -> dict[str, str]:
    """종별 코드 → 종별 이름 (예: 21001 → 남자중학부). 시즌 기록으로 종별을 바로잡을 때 쓴다."""
    out: dict[str, str] = {}
    for t in tindex:
        for dv in t.get("divisions") or []:
            code, name = dv.get("code"), dv.get("name")
            if code and name:
                out.setdefault(str(code), name)
    return out


# ------------------------------------------------------------ 공식 입상 랭킹 수집
# 스포츠다이어리 전산망의 공식 입상 랭킹(대회별 메달 금·은·동 합산 순위)을 그대로 받아 온다.
# 로그인 없이 동작하며, 초등부/중학부 종별이 API에서 이미 분리되어 있어 랭킹이 섞이지 않는다.
RANK_DIVISIONS = [
    ("11001", "남자초등부"), ("11002", "여자초등부"),
    ("21001", "남자중학부"), ("21002", "여자중학부"),
    ("31001", "남자고등부"), ("31002", "여자고등부"),
    ("41001", "남자대학부"), ("41002", "여자대학부"),
    ("51001", "남자일반부"), ("51002", "여자일반부"),
]
RANK_TTL = 1800          # 30분 주기 실행에서 중복 호출만 줄이는 정도


def fetch_medal_rank_levels(div_code: str) -> dict[str, str]:
    """종별의 체급 선택 목록 — {체급명: Level 코드} (예: '-48kg' → '21001002')."""
    txt = post_form("/M_Player/Ajax/Record-Search-LevelGubun.asp", {"Level": div_code},
                    "/M_Player/Analysis/record-srch-winner.asp", ttl=86400)
    out: dict[str, str] = {}
    for val, nm in re.findall(r"<option value='(\d+)'>([^<]+)</option>", txt):
        out.setdefault(unescape(nm).strip(), val)
    return out


def parse_medal_rank(html: str) -> list[dict]:
    """record-medal-rank.asp 응답(HTML 표) → [{r,i,n,t,g,s,b}].

    공동 순위(예: 4, 4, 6)를 그대로 살리고, 선수IDX는 onclick의 아스키 16진 문자열을
    풀어 쓴다('3238383837' → '28887').
    """
    rows: list[dict] = []
    for tr in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(cells) < 5:
            continue
        rank = re.sub(r"<[^>]+>", "", cells[0]).strip()
        if not rank.isdigit():
            continue
        nm = re.search(r"<p>(.*?)</p>", cells[1], re.S)
        tm = re.search(r"<span>(.*?)</span>", cells[1], re.S)
        hx = re.search(r"'([0-9A-Fa-f]{6,})'", cells[1])
        idx = ""
        if hx:
            try:
                idx = bytes.fromhex(hx.group(1)).decode("ascii")
            except (ValueError, UnicodeDecodeError):
                idx = ""

        def num(x: str) -> int:
            v = re.sub(r"[^\d]", "", re.sub(r"<[^>]+>", "", x))
            return int(v) if v else 0

        rows.append({"r": int(rank), "i": idx,
                     "n": unescape(nm.group(1)).strip() if nm else "",
                     "t": unescape(tm.group(1)).strip() if tm else "",
                     "g": num(cells[2]), "s": num(cells[3]), "b": num(cells[4])})
    return rows


def _rank_of(name: str, level_code: str, level_name: str,
             sdate: str, edate: str) -> list[dict]:
    txt = post_form("/M_Player/Ajax/record-medal-rank.asp",
                    {"SDate": sdate, "EDate": edate, "GroupGameGb": "", "TeamGb": "",
                     "Level": level_code, "isub_iteamgbNm": name, "isub_ilevelnameNm": level_name},
                    "/M_Player/Analysis/record-srch-winner.asp", ttl=RANK_TTL)
    return parse_medal_rank(txt)


def sync_rankings(year: int, workers: int = 8) -> dict:
    """공식 입상 랭킹(2026 시즌) 수집 → data/rankings.json.

    종별(10개) × 공인 정규 체급을 병렬로 받는다. 일부 종별이 실패해도 기존 파일의
    해당 종별은 남기고, 내용이 바뀐 경우에만 파일을 다시 쓴다(불필요한 커밋 방지).
    """
    sdate, edate = f"{year}-01-01", f"{year}-12-31"
    path = os.path.join(DATA, "rankings.json")
    old: dict = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
        except Exception:  # noqa: BLE001
            old = {}
    old_divs = (old.get("divisions") or {}) if old.get("season") == year else {}
    merged: dict = dict(old_divs)

    def one(item):
        div, name = item
        try:
            codes = fetch_medal_rank_levels(div)
        except Exception as e:  # noqa: BLE001
            return div, name, None, str(e)
        prev = ((old_divs.get(div) or {}).get("levels") or {})
        levels: dict = {}
        err = ""
        for lvn in ELITE_LEVELS.get(div, []):
            code = codes.get(lvn)
            if not code:
                continue
            try:
                levels[lvn] = {"code": code,
                               "rows": _rank_of(name, code, lvn, sdate, edate)}
            except Exception as e:  # noqa: BLE001
                err = str(e)
                if lvn in prev:          # 이번에 실패한 체급은 지난번 자료를 남긴다
                    levels[lvn] = prev[lvn]
        return div, name, levels, err

    ok = 0
    total = 0
    with ThreadPoolExecutor(max_workers=max(2, workers)) as ex:
        for div, name, levels, err in ex.map(one, RANK_DIVISIONS):
            if levels:
                merged[div] = {"name": name, "levels": levels}
                ok += 1
                total += sum(len(v.get("rows") or []) for v in levels.values())
                print(f"    · 공식 랭킹 {name} {len(levels)}체급 "
                      f"{sum(len(v.get('rows') or []) for v in levels.values())}줄", flush=True)
            else:
                print(f"    ! 공식 랭킹 {name} 실패 — 기존 자료 유지 ({err})", flush=True)

    out = {"updatedAt": datetime.now(KST).isoformat(timespec="seconds"),
           "season": year, "sdate": sdate, "edate": edate,
           "source": "스포츠다이어리 유도 전산망 공식 입상 랭킹 (record-medal-rank.asp)",
           "divisions": merged}
    changed = (json.dumps(merged, sort_keys=True, ensure_ascii=False)
               != json.dumps(old_divs, sort_keys=True, ensure_ascii=False)
               or old.get("season") != year)
    if changed:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"[i] 공식 랭킹 {ok}/{len(RANK_DIVISIONS)} 종별 · {total}줄 "
          f"({'갱신' if changed else '변동 없음 — 파일 유지'})", flush=True)
    return out


def season_rank_stats(tindex: list[dict], season: int) -> dict[str, dict]:
    """당해 시즌(season) 전국 엘리트 대회만의 '종별+체급별' 전적·경기 수·입상 점수.

    랭킹은 '그해 전국 엘리트 성적'으로만 매긴다. 2025년 이전 대회와
    생활체육·시·도 대회(대회명·종별명에 생활체육 포함)는 빠진다.
    한 선수가 시즌 중 여러 체급·여러 종별에 나갔다면 (종별, 체급)마다 따로 집계해
    각 종별·체급 랭킹에 그 기록만으로 독립적으로 오르게 한다.
    종별을 합치면 초등부 -48kg 10승 0패가 중학부 -48kg 랭킹 1위로 올라오므로,
    키를 반드시 '종별코드|체급'으로 분리한다.
    반환: {playerIdx: {"11001|-48kg": {w,l,g,pts,seen}}}
    """
    stats: dict[str, dict] = {}

    def get(i, code, lv) -> dict:
        return stats.setdefault(str(i), {}).setdefault(
            f"{code}|{lv}", {"w": 0, "l": 0, "g": 0, "pts": 0.0, "seen": 0})

    for t in tindex:
        try:
            if int(t.get("year") or 0) != season:
                continue
        except (TypeError, ValueError):
            continue
        if not is_elite_name(t.get("name")):
            continue
        for dv in t.get("divisions") or []:
            code = dv.get("code")
            if not code or ELITE_NOT_NATIONAL.search(dv.get("name") or ""):
                continue
            path = os.path.join(DATA, "matches", str(t["id"]), f"{code}.json")
            if not os.path.exists(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:  # noqa: BLE001
                continue
            for lv in (d.get("division") or {}).get("levels") or []:
                if ELITE_NOT_NATIONAL.search(lv.get("levelName") or ""):
                    continue
                allowed = ELITE_LEVELS.get(str(code))
                if allowed is not None and lv.get("levelName") not in allowed:
                    continue          # 비공인 체급(-52kg 남중 등)은 랭킹 산출에서 제외
                lvname = lv.get("levelName")
                for p in lv.get("players") or []:
                    if p.get("idx") and not _placeholder_side(p):
                        get(p["idx"], code, lvname)["seen"] = 1
                for m in lv.get("matches") or []:
                    if not _real_match(m):
                        continue          # 부전·자리표시자 경기는 전적에 넣지 않는다
                    win = m.get("left") if m["winner"] == "L" else m.get("right")
                    lose = m.get("right") if m["winner"] == "L" else m.get("left")
                    if (win or {}).get("idx"):
                        st = get(win["idx"], code, lvname); st["w"] += 1; st["g"] += 1; st["seen"] = 1
                    if (lose or {}).get("idx"):
                        st = get(lose["idx"], code, lvname); st["l"] += 1; st["g"] += 1; st["seen"] = 1
                medals = lv.get("medals") or {}
                for key, w in (("gold", 3), ("silver", 2)):
                    mm = medals.get(key)
                    if mm and mm.get("idx") and not _placeholder_side(mm):
                        get(mm["idx"], code, lvname)["pts"] += w
                for mm in medals.get("bronze") or []:
                    if mm.get("idx") and not _placeholder_side(mm):
                        get(mm["idx"], code, lvname)["pts"] += 1
    return stats


def season_score(s: dict) -> float:
    """시즌 랭킹 점수 — 시즌 엘리트 입상 40% + 시즌 보정 승률 42% + 시즌 경기량 18%."""
    w, l = s.get("w", 0), s.get("l", 0)
    games = w + l
    rate = ((w + 2) / (w + l + 6)) if games else 0.25
    vol = 1 - math.exp(-games / 14)
    sample = 0.5 + 0.5 * min(1.0, games / 6)
    form = 1 - math.exp(-s.get("pts", 0.0) / 4) if s.get("pts") else 0.0
    return round(100 * (0.40 * form + 0.42 * rate + 0.18 * vol) * sample, 1)


def attach_rank_scores(index: dict[str, dict], tmeta: dict[str, dict],
                       tname: dict[str, dict], elite_ids: set[str] | None = None,
                       season_stats: dict[str, dict] | None = None,
                       divnames: dict[str, str] | None = None) -> None:
    divnames = divnames or {}
    det_dir = os.path.join(DATA, "player")
    for idx, e in index.items():
        detail = None
        path = os.path.join(det_dir, f"{idx}.json")
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    detail = json.load(f)
            except Exception:  # noqa: BLE001
                detail = None
        # rk = 당해 시즌(2026) 전국 엘리트 성적 기준 랭킹 점수 (종별+체급별 + 전체 합산)
        per = (season_stats or {}).get(str(idx)) or {}
        e["rka"] = rank_score(e, elite_form(detail, tmeta, tname))   # 통산(참고용)
        team = e.get("t") or (detail or {}).get("t") or ""
        lvst = {}
        for key, st in per.items():
            if not (st["g"] or st["pts"] or st["seen"]):
                continue
            code = key.split("|", 1)[0]
            if not school_ok(code, team):
                continue      # 소속 학교급과 종별이 어긋나는 기록(원천 오태깅·월반)은 이 종별 랭킹에서 뺀다
            lvst[key] = {"rk": season_score(st), "w": int(st["w"]), "l": int(st["l"]),
                        "g": int(st["g"])}
        e["lvst"] = lvst
        agg = {"w": sum(v["w"] for v in lvst.values()),
               "l": sum(v["l"] for v in lvst.values()),
               "g": sum(v["g"] for v in lvst.values()),
               "pts": sum((per[k] or {}).get("pts", 0) for k in lvst)}
        e["rk"] = season_score(agg) if lvst else 0.0
        e["sw"] = agg["w"]
        e["sl"] = agg["l"]
        # 시즌에 실제로 뛴 종별이 프로필 종별(tg)과 다르면 시즌 표시용 필드(sd·sdiv)를 따로 남긴다.
        # (예: 삼양초등학교 박도윤의 프로필 종별은 '남자중학부'로 잡혔지만
        #  실제 2026 시즌 기록은 남자초등부 -48kg·54kg → 초등부 랭킹에만 오른다)
        # tg·div·lv는 원본 프로필 값 그대로 두고, 화면 라밸과 랭킹 소속만 시즌 기록을 따른다.
        if lvst:
            bydiv: dict[str, dict] = {}
            for key, v in lvst.items():
                c, _, lv = key.partition("|")
                d = bydiv.setdefault(c, {"g": 0, "lv": {}})
                d["g"] += v["g"] or 0
                d["lv"][lv] = d["lv"].get(lv, 0) + (v["g"] or 0)
            src_tg = str(e.get("tg") or (detail or {}).get("tg") or "")
            dom = max(bydiv.items(),
                      key=lambda kv: (kv[1]["g"], 1 if kv[0] == src_tg else 0))[0]
            if dom != src_tg:
                e["sd"] = dom
                if divnames.get(dom):
                    e["sdiv"] = divnames[dom]
                e["slv"] = max(bydiv[dom]["lv"].items(), key=lambda kv: (kv[1], kv[0]))[0]
        # 당해 시즌 전국 엘리트 출전 기록이 없으면 랭킹 Top 20 후보에서 빠진다
        if season_stats is not None:
            e["el"] = 1 if lvst else 0
        elif elite_ids is not None:
            e["el"] = 1 if str(idx) in elite_ids else 0


def _iter_levels(d: dict):
    """수집본(대회 dict)의 모든 종별·체급 — 파일 로더(division)와 수집본(divisions) 둘 다 지원"""
    for dv in (d.get("divisions") or ([d["division"]] if d.get("division") else [])):
        for lv in dv.get("levels") or []:
            yield dv, lv


def tournament_sdate(d: dict) -> str:
    """대회 시작일 — 수집된 경기 날짜의 최솟값(없으면 체급 편성일, 그것도 없으면 마지막 경기일).

    앱의 '대회 전 기준(as-of)' 예측이 이 날짜 이전 기록만 쓰도록 자르는 기준이다.
    """
    days = []
    for _dv, lv in _iter_levels(d):
        for m in lv.get("matches") or []:
            if m.get("date"):
                days.append(str(m["date"])[:10])
        if lv.get("drawDay"):
            days.append(str(lv["drawDay"])[:10])
    if days:
        return min(days)
    return str(d.get("lastGameDay") or "")[:10]


def _is_placeholder_name(nm: str | None) -> bool:
    return bool(nm) and ("불참" in nm or "미출전" in nm)


def build_tours(collected: dict) -> dict:
    """선수별 '대회 단위' 전적·입상 — as-of 예측의 핵심 메타.

    반환: {idx: [[gid, 승, 패, 입상코드], ...]}  (입상 3=금 2=은 1=동 0=없음, 대회 시작일 순)
    경기 로그(수집 대회)만 세므로 전산망 '통산 전적'(2023~)보다 작다 — 앱은 이를
    '수집 대회 기준'으로 표기한다. 같은 라운드·슬롯에 기록이 중복된 행은 한 번만 센다.
    """
    rows: dict[str, dict[str, list[int]]] = {}

    def row(idx: str, gid: str) -> list[int]:
        return rows.setdefault(str(idx), {}).setdefault(str(gid), [0, 0, 0])

    for gid, d in collected.items():
        for _dv, lv in _iter_levels(d):
            seen = set()
            for m in lv.get("matches") or []:
                if not m.get("winner") or m.get("bye"):
                    continue
                L, R = m.get("left") or {}, m.get("right") or {}
                if not L.get("idx") or not R.get("idx"):
                    continue
                if _is_placeholder_name(L.get("name")) or _is_placeholder_name(R.get("name")):
                    continue
                key = (m.get("round"), m.get("matchIndex"), L.get("idx"), R.get("idx"))
                if key in seen:
                    continue
                seen.add(key)
                w, l = (L["idx"], R["idx"]) if m["winner"] == "L" else (R["idx"], L["idx"])
                row(w, gid)[0] += 1
                row(l, gid)[1] += 1
            medals = lv.get("medals") or {}
            for side, code in (("gold", 3), ("silver", 2), ("bronze", 1)):
                got = medals.get(side)
                for p in (got if isinstance(got, list) else ([got] if got else [])):
                    if p and p.get("idx"):
                        r = row(p["idx"], gid)
                        r[2] = max(r[2], code)

    # 대회 시작일 순으로 정렬해 두면 앱·테스트에서 다루기 쉽다
    sdates = {gid: tournament_sdate(d) for gid, d in collected.items()}
    out = {}
    for idx, per in rows.items():
        out[idx] = [[g, per[g][0], per[g][1], per[g][2]]
                    for g in sorted(per, key=lambda g: (sdates.get(g) or "", g))]
    return out


def build_vids(collected: dict) -> dict[str, list[dict]]:
    """선수별 '최근 실제 시합 영상' 최대 3건 — 최신 경기부터.

    반환 {idx: [{"g": 대회ID, "r": 라운드, "d": 날짜, "o": 상대이름, "v": "ID@초"}, …]}
    부전·불참·자리표시자 경기와 영상이 없는 경기는 제외한다.
    """
    rows: dict[str, list[dict]] = {}
    for gid, d in collected.items():
        for _dv, lv in _iter_levels(d):
            for m in lv.get("matches") or []:
                if not m.get("vid") or not m.get("winner") or m.get("bye"):
                    continue
                L, R = m.get("left") or {}, m.get("right") or {}
                if not L.get("idx") or not R.get("idx"):
                    continue
                if _is_placeholder_name(L.get("name")) or _is_placeholder_name(R.get("name")):
                    continue
                for me, opp in ((L, R), (R, L)):
                    rows.setdefault(str(me["idx"]), []).append({
                        "g": str(gid), "r": m.get("roundName") or "", "d": m.get("date") or "",
                        "o": opp.get("name") or "", "v": m["vid"],
                    })
    out: dict[str, list[dict]] = {}
    for idx, arr in rows.items():
        # 같은 경기가 두 번 들어가지 않게(영상 링크 기준) 제거하고 최신순으로
        uniq, seen = [], set()
        for x in sorted(arr, key=lambda x: (x["d"], x["g"].zfill(6)), reverse=True):
            k = (x["v"], x["g"])
            if k in seen:
                continue
            seen.add(k)
            uniq.append(x)
        out[idx] = uniq[:3]
    return out


def apply_vids(det_dir: str, vids: dict) -> int:
    """선수 상세 파일에 최근 시합 영상(vids)을 반영한다 — 바뀐 파일만 다시 쓴다."""
    n = 0
    for name in sorted(os.listdir(det_dir)) if os.path.isdir(det_dir) else []:
        if not name.endswith(".json"):
            continue
        idx = name[:-5]
        want = vids.get(idx)
        if not want:
            continue
        fp = os.path.join(det_dir, name)
        try:
            with open(fp, encoding="utf-8") as f:
                detail = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        if detail.get("vids") == want:
            continue
        detail["vids"] = want
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(detail, f, ensure_ascii=False, separators=(",", ":"))
        n += 1
    return n


def backfill_videos(only: set[str] | None = None, workers: int = 8,
                    ttl: float = 86400, budget_s: int = 900) -> tuple[int, int]:
    """이미 저장된 대회 JSON에 실제 시합 영상(vid)을 채워 넣는다.

    영상 정보 엔드포인트는 v27 이전 수집본에 없으므로, 경기 결과(GGameResultList)의
    recordVideoSeq를 기준으로 영상이 있는 경기만 다시 묻고 matches에 vid를 붙인다.
    반환 (영상이 새로 붙은 경기 수, 다시 쓴 대회 파일 수).
    """
    t0 = time.time()
    base = os.path.join(DATA, "matches")
    added = written = 0
    for gid in sorted(os.listdir(base) if os.path.isdir(base) else []):
        if not gid.isdigit() or (only and gid not in only):
            continue
        pdir = os.path.join(base, gid)
        if not os.path.isdir(pdir):
            continue
        for fp in sorted(os.listdir(pdir)):
            if time.time() - t0 > budget_s:
                print(f"[!] 영상 보강 시간 예산({budget_s}s) 초과 — 다음 실행에서 이어서", flush=True)
                return added, written
            if not fp.endswith(".json"):
                continue
            path = os.path.join(pdir, fp)
            try:
                with open(path, encoding="utf-8") as f:
                    chunk = json.load(f)
            except Exception:  # noqa: BLE001
                continue
            dv = chunk.get("division") or {}
            div = dv.get("code")
            # 종별 코드 끝자리로 성별을 정한다(21001 남중 / 21002 여중)
            sex = "Woman" if str(div or "").endswith("2") else "Man"
            changed = False
            for lv in dv.get("levels") or []:
                rgl = lv.get("rglidx")
                if not rgl:
                    continue
                try:
                    games = fetch_results(gid, div, sex, lv.get("levelCode"), rgl)
                except Exception:  # noqa: BLE001
                    games = []
                if not games:
                    continue
                prev = {int(m["gameNum"]): m["vid"] for m in lv.get("matches") or []
                        if m.get("vid") and m.get("gameNum")}
                vmap = fetch_videos(rgl, games, prev=prev, workers=workers, ttl=ttl)
                if not vmap:
                    continue
                for m in lv.get("matches") or []:
                    v = vmap.get(int(m.get("gameNum") or 0))
                    if not v or m.get("vid") == v:
                        continue
                    if m.get("bye"):
                        continue
                    m["vid"] = v
                    added += 1
                    changed = True
            if changed:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(chunk, f, ensure_ascii=False, separators=(",", ":"))
                written += 1
    print(f"[i] 영상 보강 완료 — vid {added}건 · 파일 {written}개 ({time.time() - t0:.0f}s)", flush=True)
    return added, written


def apply_tours(det_dir: str, tours: dict, only_existing: bool = True) -> int:
    """선수 상세 파일에 tours(대회 단위 전적)를 반영한다 — 바뀐 파일만 다시 쓴다."""
    n = 0
    for name in sorted(os.listdir(det_dir)) if os.path.isdir(det_dir) else []:
        if not name.endswith(".json"):
            continue
        idx = name[:-5]
        fp = os.path.join(det_dir, name)
        try:
            with open(fp, encoding="utf-8") as f:
                detail = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        want = tours.get(idx, [])
        if detail.get("tours") == want:
            continue
        detail["tours"] = want
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(detail, f, ensure_ascii=False, separators=(",", ":"))
        n += 1
    return n


def medal_counts(medals):
    """입상 이력 → 금/은/동 개수"""
    c = {"g": 0, "s": 0, "b": 0}
    for m in medals or []:
        r = m.get("result") or ""
        if "금" in r:
            c["g"] += 1
        elif "은" in r:
            c["s"] += 1
        elif "동" in r:
            c["b"] += 1
    return c


def apply_detail(idx: str, rec: dict, entry: dict, tname: dict, h2h: dict,
                 wm: dict, tours: dict | None = None) -> tuple[dict, bool]:
    """선수 1명의 수집 결과를 색인 항목(entry)에 반영하고 상세 파일 본문을 만든다.

    반환 (detail, ok) — ok=False 면 쓸 만한 자료가 하나도 없어 파일을 쓰지 않는다.
    """
    prof = rec.get("profile") or {}
    total = rec.get("total") or {}
    sk = rec.get("skills") or {}
    medals = rec.get("medals") or []
    acks = rec.get("achievements") or []
    name = prof.get("name") or rec.get("name")
    team = prof.get("team") or ""
    has_any = bool(total.get("games") is not None or medals or sk.get("win") or sk.get("loss")
                   or acks or prof.get("name"))
    if name:
        entry["n"] = name
    entry.update({"t": team or entry.get("t", ""), "b": prof.get("birth") or entry.get("b")})
    if total.get("games") is not None:
        entry.update({"w": total["wins"], "l": total["losses"], "rate": total.get("winRate", 0)})
    mc = medal_counts(medals)
    entry.update({"g": mc["g"], "s": mc["s"], "bz": mc["b"]})
    entry["tw"] = [[x["tech"], x["n"]] for x in sk.get("win", [])[:3]]
    entry["tl"] = [[x["tech"], x["n"]] for x in sk.get("loss", [])[:3]]
    if idx in wm:
        entry["wm"] = wm[idx]

    # 맞대결(상대별 승/패 + 최근 경기)
    mine = {}
    for key, meets in h2h.items():
        a, b = key.split("-")
        if idx not in (a, b):
            continue
        opp = b if a == idx else a
        wins = sum(1 for m in meets if m["winner"] == idx)
        mine[opp] = {
            "w": wins, "l": len(meets) - wins,
            "m": [{"d": m["date"], "g": m["gid"], "t": tname.get(m["gid"], m["tournament"]),
                   "w": m["winner"], "m": m["method"], "r": m["round"], "lv": m["level"]}
                  for m in meets[:5]],
        }

    detail = {
        "i": idx, "n": name, "t": team, "b": prof.get("birth"),
        "div": rec.get("division") or entry.get("div"),
        "lv": rec.get("level") or entry.get("lv"), "tg": rec.get("teamGb") or entry.get("tg"),
        "rec": ({"g": total.get("games"), "w": total.get("wins"), "l": total.get("losses"),
                 "r": total.get("winRate")} if total.get("games") is not None else None),
        "skills": {"win": [[x["tech"], x["n"]] for x in sk.get("win", [])],
                   "loss": [[x["tech"], x["n"]] for x in sk.get("loss", [])],
                   "wt": sk.get("winTotal", 0), "lt": sk.get("lossTotal", 0)},
        "med": [{"g": m.get("gid"), "n": tname.get(m.get("gid"), "") or m.get("name", ""), "r": m.get("result"),
                 "l": m.get("level"), "d": m.get("division"), "y": m.get("year") or ""}
                for m in medals],
        "ach": [{"n": a.get("tournament"), "r": a.get("result"), "l": a.get("level"),
                 "y": a.get("year")} for a in acks],
        "h2h": mine,
        # 대회 단위 전적(대회 전 기준 예측용) — 수집 대회 경기 로그 집계
        "tours": (tours or {}).get(idx, []),
        "syncedAt": datetime.now(KST).isoformat(timespec="seconds"),
    }
    # 좌/우 기술별 득실점(analysis-match-skill.asp) — 값을 받은 경우에만 키를 넣는다
    lr = rec.get("lr") or {}
    if lr.get("lr_list") or lr.get("lr"):
        detail["lr"] = lr.get("lr") or [0, 0, 0, 0]
        detail["lr_list"] = lr.get("lr_list") or []
    return detail, has_any


def fetch_detail_bundle(idx: str) -> dict:
    """선수 1명 상세 6종(프로필·통산전적·기술·좌우기술·입상·대회성적) — 실패 항목은 None"""
    out: dict[str, object] = {}
    for key, fn in (("profile", fetch_profile), ("total", fetch_total),
                    ("skills", fetch_skills), ("lr", fetch_lr_skills),
                    ("medals", fetch_medals),
                    ("achievements", fetch_gameresults)):
        try:
            out[key] = fn(idx)
            out[key + "_ok"] = True
        except Exception:  # noqa: BLE001
            out[key] = None
            out[key + "_ok"] = False
            with _cache_lock:
                STATS["err"] += 1
    return out


def fill_details(index: dict, tname: dict, h2h: dict, wm: dict, budget_s: int = 1500,
                 max_n: int = 0, workers: int = 8, include_existing: bool = False,
                 tours: dict | None = None) -> int:
    """경기 기록이 있는데 상세 파일이 없는 선수를 채운다.

    Actions 작업 시간이 넘치지 않도록 시간 예산(budget_s) 안에서만 돌고,
    남은 선수는 다음 실행에서 이어서 채운다(파일이 있으면 건너뛴다).
    """
    det_dir = os.path.join(DATA, "player")
    os.makedirs(det_dir, exist_ok=True)
    targets = [i for i in index
               if include_existing or not os.path.exists(os.path.join(det_dir, f"{i}.json"))]

    def wm_wins(i: str) -> int:
        w = (index[i].get("wm") or {}).get("w") or {}
        return sum(w.values()) if w else 0

    # 자료가 많은(= 실제로 여러 경기를 뛴) 선수부터 채운다.
    targets.sort(key=lambda i: (-wm_wins(i), i))
    if max_n:
        targets = targets[:max_n]
    total_n = len(targets)
    if not total_n:
        print("[i] 상세 보충 대상 없음", flush=True)
        return 0
    print(f"[i] 상세 보충 시작 대상 {total_n}명 (예산 {budget_s}s, workers {workers})", flush=True)

    t0 = time.time()
    done = [0]
    written = [0]
    lock = threading.Lock()

    def work(idx: str):
        rec = fetch_detail_bundle(idx)
        entry = index[idx]
        detail, ok = apply_detail(idx, rec, entry, tname, h2h, wm, tours)
        if ok:
            with open(os.path.join(det_dir, f"{idx}.json"), "w", encoding="utf-8") as f:
                json.dump(detail, f, ensure_ascii=False, separators=(",", ":"))
            entry["det"] = 1
        with lock:
            done[0] += 1
            if ok:
                written[0] += 1
            if done[0] % 100 == 0:
                print(f"    {done[0]}/{total_n} (저장 {written[0]}) {time.time() - t0:.0f}s", flush=True)

    with ThreadPoolExecutor(max_workers=max(2, workers)) as ex:
        futs = {ex.submit(work, i) for i in targets}
        for f in futs:
            f.add_done_callback(lambda _f: None)
        for f in futs:
            if time.time() - t0 > budget_s:
                break
        # 남은 작업을 예산까지만 기다린다.
        for f in futs:
            left = budget_s - (time.time() - t0)
            if left <= 0:
                break
            try:
                f.result(timeout=left)
            except Exception:  # noqa: BLE001
                pass
        ex.shutdown(wait=False, cancel_futures=True)
    print(f"[i] 상세 보충 완료 저장 {written[0]}명 / 시도 {done[0]}명 / 대상 {total_n}명 "
          f"({time.time() - t0:.0f}s)", flush=True)
    return written[0]


def backfill_lr(budget_s: int = 240, workers: int = 8, max_n: int = 0,
                refresh: bool = False) -> int:
    """상세 파일에 좌/우 기술(lr)이 없는 선수를 채운다.

    기술·경기 기록이 있는 선수만 대상으로 하고, 경기량이 많은 선수부터 채운다.
    refresh=True 면 이미 lr이 있어도 다시 받는다(기술 기록이 늘어난 선수 갱신용).
    """
    det_dir = os.path.join(DATA, "player")
    if not os.path.isdir(det_dir):
        return 0
    targets: list[tuple[str, int]] = []
    for fn in os.listdir(det_dir):
        if not fn.endswith(".json"):
            continue
        idx = fn[:-5]
        try:
            with open(os.path.join(det_dir, fn), encoding="utf-8") as f:
                d = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        if not refresh and d.get("lr") is not None:
            continue
        sk = d.get("skills") or {}
        if not sk.get("wt") and not sk.get("lt"):
            continue          # 기술 기록이 없으면 좌/우도 없다
        targets.append((idx, -int((d.get("rec") or {}).get("g") or 0)))
    targets.sort(key=lambda x: (x[1], x[0]))
    if max_n:
        targets = targets[:max_n]
    if not targets:
        print("[i] 좌/우 기술 보충 대상 없음", flush=True)
        return 0
    print(f"[i] 좌/우 기술 보충 대상 {len(targets)}명 (예산 {budget_s}s, workers {workers})", flush=True)

    t0 = time.time()
    done = written = failed = 0
    lock = threading.Lock()

    def work(idx: str) -> bool:
        try:
            lr = fetch_lr_skills(idx)
        except Exception:  # noqa: BLE001
            return False
        if lr.get("empty"):
            lr = {"lr": [0, 0, 0, 0], "lr_list": []}
        path = os.path.join(det_dir, f"{idx}.json")
        with lock:
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
            except Exception:  # noqa: BLE001
                return False
            d["lr"] = lr.get("lr") or [0, 0, 0, 0]
            d["lr_list"] = lr.get("lr_list") or []
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
        return True

    with ThreadPoolExecutor(max_workers=max(2, workers)) as ex:
        futs = {ex.submit(work, i): i for i, _ in targets}
        for f in futs:
            left = budget_s - (time.time() - t0)
            if left <= 0:
                break
            try:
                ok = f.result(timeout=left)
            except Exception:  # noqa: BLE001
                ok = False
            done += 1
            if ok:
                written += 1
            else:
                failed += 1
            if done % 200 == 0:
                print(f"    {done}/{len(targets)} (저장 {written} 실패 {failed}) "
                      f"{time.time() - t0:.0f}s", flush=True)
        ex.shutdown(wait=False, cancel_futures=True)
    print(f"[i] 좌/우 기술 보충 완료 저장 {written}명 / 시도 {done}명 / 실패 {failed}명 "
          f"(대상 {len(targets)}명, {time.time() - t0:.0f}s)", flush=True)
    return written


def quick_targets(days: int) -> set[str]:
    """--quick 대상: 최근 `days`일 안에 경기가 있었던 대회 + meta.featured.

    진행 중인 대회(와 방금 끝난 대회)만 다시 받아 30분 주기 실행을 가볍게 유지한다.
    """
    out: set[str] = set()
    now = datetime.now(KST)
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    path = os.path.join(DATA, "tournaments.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                for t in json.load(f):
                    if (t.get("lastGameDay") or "") >= cutoff:
                        out.add(str(t["id"]))
        except Exception as e:  # noqa: BLE001
            print(f"  ! tournaments.json 읽기 실패 {e}", flush=True)
    mpath = os.path.join(DATA, "meta.json")
    if os.path.exists(mpath):
        try:
            with open(mpath, encoding="utf-8") as f:
                feat = json.load(f).get("featured")
            if feat:
                out.add(str(feat))
        except Exception:  # noqa: BLE001
            pass
    return out


def _load_all_tournaments() -> dict[str, dict]:
    """저장된 모든 대회 파일을 읽어 수집본과 같은 모양으로 돌려준다(영상 보강 후 재계산용)."""
    out: dict[str, dict] = {}
    base = os.path.join(DATA, "matches")
    for name in sorted(os.listdir(base) if os.path.isdir(base) else []):
        gid = name[:-5] if name.endswith(".json") else name
        if not gid.isdigit():
            continue
        d = load_prev(gid)
        if d:
            out[str(gid)] = d
    return out


def _apply_index_vv(vids: dict) -> int:
    """players.json 각 선수에 최근 시합 영상 1건을 경량으로 남긴다.
    `vv = [대회ID, 라운드, 날짜, 'ID@초']` — 앱의 1:1 카드·선수 상세가 상세 파일을
    기다리지 않고 바로 버튼을 그릴 수 있게(players.json 용량은 한 건으로 제한)."""
    path = os.path.join(DATA, "players.json")
    if not os.path.exists(path):
        return 0
    try:
        with open(path, encoding="utf-8") as f:
            index = json.load(f)
    except Exception:  # noqa: BLE001
        return 0
    n = 0
    for idx, entry in index.items():
        arr = vids.get(idx) or []
        want = ([arr[0]["g"], arr[0]["r"], arr[0]["d"], arr[0]["v"]] if arr else None)
        if want is None:
            if "vv" in entry:
                entry.pop("vv", None)
                n += 1
            continue
        if entry.get("vv") != want:
            entry["vv"] = want
            n += 1
    if n:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    print(f"[i] players.json vv {n}명 갱신", flush=True)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="오래된 대회까지 다시 수집")
    ap.add_argument("--quick", action="store_true",
                    help="진행 중·최근 대회만 빠르게 증분 수집(30분 주기 실행용). 선수 상세 갱신은 생략")
    ap.add_argument("--quick-days", type=int, default=7,
                    help="--quick 대상: 최근 N일 안에 경기가 있었던 대회")
    ap.add_argument("--level-workers", type=int, default=1,
                    help="한 대회의 체급(대진·결과)을 동시에 받는 수(빠른 모드에서 크게)")
    ap.add_argument("--no-player-stats", action="store_true", help="선수 상세 수집 생략(빠른 갱신)")
    ap.add_argument("--players", type=int, default=0, help="선수 상세 수집 최대 인원(0=전체)")
    ap.add_argument("--skip-collect", action="store_true", help="대회 수집을 건너뛰고 저장된 JSON으로 선수만 갱신")
    ap.add_argument("--refresh-days", type=int, default=45, help="최근 N일 내 경기가 있는 대회는 다시 수집")
    ap.add_argument("--only", default="", help="쉼표로 지정한 대회 ID만 수집(예: 529,527)")
    ap.add_argument("--no-index", action="store_true", help="대회 파일만 갱신하고 색인(tournaments/players/meta)은 쓰지 않음")
    ap.add_argument("--workers", type=int, default=8, help="선수 상세 수집 동시 요청 수")
    ap.add_argument("--player-max-age", type=float, default=168,
                    help="선수 상세를 재사용할 최대 나이(시간)")
    ap.add_argument("--featured-max-age", type=float, default=3,
                    help="현재 대회 출전자 상세를 다시 받는 최소 간격(시간)")
    ap.add_argument("--fill-details", action="store_true",
                    help="상세 파일이 없는 선수(경기 기록 보유)를 시간 예산 안에서 채운다")
    ap.add_argument("--detail-budget", type=int, default=1500,
                    help="--fill-details 시간 예산(초). Actions 60분 제한 안에서 끝나게")
    ap.add_argument("--detail-max", type=int, default=0,
                    help="--fill-details 1회 최대 인원(0=예산까지)")
    ap.add_argument("--cache-days", type=float, default=0,
                    help="이미 받은 응답을 재사용할 최대 일수(대량 보충 시 서버 부담 완화)")
    ap.add_argument("--details-only", action="store_true",
                    help="대회·선수 재수집 없이 상세 파일 보충만 한다(--fill-details 포함)")
    ap.add_argument("--rewrite-details", action="store_true",
                    help="이미 있는 상세 파일까지 다시 만든다(캐시 사용, 스키마 보강용)")
    ap.add_argument("--rank-only", action="store_true",
                    help="대회·선수 재수집 없이 players.json의 랭킹 점수·엘리트 여부만 다시 계산")
    ap.add_argument("--lr-backfill", action="store_true",
                    help="상세 파일에 좌/우 기술(lr)이 없는 선수를 시간 예산 안에서 채운다")
    ap.add_argument("--lr-budget", type=int, default=240,
                    help="--lr-backfill 시간 예산(초)")
    ap.add_argument("--lr-refresh", action="store_true",
                    help="--lr-backfill: 이미 있는 선수도 다시 받는다(기술 기록 증분 반영)")
    ap.add_argument("--videos-backfill", action="store_true",
                    help="저장된 대회 JSON에 실제 시합 영상(vid)만 채워 넣는다")
    ap.add_argument("--video-budget", type=int, default=900,
                    help="--videos-backfill 시간 예산(초)")
    ap.add_argument("--video-ttl", type=int, default=86400,
                    help="--videos-backfill: 영상 응답 재사용 시간(초)")
    args = ap.parse_args()

    if args.videos_backfill:
        only_v = {x.strip() for x in args.only.split(",") if x.strip()} or None
        backfill_videos(only=only_v, workers=max(2, args.workers),
                        ttl=args.video_ttl, budget_s=args.video_budget)
        # 영상만 붙인 경우에도 선수 상세의 vids·players.json의 vv는 다시 맞춰 둔다
        vids = build_vids(_load_all_tournaments())
        det_dir = os.path.join(DATA, "player")
        n_det = apply_vids(det_dir, vids)
        if n_det:
            print(f"[i] 선수 상세 vids {n_det}명 갱신", flush=True)
        _apply_index_vv(vids)
        return

    if args.lr_backfill:
        os.makedirs(DATA, exist_ok=True)
        backfill_lr(budget_s=args.lr_budget, workers=max(2, args.workers),
                    refresh=args.lr_refresh)
        return

    # 스포츠다이어리 공식 입상 랭킹(종별·체급별 2026 시즌) — 모든 모드에서 가볍게 갱신한다.
    # 실패해도 수집·배포는 그대로 진행하고 기존 data/rankings.json을 쓴다.
    try:
        rank_year = datetime.now(KST).year
        mpath = os.path.join(DATA, "meta.json")
        if os.path.exists(mpath):
            try:
                with open(mpath, encoding="utf-8") as f:
                    rank_year = int(json.load(f).get("season") or rank_year)
            except Exception:  # noqa: BLE001
                pass
        sync_rankings(rank_year, workers=max(2, args.workers))
    except Exception as e:  # noqa: BLE001
        print(f"  ! 공식 랭킹 갱신 실패 — 기존 파일 유지: {e}", flush=True)

    if args.rank_only:
        with open(os.path.join(DATA, "tournaments.json"), encoding="utf-8") as f:
            tindex = json.load(f)
        with open(os.path.join(DATA, "players.json"), encoding="utf-8") as f:
            index = json.load(f)
        tmeta = {str(t["id"]): {"name": t["name"], "lastGameDay": t.get("lastGameDay")} for t in tindex}
        tname_map = {t["name"]: {"name": t["name"], "lastGameDay": t.get("lastGameDay")}
                     for t in tindex}
        season = max((int(t.get("year") or 0) for t in tindex), default=0)
        sstats = season_rank_stats(tindex, season)
        divnames = division_names(tindex)
        attach_rank_scores(index, tmeta, tname_map, season_stats=sstats, divnames=divnames)
        with open(os.path.join(DATA, "players.json"), "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
        # meta.json에도 시즌 연도를 남겨 앱이 "2026 시즌 랭킹"으로 표시하게 한다
        mpath = os.path.join(DATA, "meta.json")
        if os.path.exists(mpath):
            try:
                with open(mpath, encoding="utf-8") as f:
                    meta = json.load(f)
                meta["season"] = season
                with open(mpath, "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False, indent=1)
            except Exception:  # noqa: BLE001
                pass
        print(f"[i] --rank-only 완료({season} 시즌): players={len(index)} "
              f"시즌 엘리트={sum(1 for e in index.values() if e.get('el'))} "
              f"시즌 기록 없음={sum(1 for e in index.values() if not e.get('el'))}", flush=True)
        return

    global CACHE_TTL_FLOOR
    if args.quick:
        args.no_player_stats = True
        args.fill_details = False
        args.refresh_days = args.quick_days
        qonly = quick_targets(args.quick_days)
        if not qonly:
            print("[i] --quick: 진행 중인 대회가 없습니다 — 건너뜁니다", flush=True)
            return
        args.only = ",".join(sorted(qonly, key=lambda x: -int(x) if x.isdigit() else 0))
        print(f"[i] --quick 대상 대회: {args.only}", flush=True)
    if args.details_only:
        args.skip_collect = True
        args.no_player_stats = True
        args.fill_details = True
    if args.rewrite_details:
        args.fill_details = True
    if args.cache_days > 0:
        CACHE_TTL_FLOOR = args.cache_days * 86400

    os.makedirs(DATA, exist_ok=True)
    t0 = time.time()
    only = {x.strip() for x in args.only.split(",") if x.strip()} or None
    if args.skip_collect:
        collected = {}
        mdir = os.path.join(DATA, "matches")
        for name in sorted(os.listdir(mdir)):
            fp = os.path.join(mdir, name)
            if name.endswith(".json"):
                with open(fp, encoding="utf-8") as f:
                    d = json.load(f)
                collected[d["id"]] = d
            elif os.path.isdir(fp):
                d = load_prev(name)
                if d:
                    collected[d["id"]] = d
    else:
        collected = collect_all(refresh_recent_days=args.refresh_days, skip_old=not args.full, only=only,
                                level_workers=max(1, args.level_workers))
    # 일부 대회만 수집했어도 색인은 전체 대회 기준으로 다시 만든다.
    if only:
        mdir = os.path.join(DATA, "matches")
        for name in sorted(os.listdir(mdir)):
            gid = name[:-5] if name.endswith(".json") else name
            if gid in collected or not (gid.isdigit()):
                continue
            d = load_prev(gid)
            if d:
                collected[d["id"]] = d
    if args.no_index:
        print("[i] --no-index: 색인 파일은 건너뜁니다", flush=True)
        return
    featured = pick_featured(collected)
    print(f"[i] 현재 대회(featured) = {featured} {collected[featured]['name'] if featured else '-'}", flush=True)

    ids, deep = gather_players(collected, featured)
    featured_players = deep & {p["idx"] for gid, d in collected.items() if gid == featured
                               for dv in d["divisions"] for lv in dv["levels"] for p in lv["players"]}
    print(f"[i] 선수 색인 {len(ids)}명 / 상세 수집 대상 {len(deep)}명", flush=True)

    if not args.no_player_stats:
        target = {}
        for k, v in ids.items():
            if k not in deep:
                continue
            f = os.path.join(DATA, "player", f"{k}.json")
            fresh = os.path.exists(f) and (time.time() - os.path.getmtime(f)) < args.player_max_age * 3600
            feat_fresh = os.path.exists(f) and (time.time() - os.path.getmtime(f)) < args.featured_max_age * 3600
            if (k in featured_players and not feat_fresh) or not fresh:
                target[k] = v
        if args.players:
            target = dict(list(target.items())[: args.players])
        print(f"[i] 선수 상세 갱신 대상 {len(target)}명 (재사용 {len(deep) - len(target)}명)", flush=True)
        rich = enrich_players(target, deep, workers=max(2, args.workers))
    else:
        rich = {}

    # 대회 색인(상세 파일에서 대회명을 참조하므로 먼저 만든다)
    tindex = []
    for gid, d in sorted(collected.items(), key=lambda kv: -int(kv[0])):
        tindex.append({
            "id": gid, "name": d["name"], "year": d["year"], "lastGameDay": d.get("lastGameDay"),
            # 대회 첫 경기일 = '대회 전 기준(as-of)' 예측의 기준일
            "sdate": tournament_sdate(d),
            "gameCount": d.get("gameCount", 0),
            "divisions": [{"code": dv["code"], "name": dv["name"],
                           "levels": [{"code": l["levelCode"], "name": l["levelName"],
                                       "players": l["playerCount"],
                                       "matches": sum(1 for m in l["matches"] if m.get("gameNum")),
                                       "slots": len(l["matches"]), "draw": bool(l.get("draw")),
                                       "day": l.get("drawDay") or "",
                                       "completed": l["completed"]} for l in dv["levels"]]}
                          for dv in d["divisions"]],
        })
    tname = {t["id"]: t["name"] for t in tindex}

    h2h = build_h2h(collected)
    # 선수별 대회 단위 전적 — 대회 전 기준(as-of) 예측이 '그 대회 이전' 기록만 쓰게 한다
    tours = build_tours(collected)
    print(f"[i] 대회 단위 전적 {len(tours)}명", flush=True)
    # v27 — 선수별 최근 실제 시합 영상(최대 3건)
    vids = build_vids(collected)
    print(f"[i] 시합 영상 보유 선수 {len(vids)}명 "
          f"(경기 {sum(1 for dd in collected.values() for _dv, ll in _iter_levels(dd) for mm in ll['matches'] if mm.get('vid'))}건)",
          flush=True)

    # 선수별 승리 방식 분포(한판/절반/지도/기타) — 대진표·상성 계산에 쓴다
    wm: dict[str, dict] = {}
    for gid, d in collected.items():
        for div in d["divisions"]:
            for lv in div["levels"]:
                for m in lv["matches"]:
                    if not m["winner"]:
                        continue
                    win_side = m["left"] if m["winner"] == "L" else m["right"]
                    lose_side = m["right"] if m["winner"] == "L" else m["left"]
                    meth = (m["method"] or "").strip()
                    bucket = ("한판" if "한판" in meth else
                              "절반" if ("절반" in meth or "우세" in meth or "유효" in meth) else
                              "지도" if "지도" in meth or "반칙" in meth or "실격" in meth else "기타")
                    for idx, side in ((win_side["idx"], "w"), (lose_side["idx"], "l")):
                        if not idx:
                            continue
                        rec = wm.setdefault(idx, {"w": {"한판": 0, "절반": 0, "지도": 0, "기타": 0},
                                                  "l": {"한판": 0, "절반": 0, "지도": 0, "기타": 0}})
                        rec[side][bucket] += 1

    # ---- 상세 파일(player/{idx}.json): 기술·입상·맞대결 ----
    det_dir = os.path.join(DATA, "player")
    os.makedirs(det_dir, exist_ok=True)
    old_index = {}
    old_path = os.path.join(DATA, "players.json")
    if os.path.exists(old_path):
        try:
            with open(old_path, encoding="utf-8") as f:
                old_index = json.load(f)
        except Exception:  # noqa: BLE001
            old_index = {}

    index = {}
    for idx, base in ids.items():
        keep = old_index.get(idx)
        if keep and keep.get("det"):
            keep = dict(keep)
            # 이름은 프로필(상세 파일)을 우선한다. 대회 명단의 이름은 오기·동명이인
            # 매칭 오류가 있어(같은 PlayerIDX에 다른 이름) 프로필을 덮어쓰지 않는다.
            keep["n"] = keep.get("n") or base.get("name")
            # 종별·체급 라벨은 가장 최근에 출전한 대회 기준으로 맞춘다.
            # (초등부 선수가 중학부 대회에 섞여 들어간 뒤 승급한 경우 tg만 옛 값으로 남아
            #  선수 DB에서 종별 필터와 표시가 어긋나던 문제 — 2026-12-02)
            keep["div"] = base.get("division") or keep.get("div")
            keep["tg"] = base.get("teamGb") or keep.get("tg")
            keep["lv"] = base.get("level") or keep.get("lv")
            index[idx] = keep
        else:
            index[idx] = {"n": base.get("name"), "t": "", "b": None, "div": base.get("division"),
                          "lv": base.get("level"), "tg": base.get("teamGb"), "det": 0}

    detail_count = 0
    for idx, rec in rich.items():
        entry = index.setdefault(idx, {"n": rec.get("name"), "t": "", "b": None,
                                       "div": rec.get("division"), "lv": rec.get("level"),
                                       "tg": rec.get("teamGb"), "det": 0})
        detail, ok = apply_detail(idx, rec, entry, tname, h2h, wm, tours)
        if not ok:
            continue
        with open(os.path.join(det_dir, f"{idx}.json"), "w", encoding="utf-8") as f:
            json.dump(detail, f, ensure_ascii=False, separators=(",", ":"))
        entry["det"] = 1
        detail_count += 1

    # 경기 기록이 있는데 상세 파일이 아직 없는 선수를 채운다(시간 예산 안에서).
    if args.fill_details:
        n = fill_details(index, tname, h2h, wm, budget_s=args.detail_budget,
                         max_n=args.detail_max, workers=max(2, args.workers),
                         include_existing=args.rewrite_details, tours=tours)
        detail_count += n

    # 이번에 다시 받지 않은 상세 파일에도 대회 단위 전적을 맞춰 둔다.
    touch = apply_tours(det_dir, tours)
    if touch:
        print(f"[i] tours 보강 {touch}명", flush=True)
    # 이번에 다시 받지 않은 상세 파일에도 최근 시합 영상을 맞춰 둔다.
    touch_v = apply_vids(det_dir, vids)
    if touch_v:
        print(f"[i] vids 보강 {touch_v}명", flush=True)

    for idx, v in wm.items():
        if idx in index and "wm" not in index[idx]:
            index[idx]["wm"] = v

    # 통산 전적 API 값이 없어도 수집한 경기 로그(wm)가 있으면 그 승패를 쓴다.
    # (전산망 전체 경력이 아니라 수집 대회 기준이라 app에서 "경기 로그"로 표시한다)
    for idx, e in index.items():
        if e.get("w") is None and e.get("wm"):
            w = sum((e["wm"].get("w") or {}).values())
            l = sum((e["wm"].get("l") or {}).values())
            if w + l:
                e.update({"w": w, "l": l, "rate": round(w * 100 / (w + l)), "rs": "m"})

    # 도개중 고정 선수는 상세가 없으면 색인만 보강
    for fixed in DOGAE_IDS:
        if fixed not in index:
            try:
                prof = fetch_profile(fixed)
                index[fixed] = {"n": prof.get("name"), "t": prof.get("team"), "b": prof.get("birth"),
                                "div": "남자중학부", "lv": None, "tg": "21001", "det": 0}
            except Exception as e:  # noqa: BLE001
                print(f"  ! 고정 선수 {fixed} 실패 {e}", flush=True)

    # v27 — players.json에는 최근 시합 영상 1건만 경량으로(`vv`) 실어 1:1 카드가 바로 뜨게 한다.
    for e in index.values():
        e.pop("vv", None)
    for idx, arr in vids.items():
        if idx in index and arr:
            index[idx]["vv"] = [arr[0]["g"], arr[0]["r"], arr[0]["d"], arr[0]["v"]]

    # 선수 DB 랭킹 점수 — 당해 시즌(2026) 전국 엘리트 입상 + 시즌 승률 + 시즌 경기량
    tmeta = {t["id"]: {"name": t["name"], "lastGameDay": t.get("lastGameDay")} for t in tindex}
    tname_map = {t["name"]: {"name": t["name"], "lastGameDay": t.get("lastGameDay")}
                 for t in tindex}
    season = max((int(t.get("year") or 0) for t in tindex), default=0)
    attach_rank_scores(index, tmeta, tname_map, season_stats=season_rank_stats(tindex, season),
                       divnames=division_names(tindex))

    meta = {
        "updatedAt": datetime.now(KST).isoformat(timespec="seconds"),
        "season": season,
        "source": "스포츠다이어리 유도 전산망 (judo.sportsdiary.co.kr)",
        "featured": featured,
        "featuredName": collected[featured]["name"] if featured else None,
        "featuredLastDay": collected[featured].get("lastGameDay") if featured else None,
        "counts": {
            "tournaments": len(tindex),
            "matches": sum(d.get("gameCount", 0) for d in collected.values()),
            "players": len(index),
            "detailed": sum(1 for e in index.values() if e.get("det")),
            "head2headPairs": len(h2h),
        },
        "stats": STATS,
    }
    with open(os.path.join(DATA, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DATA, "tournaments.json"), "w", encoding="utf-8") as f:
        json.dump(tindex, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(DATA, "players.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))

    print(f"[i] 완료 {time.time() - t0:.0f}s  players={len(index)} detail={detail_count} "
          f"h2h={len(h2h)} req={STATS['req']} cached={STATS['cached']} err={STATS['err']}", flush=True)


if __name__ == "__main__":
    main()
