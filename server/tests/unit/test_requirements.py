"""배포·CI·VM이 같은 라이브러리 버전을 쓰는지(`requirements.txt`)."""

import re
import tomllib
from pathlib import Path

SERVER = Path(__file__).parents[2]


def _name(requirement: str) -> str:
    return re.split(r"[\[<>=!~; ]", requirement, maxsplit=1)[0].lower().replace("_", "-")


def test_every_dependency_is_pinned():
    lines = (SERVER / "requirements.txt").read_text(encoding="utf-8").splitlines()
    pins = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
    assert all("==" in line for line in pins)
    project = tomllib.loads((SERVER / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    wanted = project["dependencies"] + project["optional-dependencies"]["dev"]
    assert {_name(x) for x in wanted} <= {_name(x) for x in pins}


def test_every_install_uses_the_pins():
    root = SERVER.parent
    for path in (
        "server/Dockerfile",
        "server/ml/deploy/setup_vm.sh",
        ".github/workflows/server.yml",
    ):
        installs = [
            line
            for line in (root / path).read_text(encoding="utf-8").splitlines()
            if "pip install" in line and "--upgrade pip" not in line
        ]
        assert installs and all("-c requirements.txt" in line for line in installs), path
