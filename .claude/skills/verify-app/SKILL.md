---
name: verify-app
description: Use when 지금출발(subway_easy)의 서버나 앱이 정말 동작하는지 확인할 때 - "잘 되는지 봐 줘", "망가뜨려 봐", 배포·릴리스 전, 도착·경로·알림 코드를 바꾼 뒤, 시험은 통과하는데 실제 화면이 의심스러울 때
disable-model-invocation: true
user-invocable: false
---

> **비활성화됨(2026-12-24).** [verify-jigeumchulbal](../verify-jigeumchulbal/SKILL.md)을 쓴다. 다시 켜려면 위의 `disable-model-invocation`과 `user-invocable` 두 줄을 지운다.

# 지금출발 점검

시험 통과는 시작일 뿐이다. 진짜 서버와 앱을 켜서 쓰고, 일부러 고장을 낸 뒤, **사용자가 무엇을 보는지**로 판단한다.

점검만 한다. 찾은 버그는 보고하고, 고치기·커밋·배포는 사용자가 시켰을 때만 한다.

## 어디까지 하나

| 바뀐 곳 | 할 것 |
|---|---|
| `server/` | 1, 2, 4 |
| `android/` | 1, 3, 4 |
| 둘 다, 릴리스 전, 또는 "다 봐 줘" | 1~4 |

아래 명령은 Git Bash용이다. Bash의 현재 폴더는 호출 사이에 바뀌므로 **블록마다 첫 줄의 `cd`를 넣는다.** 경로는 이 저장소의 최상위로 바꾼다.

## 1. 시험 (약 1분)

서로 상관없으니 한꺼번에 돌린다. 종료 코드를 따로 찍는다. `| tail`은 실패를 0으로 감춘다.

```bash
cd "<저장소>/server" || exit 1; P=.venv/Scripts/python; L=$(mktemp -d)
run() { n=$1; shift; "$@" > "$L/$n" 2>&1; echo "$n 종료 코드 $?"; }
run ruff $P -m ruff check . &
run integration $P -m pytest -q -p no:cacheprovider tests/integration &
run unit $P -m pytest -q -p no:cacheprovider tests/unit &
(cd ../android && run android ./gradlew testDebugUnitTest assembleDebug --console=plain) &
wait; tail -n 4 "$L"/*
```

## 2. 서버 (약 1분)

```bash
cd "<저장소>/server" || exit 1
.venv/Scripts/python ../.claude/skills/verify-app/scripts/probe.py 2> "$TEMP/probe.err"; echo "종료 코드 $?"
```

서버를 진짜 HTTP로 띄우고 세 가지를 한다. `normal`, `input`, `fault`를 인자로 주면 하나만 돈다.

- **normal**: `.env`의 키로 진짜 서울시 응답을 받는다. 출력된 열차와 경로를 **직접 읽는다.** 그 역에 서는 노선·방향이 다 있는지, 행선지가 그쪽인지, 걸린 시간이 상식적인지는 스크립트가 모른다. 01:00~05:00에는 실시간이 없는 것이 정상이다.
- **input**: 이상한 입력, 분당 60번 제한, 동시 요청, 무작위 경로 60개. 무작위에서 실패하면 출력된 `PROBE_SEED`로 되풀이한다.
- **fault**: 서울시 응답을 12가지로 망가뜨린다(`probe.py`의 `FAULTS`). 끊겼다가 돌아오는 것도 본다.

`FAIL`은 의심이다. 스택은 `probe.err`의 `Traceback`에 있다. 한 요청으로 줄여 다시 내 보고, 서버 잘못인지 스크립트의 기대가 틀린 것인지 정한 뒤 보고한다.

## 3. 앱 (에뮬레이터)

점검용 앱은 이름이 `….jigeumchulbal.probe`라 원래 앱을 덮지 않고, 이 PC의 서버(8000번)를 본다. `local.properties`는 고치지 않는다. 배포용 빌드가 그 주소를 쓴다.

`run_in_background`로 두 개를 켠다. 에뮬레이터가 이미 떠 있으면(`adb devices`) 새로 켜지 않는다.

```bash
"$LOCALAPPDATA/Android/Sdk/emulator/emulator.exe" -avd pixel8 -no-snapshot-save -no-boot-anim
```
```bash
cd "<저장소>/server" || exit 1; echo live > "$TEMP/fault.txt"
.venv/Scripts/python ../.claude/skills/verify-app/scripts/probe.py serve "$TEMP/fault.txt"
```

빌드하고 깐다.

```bash
cd "<저장소>/android" || exit 1
./gradlew -I ../.claude/skills/verify-app/scripts/probe.init.gradle.kts :app:assembleDebug --console=plain > "$TEMP/probe-build.log" 2>&1 || { tail -n 30 "$TEMP/probe-build.log"; exit 1; }
"$LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe" -e wait-for-device shell 'while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 1; done'
cd ../server && .venv/Scripts/python ../.claude/skills/verify-app/scripts/app.py setup -- fresh -- ui
```

`app.py`로 조작한다. 명령을 `--`로 이으면 한 번에 돈다. 전체 명령은 파일 머리말에 있다. 예: 시청 → 종로3가 경로를 찾아 출발 알림을 켠다.

```bash
cd "<저장소>/server" || exit 1; A=".venv/Scripts/python ../.claude/skills/verify-app/scripts/app.py"
$A fresh -- xy 540 1200 -- wait 출발로 -- tap 출발로 -- adb shell sleep 1 -- xy 728 1014 -- wait 도착으로 -- tap 도착으로 -- wait "환승 없음" -- tap "환승 없음" -- wait "지금 출발 알림" -- ui -- shot "$TEMP/detail.png"
$A tap "지금 출발 알림" -- adb shell sleep 2 -- ui     # 처음 한 번은 권한 안내가 뜬다: tap 계속
$A alerts
```

막 켠 노선도에서 누를 곳(pixel8, 1080×2400): 시청 540 1200, 충정로 334 1200, 종로3가 728 1014, 서울역 522 1520, 동대문 955 1005, 충무로 842 1389.

**정상 흐름**: 역 시트(열차, 앞뒤 역), [시각 선택], 경로 결과와 상세의 [이전]/[다음], 출발 알림, 루틴 만들기, 바꾼 화면. `shot`으로 찍은 그림도 Read로 열어 겹침·잘림을 본다.

**망가뜨리기**: `echo 고장 > "$TEMP/fault.txt"`로 고장을 바꾼다. 값은 `probe.py`의 `FAULTS` 이름과 `live`, `offline`이다. 고장마다 `fresh`로 새로 시작하고, 앞에서 안 연 역을 누른다(서버가 답을 20초 기억한다).

| 고장 | 이렇게 보여야 한다 |
|---|---|
| `refused`, `html` | 1~9호선은 "시간표" 표시와 함께 열차가 나온다 |
| `timeout` | "불러오는 중이에요" 뒤 약 11초에 시간표 |
| `net off` | "인터넷에 연결되어 있지 않아요." 와 [다시 시도]. `net on` 뒤 누르면 살아난다 |
| 서버를 끔(`serve`를 멈춤) | 끝없이 돌지 않고 오류와 [다시 시도] |
| 출발 알림을 켠 채 `refused` | 알림이 남아 있다(`alerts`) |
| `rotate 1`, `home -- kill -- start` | 보던 화면이 되거나 홈이 뜬다. 죽지 않는다 |

이 표에서 멈추지 말고, 이번에 바뀐 코드가 가장 싫어할 상황을 두세 개 더 만들어 본다. 예: 열차를 고르는 중에 고장, 버튼 연달아 누르기, 알림이 도는 중에 앱 죽이기. 끝에 `$A log`로 앱이 죽은 기록이 없는지 본다.

## 4. 치우고 보고하기

- `$A net on -- rotate 0 -- remove`. 내가 켠 것만 끈다: `serve`는 TaskStop, 에뮬레이터는 `adb -e emu kill`.
- `git status --short`가 시작할 때와 같은지 본다.

보고는 이 순서로 쓴다.

1. **결론** 한 줄: 잘 된다 / 문제 N개 / 여기까지만 확인했다
2. **찾은 문제**: 사용자가 겪는 일, 되풀이하는 명령, 원인 줄(`파일:줄`), 얼마나 일어날 법한지
3. **해 본 것과 결과**: 실제로 돌린 것만
4. **못 본 것**: 아래 목록에서 해당하는 것

## 이 방법으로 볼 수 없는 것

- 도착 시각이 실제 열차와 맞는지(현장이나 되돌려 보기 평가가 필요하다)
- 실제 폰의 절전, 재부팅 뒤 루틴 (`docs/measurements/device-checklist.md`)
- 앱 안의 한글 검색: adb로는 한글을 못 친다. 서버 쪽 검색만 `probe.py`가 본다
- 배포된 서버와 VM. 배포본은 `/health`의 `commit`으로 어느 코드인지 먼저 본다

## 헛다리 짚기 쉬운 것

- Git Bash의 `curl`에 한글을 넣으면 글자가 깨져 빈 결과가 온다. 서버 버그가 아니다. `probe.py`의 `get()`을 쓴다.
- 역 id는 검색 결과의 `id`다. 서울역의 id는 `서울`이다.
- 이수와 총신대입구는 한 역으로 친다.
- 서버가 막 떴을 때 1~2초는 실측 자료가 없어 신분당선 같은 노선이 빌 수 있다.
- TalkBack을 켠 채 `adb shell input`으로 누르면 TalkBack을 거치지 않고 앱에 바로 닿는다. 확인한 것이 아니다. 에뮬레이터 콘솔(5554)의 `event mouse X Y 0 1|0`으로 진짜 터치를 낸다.
- `rotate 1`은 `fresh` 뒤에 부른다. 앱이 떠 있을 때만 화면이 돈다.
- 시트가 닫히는 동안의 누르기는 먹히지 않는다. `adb shell sleep 1`을 넣는다.
