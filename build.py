"""SkillTimer.exe 를 만들고 GitHub 릴리스에 올린다. (개발용. 앱을 쓰는 데는 필요 없다)

    pip install pyinstaller
    python build.py             dist 폴더에 만들기만 한다
    python build.py --publish   만들고 릴리스로 올린다 (먼저 version.txt 를 올리고
                                changes.txt 에 바뀐 점을 적어 푸시할 것)

릴리스에는 exe 와 함께 version.txt(버전, exe 의 SHA-256)와 changes.txt(바뀐 점)가 올라간다.
exe 로 실행 중인 앱은 이 파일들로 새 버전을 확인한다.
"""

import hashlib
import os
import subprocess
import sys

import updater

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
EXE = os.path.join(DIST, "SkillTimer.exe")
INFO = os.path.join(DIST, "version.txt")
CHANGES = os.path.join(ROOT, "changes.txt")
REPO = "nunkoolvine/skill-timer"


def output(*command):
    return subprocess.run(
        command, cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()


def build(version):
    data = []
    for name, target in (
        ("effects", "effects"), ("guide_app.png", "."), ("icon.ico", "."), ("version.txt", "."),
    ):
        data += ["--add-data", os.path.join(ROOT, name) + os.pathsep + target]
    work = os.path.join(ROOT, "build")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
         "--windowed", "--name", "SkillTimer", "--icon", os.path.join(ROOT, "icon.ico"),
         "--distpath", DIST, "--workpath", work, "--specpath", work, *data,
         os.path.join(ROOT, "main.py")],
        cwd=ROOT, check=True,
    )
    with open(EXE, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    with open(INFO, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{version}\n{digest}\n")
    print(f"버전 {version}: {EXE} ({os.path.getsize(EXE) / 1e6:.1f} MB)")


def publish(version):
    commit = output("git", "rev-parse", "HEAD")
    subprocess.run(
        ["gh", "release", "create", f"v{version}", EXE, INFO, CHANGES, "-R", REPO,
         "--target", commit, "--title", f"설치기 타이머 v{version}", "--latest",
         "--notes", "SkillTimer.exe 를 받아 새 폴더에 넣고 실행하세요. Python 은 필요 없습니다."],
        cwd=ROOT, check=True,
    )


def main():
    with open(os.path.join(ROOT, "version.txt"), encoding="utf-8") as f:
        version = int(f.read())
    publishing = "--publish" in sys.argv
    if publishing:
        output("git", "fetch", "origin")
        if output("git", "status", "--porcelain"):
            sys.exit("커밋하지 않은 변경이 있습니다.")
        if output("git", "rev-parse", "HEAD") != output("git", "rev-parse", "origin/main"):
            sys.exit("먼저 푸시하세요.")
        with open(CHANGES, encoding="utf-8") as f:
            if version not in updater.read_changes(f.read()):
                sys.exit(f"changes.txt 에 버전 {version} 에서 바뀐 점을 적으세요.")
    build(version)
    if publishing:
        publish(version)


if __name__ == "__main__":
    main()
