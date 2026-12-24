"""에뮬레이터의 점검용 앱을 글자로 조작한다. 첫 인자가 명령이다(여러 개는 `--`로 잇는다).

  setup | remove | fresh | start | stop | kill | ui | tap 글자 | long 글자 | xy X Y | back | home | wait 글자 [초]
  shot 파일.png | log | alerts | rotate 0|1 | net on|off | adb 인자...

setup은 점검용 앱(probe.init.gradle.kts로 만든 것)을 깔고 알림 권한을 준다. remove는 지운다.
ui와 tap은 화면의 text, content-desc를 본다. tap은 똑같은 글자를 먼저, 없으면 들어 있는 글자를 찾는다.
에뮬레이터에만 붙는다. 꽂힌 폰은 건드리지 않는다.
"""

import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
PACKAGE = "io.github.klanary.jigeumchulbal.probe"
ACTIVITY = f"{PACKAGE}/io.github.klanary.jigeumchulbal.MainActivity"
APK = Path(__file__).parents[4] / "android/app/build/probe/outputs/apk/debug/app-debug.apk"
SDK = os.environ.get("ANDROID_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk"
ADB = str(Path(SDK) / "platform-tools/adb")


def adb(*args: str) -> bytes:
    done = subprocess.run([ADB, "-e", *args], capture_output=True, timeout=60)
    if done.returncode:
        sys.exit(f"adb {' '.join(args)}: {(done.stderr or done.stdout).decode('utf-8', 'replace')}")
    return done.stdout


def nodes() -> list[tuple[str, tuple[int, int], str]]:
    """(글자, 가운데 좌표, 표시). 표시: * 누를 수 있음, x 꺼짐."""
    for _ in range(3):
        raw = adb("exec-out", "uiautomator dump /dev/tty").decode("utf-8", "replace")
        if "</hierarchy>" in raw:
            break
        time.sleep(1)
    else:
        sys.exit(f"화면을 읽지 못했다: {raw[:200]}")
    root = ET.fromstring(raw[raw.index("<?xml") : raw.index("</hierarchy>") + 12])
    out = []
    for n in root.iter("node"):
        text = n.get("text") or n.get("content-desc")
        if text:
            x1, y1, x2, y2 = map(int, re.findall(r"\d+", n.get("bounds")))
            mark = ("*" if n.get("clickable") == "true" else "") + (
                "x" if n.get("enabled") == "false" else "")  # fmt: skip
            out.append((text, ((x1 + x2) // 2, (y1 + y2) // 2), mark))
    return out


def find(text: str) -> tuple[int, int]:
    seen = nodes()
    for match in (lambda t: t == text, lambda t: text in t):
        for t, at, _ in seen:
            if match(t):
                return at
    sys.exit(f"화면에 '{text}'이 없다. 있는 것: {[t for t, _, _ in seen]}")


def run(name: str, *args: str) -> None:
    if name == "setup":
        adb("install", "-r", str(APK))
        adb("shell", "pm", "grant", PACKAGE, "android.permission.POST_NOTIFICATIONS")
        adb("shell", "appops", "set", PACKAGE, "SCHEDULE_EXACT_ALARM", "allow")
        adb("logcat", "-b", "crash", "-c")
    elif name == "remove":
        adb("uninstall", PACKAGE)
    elif name == "alerts":  # 앱이 띄워 둔 알림
        text = adb("shell", "dumpsys", "notification", "--noredact").decode("utf-8", "replace")
        for record in text.split("NotificationRecord(")[1:]:
            if f"pkg={PACKAGE}" in record[:200]:
                print(re.findall(r"android\.(?:title|text)=\w+ \((.*)\)", record))
    elif name == "fresh":  # 노선도 홈에서 새로 시작한다. 시나리오마다 먼저 부른다
        run("stop")
        run("start")
        run("wait", "어디로 갈까요?")
    elif name == "start":
        adb("shell", "am", "start", "-W", "-n", ACTIVITY)
    elif name == "stop":
        adb("shell", "am", "force-stop", PACKAGE)
    elif name == "kill":  # 시스템이 메모리를 비운 것처럼. 앱이 뒤에 있을 때만 듣는다
        adb("shell", "am", "kill", PACKAGE)
    elif name == "ui":
        for text, (x, y), mark in nodes():
            print(f"{x:>5},{y:<5}{mark:<2} {text!r}")
    elif name == "tap":
        adb("shell", "input", "tap", *map(str, find(args[0])))
    elif name == "long":
        x, y = map(str, find(args[0]))
        adb("shell", "input", "swipe", x, y, x, y, "800")
    elif name == "xy":
        adb("shell", "input", "tap", *args)
    elif name in ("back", "home"):
        adb("shell", "input", "keyevent", f"KEYCODE_{name.upper()}")
    elif name == "wait":
        until = time.time() + float(args[1] if len(args) > 1 else 15)
        while not any(args[0] in t for t, _, _ in nodes()):
            if time.time() > until:
                sys.exit(f"'{args[0]}'이 나오지 않았다. 있는 것: {[t for t, _, _ in nodes()]}")
    elif name == "shot":
        Path(args[0]).write_bytes(adb("exec-out", "screencap", "-p"))
    elif name == "log":  # 앱이 죽은 기록. 비어 있어야 한다
        text = adb("logcat", "-d", "-b", "crash").decode("utf-8", "replace")
        print(text if PACKAGE in text else "앱이 죽은 기록 없음")
    elif name == "rotate":
        adb("shell", "settings", "put", "system", "accelerometer_rotation", "0")
        adb("shell", "settings", "put", "system", "user_rotation", args[0])
    elif name == "net":
        adb("shell", "cmd", "connectivity", "airplane-mode", "disable" if args[0] == "on" else "enable")
    elif name == "adb":
        print(adb(*args).decode("utf-8", "replace"))
    else:
        sys.exit(__doc__)


command: list[str] = []
for arg in [*sys.argv[1:], "--"]:
    if arg != "--":
        command.append(arg)
    elif command:
        run(*command)
        command = []
