#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""대회 전 기준(as-of) 예측용 메타 만들기 — 저장된 data/matches/* 를 다시 훑어

  1) data/tournaments.json 의 각 대회에 `sdate`(첫 경기일)를 넣고
  2) data/player/{idx}.json 의 각 선수에 `tours`([[gid, 승, 패, 입상코드], ...])를 넣는다.

네트워크를 쓰지 않는다(수집기 sync_sportsdiary.py 의 build_tours 를 그대로 재사용).
sync 실행 때도 같은 값이 자동으로 채워지므로, 이 스크립트는 기존 데이터를 한 번에
맞출 때 쓴다.

  python3 scripts/build_asof.py            # 반영
  python3 scripts/build_asof.py --dry-run  # 통계만
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sync_sportsdiary as S  # noqa: E402


def load_collected() -> dict:
    """matches/{gid}/{종별}.json → 수집기와 같은 대회 dict 모양으로 되살린다."""
    out = {}
    mdir = os.path.join(S.DATA, "matches")
    for name in sorted(os.listdir(mdir)):
        fp = os.path.join(mdir, name)
        if not os.path.isdir(fp):
            continue
        d = S.load_prev(name)
        if d:
            out[d["id"]] = d
    return out


def main():
    dry = "--dry-run" in sys.argv
    collected = load_collected()
    print(f"[i] 대회 {len(collected)}개 로드")
    tours = S.build_tours(collected)
    sdates = {gid: S.tournament_sdate(d) for gid, d in collected.items()}
    rows = sum(len(v) for v in tours.values())
    print(f"[i] 대회 단위 전적 {len(tours)}명 / {rows}행")

    # 1) tournaments.json — sdate 추가
    tpath = os.path.join(S.DATA, "tournaments.json")
    with open(tpath, encoding="utf-8") as f:
        tindex = json.load(f)
    changed = 0
    for t in tindex:
        sd = sdates.get(str(t["id"])) or ""
        if sd and t.get("sdate") != sd:
            t["sdate"] = sd
            changed += 1
    if not dry and changed:
        # 필드 순서를 유지하며 id/name/year/lastGameDay/sdate/gameCount… 로 다시 쓴다
        with open(tpath, "w", encoding="utf-8") as f:
            json.dump(tindex, f, ensure_ascii=False, separators=(",", ":"))
    print(f"[i] tournaments.json sdate 갱신 {changed}개")

    # 2) player/{idx}.json — tours 추가
    det_dir = os.path.join(S.DATA, "player")
    if dry:
        lack = 0
        for name in os.listdir(det_dir):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(det_dir, name), encoding="utf-8") as f:
                d = json.load(f)
            if "tours" not in d:
                lack += 1
        print(f"[i] (dry-run) tours 없는 상세 파일 {lack}개")
        return
    n = S.apply_tours(det_dir, tours, only_existing=True)
    print(f"[i] player/*.json tours 반영 {n}개")


if __name__ == "__main__":
    main()
