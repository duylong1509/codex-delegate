"""Cài hoặc cập nhật skill codex và subagent codex-delegate cho Claude Code.

  python install.py [--no-doctor] [--claude-dir DIR]

Repo nên được clone thẳng vào ~/.claude/skills/codex. Nếu clone chỗ khác,
các tệp skill được chép sang đó. Subagent trong agents/ luôn được chép vào
~/.claude/agents/; bản cũ khác nội dung được backup thành <tên>.bak.YYYYMMDD-HHMMSS.
Các skill đi kèm trong skills/<tên>/ (ví dụ cockpit-codex-switch) được chép vào
~/.claude/skills/<tên>/ với cùng quy tắc backup.
Cuối cùng chạy `scripts/codex_run.py doctor`.
"""
import argparse
import datetime as dt
import filecmp
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.abspath(__file__))
SKILL_FILES = ["SKILL.md", "scripts"]
AGENTS = ["codex-delegate.md"]


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def stamp():
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def copy_skill(dst):
    os.makedirs(dst, exist_ok=True)
    for name in SKILL_FILES:
        src = os.path.join(REPO, name)
        target = os.path.join(dst, name)
        if os.path.isdir(src):
            shutil.copytree(src, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            if os.path.exists(target) and not filecmp.cmp(src, target, shallow=False):
                shutil.copy2(target, f"{target}.bak.{stamp()}")
            shutil.copy2(src, target)
    print(f"[install] đã chép skill vào {dst}")


def copy_agents(agents_dir):
    os.makedirs(agents_dir, exist_ok=True)
    for name in AGENTS:
        src = os.path.join(REPO, "agents", name)
        dst = os.path.join(agents_dir, name)
        if os.path.exists(dst) and filecmp.cmp(src, dst, shallow=False):
            print(f"[install] subagent {name}: đã mới nhất")
            continue
        if os.path.exists(dst):
            backup = f"{dst}.bak.{stamp()}"
            shutil.copy2(dst, backup)
            print(f"[install] backup bản cũ: {backup}")
        state = "cập nhật" if os.path.exists(dst) else "cài mới"
        shutil.copy2(src, dst)
        print(f"[install] subagent {name}: {state} -> {dst}")


def copy_extra_skills(skills_root):
    """Chép từng skill đi kèm trong skills/ ra ~/.claude/skills/<tên>/."""
    base = os.path.join(REPO, "skills")
    if not os.path.isdir(base):
        return
    for name in sorted(os.listdir(base)):
        src_dir = os.path.join(base, name)
        if not os.path.isfile(os.path.join(src_dir, "SKILL.md")):
            continue
        dst_dir = os.path.join(skills_root, name)
        changed = 0
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            rel = os.path.relpath(root, src_dir)
            os.makedirs(os.path.join(dst_dir, rel), exist_ok=True)
            for f in files:
                if f.endswith(".pyc"):
                    continue
                src = os.path.join(root, f)
                dst = os.path.join(dst_dir, rel, f)
                if os.path.exists(dst) and filecmp.cmp(src, dst, shallow=False):
                    continue
                if os.path.exists(dst):
                    # giữ bản cũ khác nội dung (có thể đã sửa tại chỗ trên máy này)
                    backup = f"{dst}.bak.{stamp()}"
                    shutil.copy2(dst, backup)
                    print(f"[install] backup bản cũ: {backup}")
                shutil.copy2(src, dst)
                changed += 1
        state = f"{changed} tệp cập nhật" if changed else "đã mới nhất"
        print(f"[install] skill {name}: {state} -> {dst_dir}")


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--claude-dir", default=os.path.join(os.path.expanduser("~"), ".claude"))
    ap.add_argument("--no-doctor", action="store_true")
    o = ap.parse_args(argv[1:])

    skill_dir = os.path.join(o.claude_dir, "skills", "codex")
    if same_path(REPO, skill_dir):
        print(f"[install] repo nằm sẵn ở {skill_dir}")
    else:
        copy_skill(skill_dir)
    copy_agents(os.path.join(o.claude_dir, "agents"))
    copy_extra_skills(os.path.join(o.claude_dir, "skills"))

    if o.no_doctor:
        return 0
    sys.stdout.flush()
    code = subprocess.run([sys.executable, os.path.join(skill_dir, "scripts", "codex_run.py"), "doctor"]).returncode
    print("[install] xong. Mở phiên Claude Code mới để nạp skill và subagent."
          if code == 0 else "[install] doctor còn LỖI: xử lý các dòng trên rồi chạy lại.")
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv))
