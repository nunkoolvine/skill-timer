"""GitHub 에 새 버전이 있는지 확인하고 받아서 교체한다.

version.txt 의 숫자가 더 크면 새 버전이다. 푸시할 때마다 1씩 올려야 한다.
바뀐 점은 changes.txt 에 버전별로 적는다. 업데이트하기 전에 보여준다.
exe 로 실행 중이면 저장소 대신 최신 릴리스의 exe 를 받는다. (build.py 참고)
설정(config.json)과 만들어진 음성(sounds)은 저장소에 없으므로 건드리지 않는다.
"""

import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

FROZEN = getattr(sys, "frozen", False)  # exe 로 실행 중인지
RES_DIR = os.path.dirname(os.path.abspath(__file__))  # 앱에 딸린 파일
# 설정과 음성을 두는 곳. exe 는 딸린 파일을 임시 폴더에 풀기 때문에 둘이 다르다
APP_DIR = os.path.dirname(sys.executable) if FROZEN else RES_DIR
VERSION_URL = "https://raw.githubusercontent.com/nunkoolvine/skill-timer/main/version.txt"
CHANGES_URL = "https://raw.githubusercontent.com/nunkoolvine/skill-timer/main/changes.txt"
ZIP_URL = "https://codeload.github.com/nunkoolvine/skill-timer/zip/refs/heads/main"
RELEASE_URL = "https://github.com/nunkoolvine/skill-timer/releases/latest/download/"
MAX_SIZE = 100 * 1024 * 1024
KEEP = {"config.json", "sounds", ".git"}  # 받은 묶음에 들어 있어도 덮어쓰지 않는다


class UpdateError(Exception):
    """사용자에게 그대로 보여줄 수 있는 실패 이유"""


def _get(url, timeout):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        data = response.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise UpdateError("받은 파일이 너무 큽니다.")
    return data


def local_version():
    try:
        with open(os.path.join(RES_DIR if FROZEN else APP_DIR, "version.txt"), encoding="utf-8") as f:
            return int(f.read())
    except (OSError, ValueError):
        return 0


def latest_version():
    if FROZEN:
        return _release_info()[0]
    return int(_get(VERSION_URL, 10))


def changes(latest):
    """지금 버전 다음부터 latest 까지 바뀐 점 목록. 새 버전 것이 먼저다."""
    url = RELEASE_URL + "changes.txt" if FROZEN else CHANGES_URL
    notes = read_changes(_get(url, 10).decode("utf-8-sig"))
    current = local_version()
    return [line for version in sorted(notes, reverse=True) if current < version <= latest
            for line in notes[version]]


def read_changes(text):
    """changes.txt 의 내용을 {버전: [바뀐 점]} 으로."""
    notes, version = {}, None
    for line in text.splitlines():
        line = line.strip()
        if line.isdecimal():
            version = int(line)
        elif line.startswith("- ") and version is not None:
            notes.setdefault(version, []).append(line[2:].strip())
    return notes


def _release_info():
    """(버전, exe 의 SHA-256)"""
    version, digest = _get(RELEASE_URL + "version.txt", 10).decode("ascii").split()
    return int(version), digest


def install():
    """새 버전으로 교체한다. 실패하면 예외를 내고 기존 파일은 그대로 둔다."""
    if FROZEN:
        _install_exe(sys.executable)
        return
    git = shutil.which("git")
    if git and os.path.isdir(os.path.join(APP_DIR, ".git")):
        _install_git(git)
    else:
        _install_zip()


def _install_exe(exe):
    version, digest = _release_info()
    if version <= local_version():
        raise UpdateError("이미 최신 버전입니다.")
    data = _get(RELEASE_URL + "SkillTimer.exe", 60)
    if hashlib.sha256(data).hexdigest() != digest:
        raise UpdateError("받은 파일이 온전하지 않습니다. 잠시 뒤 다시 눌러 주세요.")
    with open(exe + ".new", "wb") as f:
        f.write(data)
    # 실행 중인 exe 는 지울 수 없지만 이름은 바꿀 수 있다
    os.replace(exe, exe + ".old")
    try:
        os.replace(exe + ".new", exe)
    except OSError:
        os.replace(exe + ".old", exe)
        raise


def clean_old_exe():
    """업데이트하고 남은 예전 exe 를 지운다. 예전 앱이 완전히 꺼질 때까지 기다린다."""
    old = sys.executable + ".old"
    for _ in range(20):
        if not FROZEN or not os.path.exists(old):
            return
        try:
            os.remove(old)
        except OSError:
            time.sleep(0.5)


def _install_git(git):
    # 파일만 덮어쓰면 다음 git pull 이 막히므로 git 으로 받은 폴더는 git 으로 올린다
    result = subprocess.run(
        [git, "-c", "safe.directory=" + APP_DIR.replace("\\", "/"),
         "pull", "--ff-only", "origin", "main"],
        cwd=APP_DIR, capture_output=True, text=True, encoding="utf-8", errors="replace",
        stdin=subprocess.DEVNULL, timeout=180, creationflags=subprocess.CREATE_NO_WINDOW,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode:
        raise UpdateError("git pull 이 실패했습니다.\n" + result.stderr.strip()[-600:])


def _install_zip():
    files = _read_zip(_get(ZIP_URL, 60))
    try:
        version = int(files["version.txt"])
        for name, data in files.items():
            if name.endswith(".py"):
                compile(data, name, "exec")
        if "main.py" not in files:
            raise KeyError("main.py")
    except (KeyError, ValueError, SyntaxError) as e:
        raise UpdateError(f"받은 파일이 온전하지 않습니다. ({e})") from e
    if version <= local_version():
        raise UpdateError("아직 새 버전 파일이 준비되지 않았습니다. 잠시 뒤 다시 눌러 주세요.")

    done = []  # (경로, 원래 내용). 도중에 실패하면 되돌린다
    try:
        for name, data in files.items():
            path = os.path.join(APP_DIR, *name.split("/"))
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
            if old == data:
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _replace(path, data)
            done.append((path, old))
    except OSError:
        for path, old in reversed(done):
            if old is None:
                os.remove(path)
            else:
                _replace(path, old)
        raise


def _replace(path, data):
    temp = path + ".tmp"
    with open(temp, "wb") as f:
        f.write(data)
    os.replace(temp, path)


def _read_zip(data):
    """{앱 폴더 기준 경로: 내용}. 맨 위 폴더(skill-timer-main)는 떼어낸다."""
    files = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                parts = info.filename.split("/")[1:]
                if info.is_dir() or not parts or parts[0] in KEEP:
                    continue
                if any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
                    raise UpdateError("받은 파일에 잘못된 경로가 있습니다.")
                files["/".join(parts)] = z.read(info)
    except zipfile.BadZipFile as e:
        raise UpdateError("받은 파일이 깨졌습니다.") from e
    return files
