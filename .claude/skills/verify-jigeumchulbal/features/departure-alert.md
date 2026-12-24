# 출발 알림

경로 상세에서 [지금 출발 알림]을 켜면 첫 역의 열차를 지켜보다가 나갈 때가 되면 "지금 출발하세요"라고 알린다. 진행 상황은 알림과 앱 화면에 함께 보인다.

## Sub-features

- `alert-start`: 켜면 진행 중 알림과 "통학 알림" 화면이 나온다.
- `alert-background`: 앱을 뒤로 보내거나 앱이 죽어도 알림이 남는다.
- `alert-fault`: 서울시가 끊겨도 알림이 사라지지 않는다.
- `alert-stop`: [종료]를 누르면 알림이 지워진다.

## How to get to it (user POV)

- 경로 상세의 [지금 출발 알림].
- 진행 중 알림을 누르거나, 홈의 "통학 알림 진행 중" 배너를 누르면 진행 화면으로 간다.
- [루틴](./routines.md)이 정한 시각에 저절로 시작한다.

## Driving it with verify.py

Preconditions:

- 바탕 조건. `$V app alerts`가 "알림 없음"이다.
- 실시간이 있는 시간대다.

- **상세까지 가기.** `$V app reset -- xy 540 1200 -- wait 출발로 -- tap 출발로 -- sleep 1 -- xy 728 1014 -- wait 도착으로 -- tap 도착으로 -- wait "환승 없음" -- tap "환승 없음" -- wait "지금 출발 알림" -- proof alert-before`.
- **켜기.** `$V app tap "지금 출발 알림" -- wait "알림을 허용해 주세요" -- tap 계속 -- wait "통학 알림" -- sleep 2 -- ui -- proof alert-on -- alerts`. 제목이 "통학 알림"이고 "지금 출발하면 N분 뒤 …행 열차를 탈 수 있어요", [탑승했어요], [종료]가 있다. `alerts`에 "시청 1호선 종각 방면 / 다음 열차 …"가 있다.
- **뒤로 보내고 죽이기.** `$V app home -- sleep 1 -- kill -- sleep 2 -- alerts -- start -- sleep 2 -- ui -- proof alert-after-kill`. 알림이 남아 있고, 앱을 다시 열면 진행 화면이나 "통학 알림 진행 중" 배너가 보인다.
- **서울시가 끊김.** `$V fault refused; sleep 25; $V app alerts -- crashes; $V fault live`. 알림이 그대로 있다.
- **끝내기.** 진행 화면에서 `$V app tap 종료 -- sleep 1 -- alerts -- proof alert-stopped`. "알림 없음"이다.

## Gotchas

- "알림을 허용해 주세요" 안내는 자료를 지운 뒤 처음 한 번만 나온다. `reset` 없이 다시 할 때는 `tap 계속`을 뺀다.
- 출발·도착 사이가 가까우면 [하차 알림 시작]은 꺼져 있을 수 있다. 진동 스위치를 켜야 눌린다.
- `kill`은 앱이 뒤에 있을 때만 듣는다. 알림 서비스가 도는 동안은 시스템이 앱을 살려 둘 수 있다.
