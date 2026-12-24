# 역 검색

역 이름이나 초성으로 역을 찾아 연다. 화면이 바뀌지 않고, 노선도 위로 절반 높이의 패널이 올라온다. 즐겨찾는 역과 최근에 찾은 역이 패널에 남는다.

## Sub-features

- `search-name`: 이름으로 찾는다.
- `search-initials`: 초성(`ㅅㅊ`)으로 찾는다.
- `search-none`: 없는 역이면 안내를 보인다.
- `search-favorite`: 별을 눌러 즐겨찾는 역에 넣고 뺀다.
- `search-recent`: 고른 역이 최근 검색에 남는다.

## How to get to it (user POV)

- 노선도 홈의 "어디로 갈까요?"를 누른다.
- 경로를 고르는 중에 [역 검색]을 누른다. 고른 역의 시트가 열리고 거기서 [출발로]·[경유로]·[도착으로]를 고른다.
- 출발·경유·도착 칸, 경로 시트의 같은 칸(빈 경유 칸은 [+ 추가])을 누른다. 고른 역이 바로 그 칸에 들어간다. 입력 칸 안내는 "도착역 이름 또는 초성"처럼 칸을 말한다.
- 닫기: X, 뒤로, 패널을 아래로 끌기. 하던 단계로 돌아간다.

## Driving it with verify.py

Preconditions:

- 바탕 조건. `$V app reset`으로 최근 검색이 비어 있다.

- **검색 열기.** `$V app reset -- tap "어디로 갈까요?" -- wait "역 이름 또는 초성" -- proof search-empty`. "역 이름이나 초성(ㅅㅊ)으로 찾아보세요"가 보이고 노선도가 위쪽 절반에 남아 있다.
- **초성.** `$V app tap "역 이름 또는 초성" -- type ㅅㅊ -- wait 시청 -- ui -- proof search-initials`. `시청`과 그 호선이 목록에 있다. 다른 `ㅅㅊ` 역(석촌, 신촌)도 함께 나온다.
- **즐겨찾기.** `시청` 줄의 별을 누른다. `$V app ui`에서 `시청` 바로 앞에 나온 `즐겨찾기에 추가`가 몇 번째인지 세어(보통 2) `$V app tap "즐겨찾기에 추가" 2 -- wait "즐겨찾기에서 빼기"`.
- **이름.** `$V app clear -- type 강남구청 -- wait 7호선 -- ui`. 첫 결과가 `강남구청`이다.
- **없는 역.** `$V app clear -- type 평양 -- wait "검색 결과가 없어요" -- proof search-none`.
- **고르기.** `$V app clear -- type 시청 -- wait 2호선 -- tap 시청 2 -- wait 출발로 -- proof search-picked`. 시청의 역 시트가 열린다.
- **남았는지.** `$V app fresh -- tap "어디로 갈까요?" -- wait "최근 찾은 역" -- ui -- proof search-saved`. "즐겨찾는 역"과 "최근 찾은 역"에 `시청`이 있다.

## Gotchas

- 검색 칸은 `ui`에서 목록 **앞**에 나온다. 다 친 이름은 검색 칸에도 있으므로 결과는 `tap 시청 2`로 누른다.
- 진짜 키보드 대신 화면이 없는 점검용 입력기가 글자를 넣는다. 키보드가 떴을 때의 높이는 `$V app reset` **뒤에** 아래처럼 바꿔서 본다(`reset`이 점검용 입력기로 되돌린다). 패널이 키보드 위로 올라오고 노선도가 위에 조금 남아야 한다. 끝나면 설정을 0으로 되돌린다.
  `adb -e shell "settings put secure show_ime_with_hard_keyboard 1; am force-stop com.google.android.inputmethod.latin; ime set com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"`. 작은 도구 막대만 뜨면 다시 한 번 한다.
- `글자가 들어가지 않았다`가 나오면 칸을 먼저 누르거나 `$V up`으로 입력기를 다시 고른다.
- 서버 쪽 검색만 보려면 `$V api v1/stations/search q=ㅅㅊ`. Git Bash의 `curl`은 한글이 깨져 빈 결과가 온다.
