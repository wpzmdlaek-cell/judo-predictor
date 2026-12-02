# 🥋 유도 승자예측 (JUDO PREDICTOR)

스포츠다이어리 유도 전산망(`judo.sportsdiary.co.kr`)의 실제 기록을 정적 JSON으로 모아,
**1:1 매치업 승률 예측**과 **대진표 자동 승자 예측(토너먼트 시뮬레이터)** 을 제공하는 모바일 웹앱(PWA)입니다.

- 라이브: https://wpzmdlaek-cell.github.io/judo-predictor/
- 데이터 출처: 스포츠다이어리 유도 전산망 (대회 대진표·경기결과·선수 전적·기술별 득실점)

## 정적 JSON + 실시간 조회

전적·기술·맞대결까지 담은 전체 DB(대회 46개·경기 4.5만 건·선수 7,500명)는 브라우저에서 매번 받기엔 너무 큽니다.
그래서 **수집 스크립트(`scripts/sync_sportsdiary.py`) → JSON DB(`data/`) → GitHub Pages** 구조로 굽고,
GitHub Actions(`.github/workflows/sync.yml`)가 **30분마다** 진행 중 대회를 증분 수집해 커밋합니다.

대진표 화면의 ⟳ 버튼은 이 JSON을 기다리지 않고 **스포츠다이어리 전산망을 브라우저에서 직접 조회**합니다(2026-12-02 검증).
`judo.sportsdiary.co.kr`의 JSON 엔드포인트는 HTTPS이고 `Access-Control-Allow-Origin: *` +
`Access-Control-Allow-Headers: Content-Type, X-Requested-With`를 돌려주므로 CORS 프록시가 필요 없습니다.
(공개 프록시 corsproxy.io·codetabs·allorigins는 POST/응답이 모두 실패해 폴백으로 쓰지 않습니다.)
실시간 조회가 실패하면 저장된 JSON만 갱신하고 그 사실을 토스트로 알립니다.

## 구조

```
index.html, app.css, app.js      앱 (프레임워크 없음, 오프라인 캐시)
manifest.json, sw.js, icons/     PWA(홈 화면에 추가)
data/meta.json                   동기화 시각, 현재 대회(featured), 건수
data/tournaments.json            대회 색인 (종별·체급·경기 수)
data/players.json                선수 색인(2,300여 명): 전적·입상 수·주특기·승리방식
data/player/{PlayerIDX}.json     선수 상세: 기술별 득실점·입상 이력·맞대결
data/matches/{GameTitleIDX}/{TeamGb}.json  대회·종별 대진표·경기 결과(라운드·슬롯·결과)
scripts/sync_sportsdiary.py      수집기
```

## 수집 경로

| 데이터 | 엔드포인트 |
| --- | --- |
| 대회 목록 | `POST /M_Player/Ajax/analysis-Search-MatchTitle.asp` |
| 종별·체급 | `POST /ajax/judo_OS/Management/LevelInfo_sum_NowGame_day.ashx` |
| 체급 정보(참가인원·RGameLevelidx) | `POST /ajax/judo_os/GGameLevelInfo.ashx` |
| 대회 종별 목록 | `POST /ajax/judo_OS/management/DirTeamNowGame.ashx` |
| 대진표 슬롯(경기 전 포함) | `POST /ajax/judo_os/GGameSearchList.ashx` (`LeftRightGb` 좌/우) |
| 경기결과 | `POST /ajax/judo_os/GGameResultList.ashx` |
| 선수 프로필(출생·소속) | `POST /M_Player/Ajax/analysis-match-result.asp` |
| 통산 전적 | `POST /M_Player/Ajax/analysis-match-result-total.asp` |
| 대회별 성적 | `POST /M_Player/Ajax/analysis-match-result-gameresult.asp` |
| 기술별 득실점(iSkillResult) | `POST /M_Player/Ajax/analysis-match-result-skillresult.asp` |
| 입상 이력 | `POST /M_Player/Ajax/record-srch-winner.asp` |
| 경기 기술 로그 | `POST /M_Player/Ajax/record-film-DetailScore-Sch.asp` |

선수 ID는 16진 문자열로 인코딩해 보냅니다(`hexidx`).
**동명이인 구분은 반드시 `PlayerIDX`(=UserIDX)로** 합니다(같은 이름의 선수가 여럿일 수 있음).
동명이인 안내는 선수 카드에 `출생연도`로 표시합니다.

## 수집 범위

- **종별**: 대회에 등록된 모든 종별(남/여 초등부·중학부·고등부·대학부·일반부, 학년별·생활체육 구분 포함)을
  `DirTeamNowGame.ashx`에서 받아 그대로 수집합니다.
- **대진표**: `GGameSearchList.ashx`가 경기 시작 전에도 1회전 슬롯(PlayerNum 101~)에 선수를 배치해 두므로,
  아직 경기가 없는 체급도 대진표가 그대로 표시됩니다. 결과가 들어오면 `GGameResultList.ashx` 기록을 같은 슬롯에 덮어씁니다.
- **분할 저장**: 대회 하나가 커져서 `data/matches/{대회ID}/{종별코드}.json`으로 쪼개 저장합니다.
  앱은 선택한 종별 파일만 내려받습니다(예: `data/matches/529/21001.json`).

## 예측 모델 (화면에 근거를 그대로 노출)

1:1 매치업 — 기본 가중치 합 100%

| 항목 | 가중치 | 계산 |
| --- | --- | --- |
| 최근 입상 점수 | 28% | **대한유도회 전국 엘리트 대회만** 반영(생활체육·시도 대회·선발전 제외). 금3·은2·동1점 × 최근성 가중(6개월 1.0 → 2년 0.3), `1-e^(-점수/4)`로 0~1 정규화. 입상 0건이면 0점 |
| 통산 전적 | 15% | `(승+2)/(경기+6)` 베이즈 보정 승률. 전산망 기록 0건이면 기본 25% |
| 맞대결 전적 | 20% | `(승+0.5)/(경기+1)`. 기록이 없으면 제외, 1~2경기면 가중치를 낮춤(1경기 14%) |
| 한판 결정력 | 10% | `(한판승+1.5)/(승리+4)` 표본 보정. 경기 기록 0건이면 제외 |
| 기술 상성 | 27% | A의 득점 기술 분포 × B의 실점 기술 분포. 양쪽 기술 자료가 있고 표본이 충분할 때만 |

- **최근 입상 점수의 대상**: 수집된 전국 본선 대회(`전국유도대회`·`연맹전`·`전국청소년유도선수권`·`전국소년체육대회`·`전국체육대회`·`문화체육관광부장관기`)만 셉니다. 이름에 `생활체육`이 들어간 대회·종별, 시·도 회장기·광역시 체육대회, `선발전`·`평가대회`(본선 대회명을 함께 가진 ‘선발전 겸’ 제외)는 점수에서 빠지고, 화면 `최근 대회 성적`에는 흐림 + `점수 미반영` 배지로 남습니다. 생활체육 메달이 많은 선수가 전국 엘리트 성적보다 과대평가되던 문제를 막기 위한 것입니다(2026-12-02, 김성현 50518 사례).
- **데이터가 없는 항목은 빼고** 남은 항목의 가중치를 다시 1로 맞춥니다(재정규화). 없는 기록이 0점처럼 깎아먹지 않게 합니다.
- 가중 평균 `D`(각 항목 차이 −1~+1)를 로지스틱 `1/(1+e^(-4.6D))`로 확률 변환하고, 항목별 기여도를 %p로 보여 줍니다.

대진표 시뮬레이션은 **1:1 매치업과 같은 예측 함수(`predict`)** 를 그대로 씁니다.
체급을 열 때 대진표에 등장하는 전 선수의 상세 JSON(`data/player/{idx}.json`)을 `Promise.all`로 미리 받아 두고,
각 경기 슬롯에서 같은 가중치·맞대결 전적·기술 상성으로 승률 `p`와 승자를 정한 뒤 라운드별로 전파해 결승·메달리스트를 도출합니다.
그래서 대진표에 뜬 예측 승자·승률(%)은 그 경기를 눌러 1:1 매치업으로 열었을 때와 소수점 반올림까지 같습니다.
실제 결과가 전산망에 있으면 그 결과를 우선하고 `전산망 확정` 뱃지를 답니다.

## 수집 범위

- 2025~2026 대회 46개(그중 전국 엘리트 본선 대회 34개, 시·도 회장기·광역시 체육대회·선발전 12개 — 예측의 `최근 입상 점수`는 전국 본선 34개만 반영)
- 종별: 남자중학부 · 남자고등부 (체급 전체)
- 선수 상세(기술·입상·맞대결): **경기 기록이 있는 전 선수 7,507명 전원** (없는 선수는 `--fill-details`가 시간 예산 안에서 채웁니다)

## 모바일 뒤로가기

폰의 뒤로가기(백키)가 앱 창을 닫지 않고 직전 화면으로 돌아가도록 화면 상태를 브라우저 히스토리에 쌓습니다(`history.pushState` / `popstate`).

- 하단 탭 전환, 대진표 경기 카드 → 1:1 매치업 이동, 선수 선택 시트·선수 DB 상세 열기가 각각 히스토리 항목이 됩니다.
- 뒤로가기를 누르면 열린 시트/상세는 먼저 닫히고, 대진표로 돌아올 때는 보던 대회·종별·체급과 가로/세로 스크롤 위치를 그대로 복원합니다.
- `popstate`로 복원하는 동안에는 중복 push를 막습니다(`HISTORY.restoring`).

## 로컬 실행

```bash
python3 -m http.server 8080      # 저장소 루트에서
python3 scripts/sync_sportsdiary.py                      # 증분 갱신
python3 scripts/sync_sportsdiary.py --quick --level-workers 6   # 30분 주기용(진행 중 대회만, 1~3분)
python3 scripts/sync_sportsdiary.py --full               # 전체 재수집
python3 scripts/sync_sportsdiary.py --skip-collect        # 대회 수집 없이 색인·랭킹 점수만 재계산
```

## 자동 수집 주기

| 시각(KST) | 모드 | 내용 |
| --- | --- | --- |
| 매시 00·30분 | `--quick` | 최근 7일 안에 경기가 있던 대회(+featured)만 대진·결과 증분. 선수 상세 수집 없음 |
| 03:15·09:15·15:15·21:15 | `full` | 전체 대회 재수집 + `--fill-details` 상세 보강 |
| 수동 | `incremental` | 전체 증분 + 상세 보강 |

`concurrency: sportsdiary-sync`로 중복 실행을 막고, 실행이 겹치면 큐에서 기다립니다.

## 선수 DB 랭킹 Top 20

선수 DB 탭은 종별 칩 아래에 **체급 칩**이 붙고, 고른 종별·체급의 **랭킹 Top 20**을 보여 줍니다.
순위는 단순 승률이 아니라 `rk` 점수(0~100)로 매깁니다.

- 전국 엘리트 대회 입상 점수(금3·은2·동1 × 최근성) 40%
- 보정 승률 `(승+2)/(경기+6)` 42%
- 경기량 `1-e^(-경기/14)` 18%
- 1~5경기 표본은 `0.5 + 0.5×경기/6` 페널티로 하위 배치 (1승 0패가 1위로 올라오지 않음)

점수는 수집기가 선수 색인(`data/players.json`의 `rk`)에 미리 계산해 넣고, 앱은 `formScore()`·`smoothedRate()`와 같은 규칙을 씁니다.
검색창에 이름·소속을 입력하면 Top 20 제한 없이 전체 DB에서 찾습니다.
종별·체급 라벨은 **가장 최근에 출전한 대회** 기준이라, 승급한 선수가 옛 종별 목록에 섞이지 않습니다.

## 한계 (솔직하게)

- 전산망에 **기술 기록이 없는 선수**는 "전산망 기록 없음"으로 표시하고, 상성·기술 항목은 중립 처리합니다.
- 대진표는 전산망이 **경기를 편성한 시점**부터 보입니다. 편성 전 체급은 참가 인원만 표시됩니다.
- 예측은 기록 기반 통계 모델이며 실제 경기 결과를 보장하지 않습니다.
