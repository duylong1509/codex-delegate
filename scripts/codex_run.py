"""Gọi OpenAI Codex CLI (codex exec) không tương tác cho Claude Code.

  python codex_run.py doctor [--smoke]
  python codex_run.py models
  python codex_run.py ask "<câu hỏi>"
  python codex_run.py run "<prompt>" | --prompt-file F  [--sandbox read-only|workspace-write] [--resume ID|last]
  python codex_run.py review [--uncommitted | --base B | --commit SHA] [--focus ...] [--adversarial]
  python codex_run.py review --plan docs/X_PLAN.md [tệp khác...]
  python codex_run.py job start <run|review|ask> <tham số...>
  python codex_run.py job wait ID [--timeout 10m] | job result ID | job observe ID
  python codex_run.py job status [ID] | job cancel ID | job continue ID "<lượt tiếp>"

Mỗi lần chạy ghi prompt, sự kiện JSONL, câu trả lời và stderr vào một thư mục
dưới %LOCALAPPDATA%\\codex-skill\\runs\\ rồi thêm một dòng vào usage.jsonl.
Mã thoát: xem SKILL.md.
"""
import argparse
import ctypes
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

# ---------------------------------------------------------------- cấu hình

HOME = os.environ.get("CODEX_SKILL_HOME") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "codex-skill")
CODEX_HOME = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
EFFORTS = ["minimal", "low", "medium", "high", "xhigh", "max", "ultra"]

# Tier -> (model, effort). Chọn theo mô tả model trong catalogue của Codex (2026-11-28).
TIERS = {
    "lo": ("gpt-6-luna", "low"),          # việc vặt
    "std": ("gpt-6.2-sol", "medium"),     # mặc định: code thường ngày, hỏi đáp, tóm tắt
    "vision": ("gpt-6.1-terra", "medium"),  # ảnh, ảnh chụp màn hình, bản vẽ
    "pro": ("gpt-6.2-astra", "high"),     # review, nghiên cứu kỹ thuật, lỗi khó
    "max": ("gpt-6.2-astra", "xhigh"),    # phản biện thiết kế, tính toán quan trọng
}

# Mã thoát
OK, BAD_ARGS, CODEX_ERR, NOT_LOGGED_IN, MISSING = 0, 2, 3, 4, 6
JOB_RUNNING, JOB_CANCELLED, TIMEOUT, JOB_DIED, BAD_MODEL = 10, 11, 12, 13, 14
ANSWER_THEN_ERROR = 17

# Luật an toàn luôn đặt đầu prompt (chỉ là dặn trong prompt, sandbox mới là rào chắn thật)
PREAMBLE = """Rules for this run (from the user, mandatory):
- Never delete, move-over, truncate or overwrite-with-redirect any file or folder. No git clean, git checkout -- , git reset --hard, --force.
- Never git commit, git push, open PRs or change git config.
- Only modify files inside the writable paths listed below; everything else is read-only.
- Do not install packages, create virtual environments or change system settings.
- If the repository has CLAUDE.md, AGENTS.md or docs/NEXT.md, read them first and follow their project rules.
- If the task is ambiguous, say exactly what is ambiguous instead of guessing.
- Finish with a short summary: what you did, files changed (path:line), what you could not do or verify.
Writable paths: {writable}
"""

ASK_NOTE = ("\n\nAnswer in this one reply without running commands, reading files or browsing. "
            "If you are not sure, say plainly that you are not sure instead of guessing.")

DIGEST_NOTE = ("\n\nOutput format: a compact digest (at most {words} words). Every claim carries its location "
               "(file:line, document + clause + page, or URL). Mark anything you inferred as INFERRED and "
               "anything you could not confirm as UNCERTAIN. No preamble, no restating the question.")

RESEARCH_NOTE = ("\n\nEvidence contract: every non-obvious claim cites its source (file:line, document + clause + "
                 "page, or URL). Keep what you observed separate from what you inferred (label INFERRED). Do not "
                 "modify tracked files. End with a section 'Unverified' listing what you could not check.")

REVIEW_NOTE = """You are reviewing {target}.
Report concrete defects only: wrong results, crashes, edge cases (empty, zero, negative, boundary values),
unit or sign errors, broken error handling, untested branches, contradictions with the project's documents.
For each finding give: file:line, what is wrong, a concrete input or scenario that shows it, and severity.
An empty list after a shallow read and confident false alarms are both failures: read the code around each change.
If something is ambiguous, say what is ambiguous instead of guessing. Do not modify any file."""

ADVERSARIAL_NOTE = ("\nBe adversarial: actively try to break the change. Look for boundary values, unit and sign "
                    "mistakes, branches no test reaches, and assumptions the change silently relies on.")

PLAN_NOTE = """Review the plan / design / decision in these files: {files}
Challenge it from several angles: wrong or hidden assumptions, missing cases, contradictions with the code or
the project's documents, risks and irreversible steps, dependency order, simpler alternatives, and how one
would know the plan has succeeded. For each finding give its location in the plan, the evidence you looked at
and the concrete consequence. If something is ambiguous, say so instead of guessing. Do not modify any file."""


def setup_stdout():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def say(msg):
    print(f"[codex] {msg}", flush=True)


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_text(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return default


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return default


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    for _ in range(20):  # Windows: người đọc đang mở tệp thì thử lại
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)


# ---------------------------------------------------------------- codex, model, cấu hình

def codex_prefix():
    """Lệnh gọi codex; CODEX_SKILL_CODEX cho phép thay bằng codex giả (tệp .py) khi test."""
    fake = os.environ.get("CODEX_SKILL_CODEX")
    if fake:
        return [sys.executable, fake] if fake.endswith(".py") else [fake]
    exe = shutil.which("codex")
    return [exe] if exe else None


def load_models():
    """[{slug, visibility, efforts, default}] từ ~/.codex/models_cache.json, hoặc None."""
    d = read_json(os.path.join(CODEX_HOME, "models_cache.json"))
    if not isinstance(d, dict):
        return None
    out = []
    for m in d.get("models") or []:
        out.append({"slug": m.get("slug"), "visibility": m.get("visibility"),
                    "efforts": [lv.get("effort") for lv in m.get("supported_reasoning_levels") or []],
                    "default": m.get("default_reasoning_level")})
    return out


def config_defaults():
    """(model, effort) mặc định trong config.toml; chỉ đọc hai khóa này."""
    try:
        import tomllib
        with open(os.path.join(CODEX_HOME, "config.toml"), "rb") as fh:
            cfg = tomllib.load(fh)
        return cfg.get("model"), cfg.get("model_reasoning_effort")
    except Exception:  # thiếu tệp hoặc sai cú pháp: để codex tự xử lý
        return None, None


def resolve_model(model, effort):
    """Kiểm tra cặp model / effort với catalogue. Trả (model, effort, nguồn) hoặc in lỗi và trả None."""
    cfg_model, cfg_effort = config_defaults()
    used_model = model or cfg_model
    used_effort = effort or cfg_effort
    source = "tham số" if model else ("config.toml" if cfg_model else "mặc định của codex")
    models = load_models()
    if models is None:
        say("không đọc được models_cache.json: bỏ qua bước kiểm tra model / effort")
        return used_model, used_effort, source
    by_slug = {m["slug"]: m for m in models}
    if used_model and used_model not in by_slug:
        if model:
            say(f"model '{model}' không có trong catalogue của codex. Model dùng được:")
            print_models(models)
            return None
        say(f"model '{used_model}' (config.toml) không có trong catalogue: vẫn chạy")
        return used_model, used_effort, source
    if used_model and used_effort and used_effort not in by_slug[used_model]["efforts"]:
        say(f"model '{used_model}' không hỗ trợ effort '{used_effort}'. "
            f"Effort hợp lệ: {', '.join(by_slug[used_model]['efforts'])}")
        return None
    if used_model and not used_effort:
        used_effort = by_slug[used_model]["default"]
    return used_model, used_effort, source


def print_models(models):
    for m in models:
        flag = "" if m["visibility"] == "list" else f" ({m['visibility']})"
        print(f"  {m['slug']}{flag}: {', '.join(m['efforts'])} (mặc định {m['default']})")


def trust_flag(folder):
    """Ghi đè trust cho một lần chạy (không lưu). Thiếu nó, sandbox Windows báo 'Access is denied (os error 5)'."""
    return 'projects."' + os.path.abspath(folder).replace("\\", "\\\\") + '".trust_level="trusted"'


# ---------------------------------------------------------------- git và workspace

def git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", errors="replace").strip())
    return r.stdout.decode("utf-8", errors="replace")


def git_root(cwd):
    try:
        return os.path.normpath(git(cwd, "rev-parse", "--show-toplevel").strip())
    except (RuntimeError, OSError):
        return None


def snapshot(root):
    """{đường dẫn: [mtime_ns, size] hoặc None (đã xóa)} cho mọi tệp đổi / chưa track."""
    if not root:
        return {}
    snap = {}
    parts = git(root, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        name = entry[3:]
        if "R" in entry[:2] or "C" in entry[:2]:
            i += 1  # đường dẫn gốc của rename / copy
        try:
            st = os.stat(os.path.join(root, name))
            snap[name] = [st.st_mtime_ns, st.st_size]
        except OSError:
            snap[name] = None
    return snap


def changes(before, after):
    return sorted(n for n in set(before) | set(after) if before.get(n, "absent") != after.get(n, "absent"))


def report_changes(changed, sandbox):
    if not changed:
        return
    shown = ", ".join(changed[:30]) + (f" ... (+{len(changed) - 30})" if len(changed) > 30 else "")
    if sandbox == "read-only":
        say(f"CẢNH BÁO: lệnh chỉ đọc nhưng {len(changed)} tệp đã đổi trong lúc chạy "
            f"(do codex, hoặc do người dùng / tiến trình khác): {shown}")
    else:
        say(f"tệp đổi trong lúc chạy ({len(changed)}): {shown}")


# ---------------------------------------------------------------- tiến trình

def kill_tree(pid):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(pid), 9)
        except OSError:
            pass


def proc_created(pid):
    """Thời điểm tạo tiến trình (số nguyên), để không nhầm pid bị dùng lại."""
    if os.name != "nt":
        try:
            with open(f"/proc/{pid}/stat") as fh:
                return int(fh.read().rsplit(")", 1)[1].split()[19])
        except (OSError, ValueError, IndexError):
            return None
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    t = [ctypes.c_ulonglong() for _ in range(4)]
    ok = k32.GetProcessTimes(h, *(ctypes.byref(x) for x in t))
    k32.CloseHandle(h)
    return t[0].value if ok else None


def pid_alive(pid, created=None):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
    else:
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        if not (ok and code.value == 259):  # STILL_ACTIVE
            return False
    return created is None or proc_created(pid) in (None, created)


class Progress:
    """Ảnh chụp có giới hạn của lần chạy, dựng lại từ luồng sự kiện JSONL."""
    KEEP = 8

    def __init__(self, path):
        self.path = path
        self.d = {"started": time.time(), "updated": time.time(), "thread_id": None,
                  "items": [], "commands": 0, "file_changes": 0, "text_tail": "", "turns_done": 0}
        self._last_write = 0.0
        self.flush(True)

    def feed(self, ev):
        d = self.d
        t = ev.get("type")
        if t == "thread.started":
            d["thread_id"] = ev.get("thread_id")
        elif t == "turn.completed":
            d["turns_done"] += 1
        elif t == "item.completed":
            it = ev.get("item") or {}
            kind = it.get("type")
            if kind == "agent_message":
                d["text_tail"] = (it.get("text") or "")[-1500:]
            elif kind == "command_execution":
                d["commands"] += 1
            elif kind == "file_change":
                d["file_changes"] += 1
            desc = it.get("command") or it.get("text") or it.get("message") or ""
            if kind == "file_change":
                desc = ", ".join(c.get("path", "") for c in it.get("changes") or [])
            d["items"].append({"type": kind, "desc": str(desc)[:160], "exit_code": it.get("exit_code")})
            del d["items"][:-self.KEEP]
        d["updated"] = time.time()
        self.flush(t in ("turn.completed", "turn.failed"))

    def flush(self, force=False):
        if self.path and (force or time.time() - self._last_write > 1.0):
            self._last_write = time.time()
            try:
                write_json(self.path, self.d)
            except OSError:
                pass


def run_codex(cmd, cwd, prompt, timeout, run_dir):
    """Chạy codex một lần. Trả dict: rc, events, timed_out, stderr."""
    events = []
    progress = Progress(os.path.join(run_dir, "progress.json"))
    err_fh = tempfile.TemporaryFile()
    # CREATE_NO_WINDOW: job nền (không có console) không bật cửa sổ mới cho codex
    flags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err_fh,
                            creationflags=flags)

    def feed_stdin():
        try:
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.close()
        except OSError:
            pass
    threading.Thread(target=feed_stdin, daemon=True).start()
    expired = threading.Event()

    def on_timeout():
        expired.set()
        kill_tree(proc.pid)
    timer = threading.Timer(timeout, on_timeout) if timeout else None
    if timer:
        timer.start()
    try:
        with open(os.path.join(run_dir, "events.jsonl"), "w", encoding="utf-8") as raw:
            for bline in proc.stdout:
                line = bline.decode("utf-8", errors="replace")
                raw.write(line)
                raw.flush()
                s = line.strip()
                if not s.startswith("{"):
                    continue
                try:
                    ev = json.loads(s)
                except json.JSONDecodeError:
                    continue
                if isinstance(ev, dict):
                    events.append(ev)
                    progress.feed(ev)
        proc.wait()
    finally:
        if timer:
            timer.cancel()
        progress.flush(True)
    err_fh.seek(0)
    stderr = err_fh.read().decode("utf-8", errors="replace")
    err_fh.close()
    write_text(os.path.join(run_dir, "stderr.log"), stderr)
    return {"rc": proc.returncode, "events": events, "timed_out": expired.is_set(), "stderr": stderr}


def summarize(events):
    """thread_id, câu trả lời cuối, lỗi, usage, số lệnh / tệp đổi từ các sự kiện."""
    out = {"thread_id": None, "answer": "", "errors": [], "warnings": [], "usage": {},
           "commands": 0, "files": [], "turn_failed": False}
    for ev in events:
        t = ev.get("type")
        if t == "thread.started":
            out["thread_id"] = ev.get("thread_id")
        elif t == "item.completed":
            it = ev.get("item") or {}
            kind = it.get("type")
            if kind == "agent_message":
                out["answer"] = it.get("text") or out["answer"]
            elif kind == "command_execution":
                out["commands"] += 1
            elif kind == "file_change":
                out["files"] += [c.get("path") for c in it.get("changes") or [] if c.get("path")]
            elif kind == "error":
                out["warnings"].append(it.get("message") or "")
        elif t == "error":
            out["errors"].append(ev.get("message") or "")
        elif t == "turn.failed":
            out["turn_failed"] = True
            msg = (ev.get("error") or {}).get("message")
            if msg and msg not in out["errors"]:
                out["errors"].append(msg)
        elif t == "turn.completed":
            for k, v in (ev.get("usage") or {}).items():
                if isinstance(v, int):
                    out["usage"][k] = out["usage"].get(k, 0) + v
    return out


HINTS = [
    (("not logged in", "login", "unauthorized", "401", "authentication"), NOT_LOGGED_IN,
     "chưa đăng nhập: bảo người dùng chạy `codex login` trong terminal. Không thử lại."),
    (("model is not supported", "model_not_found", "does not exist", "unsupported model"), BAD_MODEL,
     "model không dùng được với tài khoản này: hỏi người dùng, không tự đổi model."),
    (("usage limit", "rate limit", "quota", "429"), CODEX_ERR,
     "có vẻ hết quota hoặc bị giới hạn tốc độ: chờ rồi chạy lại; không tự đổi model / effort."),
    (("network", "connection", "dns", "timed out connecting"), CODEX_ERR,
     "có vẻ lỗi mạng: kiểm tra kết nối rồi chạy lại."),
    (("access is denied", "os error 5"), CODEX_ERR,
     "sandbox Windows bị từ chối truy cập: kiểm tra thư mục --cwd có đúng và tồn tại."),
]


def classify(res, info):
    """Mã thoát và gợi ý cho một lần chạy."""
    if res["timed_out"]:
        return TIMEOUT, None
    text = " ".join(info["errors"] + [res["stderr"][-2000:]]).lower()
    failed = res["rc"] != 0 or info["turn_failed"] or info["errors"]
    if failed:
        for keys, code, hint in HINTS:
            if any(k in text for k in keys):
                if info["answer"] and code == CODEX_ERR:
                    return ANSWER_THEN_ERROR, hint
                return code, hint
        return (ANSWER_THEN_ERROR if info["answer"] else CODEX_ERR), None
    if not info["answer"].strip():
        return CODEX_ERR, "codex trả lời rỗng."
    return OK, None


# ---------------------------------------------------------------- thư mục chạy và lịch sử

def new_run_dir(label):
    if os.environ.get("CODEX_SKILL_RUN_DIR"):  # job đặt sẵn thư mục chạy
        d = os.environ["CODEX_SKILL_RUN_DIR"]
    else:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        d = os.path.join(HOME, "runs", f"{stamp}-{label}")
    os.makedirs(d, exist_ok=True)
    return d


def record_usage(meta):
    os.makedirs(HOME, exist_ok=True)
    with open(os.path.join(HOME, "usage.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(meta, ensure_ascii=False) + "\n")


def last_thread(cwd):
    """thread_id gần nhất do skill này tạo trong cùng thư mục làm việc."""
    path = os.path.join(HOME, "usage.jsonl")
    best = None
    for line in read_text(path).splitlines():
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        if m.get("thread_id") and os.path.normcase(m.get("cwd") or "") == os.path.normcase(cwd):
            best = m["thread_id"]
    return best


# ---------------------------------------------------------------- lõi: một lần gọi codex

def pick_model(o, default_tier):
    """(model, effort, tier) sẽ truyền cho codex.

    --tier đặt cả hai; --model / --effort ghi đè phần tương ứng. Nêu --model mà
    không nêu --tier thì không áp tier mặc định (effort lấy từ --effort hoặc mặc định của model)."""
    tier = getattr(o, "tier", None)
    if not tier and not o.model:
        tier = default_tier
    m, e = TIERS[tier] if tier else (None, None)
    return o.model or m, o.effort or e, tier


def execute(o, task, label, sandbox="read-only", review=None, default_tier=None):
    """Dựng prompt và lệnh, chạy codex, in báo cáo. Trả mã thoát.

    review: None (exec thường) hoặc list tham số preset của `codex exec review`."""
    cwd = os.path.abspath(o.cwd or os.getcwd())
    if not os.path.isdir(cwd):
        say(f"thư mục làm việc không tồn tại: {cwd}")
        return BAD_ARGS
    prefix = codex_prefix()
    if not prefix:
        say("không tìm thấy `codex` trong PATH. Cài Codex CLI rồi chạy `codex login`.")
        return MISSING
    model_arg, effort_arg, tier = pick_model(o, default_tier)
    resolved = resolve_model(model_arg, effort_arg)
    if resolved is None:
        return BAD_MODEL
    model, effort, source = resolved
    if tier:
        source = f"tier {tier}" + (" + ghi đè" if (o.model or o.effort) else "")

    resume = getattr(o, "resume", None)
    if resume == "last":
        resume = last_thread(cwd)
        if not resume:
            say("chưa có hội thoại nào của skill trong thư mục này để nối tiếp (--resume last)")
            return BAD_ARGS

    root = git_root(cwd)
    run_dir = new_run_dir(label)
    before = snapshot(root)

    # Prompt: luật an toàn + ghi chú workspace + đề bài
    prompt = ""
    if task is not None:
        writable = "none (read-only)"
        if sandbox == "workspace-write":
            writable = ", ".join(getattr(o, "allow", None) or [cwd] + list(getattr(o, "add_dir", None) or []))
        prompt = PREAMBLE.format(writable=writable)
        if sandbox == "workspace-write":
            if root and before:
                prompt += ("Files that already have uncommitted changes (the user's own work): "
                           + ", ".join(sorted(before)[:50])
                           + ". Only continue editing them if the task covers them; never revert, overwrite, "
                             "stash or delete them.\n")
            elif not root:
                say("CẢNH BÁO: thư mục không nằm trong git: tệp codex sửa sẽ không review hay hoàn tác được bằng git")
        prompt += "\n" + task
    write_text(os.path.join(run_dir, "prompt.md"), prompt)

    # Tệp codex tự ghi / đọc (-o, --output-schema) đặt trong %TEMP%: trong app Claude desktop (gói MSIX),
    # %LOCALAPPDATA% bị ảo hóa và codex từ chối đường dẫn đó ("path contains a reparse point").
    io_dir = tempfile.mkdtemp(prefix="codex-skill-")
    last_md = os.path.join(io_dir, "last.md")
    cmd = list(prefix) + ["exec"]
    if resume:
        cmd += ["resume", resume]
    elif review is not None:
        cmd += ["review"] + review
    if not resume and review is None:
        cmd += ["-C", cwd, "-s", sandbox, "--color", "never"]
        for d in getattr(o, "add_dir", None) or []:
            cmd += ["--add-dir", os.path.abspath(d)]
        for img in getattr(o, "image", None) or []:
            cmd += ["-i", os.path.abspath(img)]
    else:
        cmd += ["-c", f'sandbox_mode="{sandbox}"']
    if not root:
        cmd += ["--skip-git-repo-check"]
    if model_arg:
        cmd += ["-m", model_arg]
    if effort_arg:
        cmd += ["-c", f'model_reasoning_effort="{effort_arg}"']
    if getattr(o, "schema", None):
        schema = o.schema
        if not os.path.isfile(schema):  # chuỗi JSON: ghi ra tệp
            json.loads(schema)
            write_text(os.path.join(run_dir, "schema.json"), schema)
            schema_path = os.path.join(io_dir, "schema.json")
            write_text(schema_path, schema)
            schema = schema_path
        cmd += ["--output-schema", os.path.abspath(schema)]
    if o.ephemeral:
        cmd += ["--ephemeral"]
    cmd += ["-c", trust_flag(cwd), "--json", "-o", last_md]
    # Review theo preset (--uncommitted / --base / --commit) không nhận prompt
    if not (review and task is None):
        cmd += ["-"]

    write_json(os.path.join(run_dir, "meta.json"), {
        "label": label, "cwd": cwd, "cmd": cmd, "sandbox": sandbox, "model": model, "effort": effort,
        "resume": resume, "started": dt.datetime.now().isoformat(timespec="seconds")})
    say(f"{label} | model={model or '?'} effort={effort or '?'} ({source}) | sandbox={sandbox} | cwd={cwd}")
    say(f"thư mục chạy: {run_dir}")

    t0 = time.time()
    res = run_codex(cmd, cwd, prompt if cmd[-1] == "-" else "", o.timeout, run_dir)
    info = summarize(res["events"])
    answer = read_text(last_md).strip() or info["answer"].strip()
    info["answer"] = answer
    write_text(os.path.join(run_dir, "response.md"), answer)
    shutil.rmtree(io_dir, ignore_errors=True)  # thư mục tạm do chính script tạo ở trên
    code, hint = classify(res, info)
    changed = changes(before, snapshot(root)) if root else []

    elapsed = time.time() - t0
    u = info["usage"]
    say(f"xong sau {elapsed:.0f} s | mã {code} | hội thoại={info['thread_id'] or '-'} | lệnh shell={info['commands']} "
        f"| token vào={u.get('input_tokens', 0)} (cache {u.get('cached_input_tokens', 0)}) ra={u.get('output_tokens', 0)} "
        f"suy luận={u.get('reasoning_output_tokens', 0)}")
    if label == "ask" and info["commands"]:
        say(f"lưu ý: ask dặn không dùng công cụ nhưng codex vẫn chạy {info['commands']} lệnh")
    for w in info["warnings"]:
        say(f"cảnh báo của codex: {w}")
    report_changes(changed, sandbox)
    if code == TIMEOUT:
        say(f"hết thời gian ({o.timeout} s), câu trả lời có thể dở dang.")
        if info["thread_id"]:
            say(f"nối tiếp được: run \"<lượt tiếp>\" --resume {info['thread_id']} --timeout <lớn hơn>, "
                "hoặc chạy bằng `job start`. Hỏi người dùng trước.")
    if code not in (OK, TIMEOUT):
        say(f"lỗi gốc của codex (mã thoát của codex: {res['rc']}):")
        for e in info["errors"]:
            print("  " + e)
        tail = res["stderr"].strip().splitlines()[-20:]
        for line in tail:
            print("  " + line)
        if hint:
            say("gợi ý: " + hint)
    if getattr(o, "digest", False) and len(answer) > 8000:
        say(f"cảnh báo: digest dài {len(answer)} ký tự (> 8000)")
    if getattr(o, "schema", None) and answer:
        try:
            write_json(os.path.join(run_dir, "structured.json"), json.loads(answer))
            say("kết quả có cấu trúc: structured.json")
        except json.JSONDecodeError:
            say("cảnh báo: câu trả lời không phải JSON hợp lệ theo --schema")

    record_usage({"time": dt.datetime.now().isoformat(timespec="seconds"), "label": label, "cwd": cwd,
                  "tier": tier, "model": model, "effort": effort, "sandbox": sandbox, "thread_id": info["thread_id"],
                  "exit": code, "seconds": round(elapsed, 1), "usage": u, "run_dir": run_dir,
                  "changed": changed[:50]})
    if answer:
        print("-" * 60)
        print(answer[:o.max_print] + (f"\n... (cắt ở {o.max_print} ký tự; đầy đủ: {run_dir}\\response.md)"
                                      if len(answer) > o.max_print else ""))
    return code


# ---------------------------------------------------------------- các lệnh

def read_prompt(o):
    parts = []
    if getattr(o, "prompt_file", None):
        parts.append(read_text(o.prompt_file))
    if getattr(o, "prompt", None):
        parts.append(o.prompt)
    return "\n\n".join(p for p in parts if p.strip())


def cmd_ask(o):
    if not o.prompt:
        say("thiếu câu hỏi")
        return BAD_ARGS
    return execute(o, o.prompt + ASK_NOTE, "ask", default_tier="std")


def cmd_run(o):
    task = read_prompt(o)
    if not task:
        say("thiếu prompt (đối số hoặc --prompt-file)")
        return BAD_ARGS
    if o.role == "research":
        task += RESEARCH_NOTE
    if o.digest:
        task += DIGEST_NOTE.format(words=o.digest_words)
    if o.allow and o.sandbox != "workspace-write":
        say("--allow chỉ có nghĩa với --sandbox workspace-write")
        return BAD_ARGS
    # Có ảnh đính kèm thì mặc định tier vision
    return execute(o, task, "run", sandbox=o.sandbox, default_tier="vision" if o.image else "std")


def cmd_review(o):
    presets = [x for x in (o.uncommitted, o.base, o.commit) if x]
    if o.plan:
        if presets:
            say("--plan không dùng chung với --uncommitted / --base / --commit")
            return BAD_ARGS
        missing = [f for f in o.plan if not os.path.isfile(os.path.join(o.cwd or ".", f))]
        if missing:
            say(f"không thấy tệp: {', '.join(missing)}")
            return BAD_ARGS
        task = PLAN_NOTE.format(files=", ".join(o.plan))
        if o.adversarial:
            task += ADVERSARIAL_NOTE
        if o.focus:
            task += f"\nFocus especially on: {o.focus}"
        return execute(o, task, "review-plan", default_tier="pro")
    if len(presets) > 1:
        say("chỉ chọn một trong --uncommitted / --base / --commit")
        return BAD_ARGS
    if not git_root(os.path.abspath(o.cwd or ".")):
        say("review diff cần thư mục nằm trong git (hoặc dùng --plan)")
        return BAD_ARGS
    if not (o.focus or o.adversarial):
        # Preset gốc của codex: không kèm prompt
        preset = ["--uncommitted"] if (o.uncommitted or not presets) else (
            ["--base", o.base] if o.base else ["--commit", o.commit])
        return execute(o, None, "review", review=preset, default_tier="pro")
    # Có --focus / --adversarial: codex không cho kèm prompt với preset, nên tự mô tả mục tiêu
    if o.base:
        target = f"the changes on this branch against base branch '{o.base}' (git diff {o.base}...HEAD)"
    elif o.commit:
        target = f"the changes introduced by commit {o.commit} (git show {o.commit})"
    else:
        target = "the uncommitted changes (git diff HEAD, plus untracked files from git status)"
    task = REVIEW_NOTE.format(target=target)
    if o.adversarial:
        task += ADVERSARIAL_NOTE
    if o.focus:
        task += f"\nFocus especially on: {o.focus}"
    return execute(o, task, "review", review=[], default_tier="pro")


def cmd_models(o):
    models = load_models()
    if models is None:
        say(f"không đọc được {os.path.join(CODEX_HOME, 'models_cache.json')}: chạy `codex` một lần để tạo")
        return MISSING
    m, e = config_defaults()
    say(f"mặc định trong config.toml: model={m or '-'} effort={e or '-'} (chỉ dùng khi nêu --model mà không nêu --effort)")
    say("tier của skill:")
    slugs = {x["slug"]: x for x in models}
    for name, (tm, te) in TIERS.items():
        ok = tm in slugs and te in slugs[tm]["efforts"]
        print(f"  {name}: {tm} · {te}" + ("" if ok else "  (KHÔNG có trong catalogue)"))
    say("model trong catalogue:")
    print_models(models)
    return OK


def cmd_doctor(o):
    bad = 0
    prefix = codex_prefix()
    if not prefix:
        say("LỖI: không tìm thấy codex trong PATH")
        return MISSING
    r = subprocess.run(prefix + ["--version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    say(f"codex: {prefix[-1]} | {r.stdout.strip() or r.stderr.strip()}")
    r = subprocess.run(prefix + ["login", "status"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    status = (r.stdout + r.stderr).strip()
    if r.returncode != 0 or "not logged" in status.lower():
        say(f"LỖI: chưa đăng nhập ({status}). Chạy `codex login`.")
        bad = NOT_LOGGED_IN
    else:
        say(f"đăng nhập: {status}")
    models = load_models()
    if models is None:
        say("CẢNH BÁO: thiếu models_cache.json (không kiểm tra được --model / --effort)")
    else:
        say(f"catalogue: {len(models)} model")
        slugs = {x["slug"]: x for x in models}
        for name, (tm, te) in TIERS.items():
            if tm not in slugs or te not in slugs[tm]["efforts"]:
                say(f"CẢNH BÁO: tier {name} ({tm} · {te}) không có trong catalogue: sửa TIERS trong codex_run.py")
    m, e = config_defaults()
    say(f"mặc định config.toml: model={m or '-'} effort={e or '-'}")
    say("git: " + ("có" if shutil.which("git") else "KHÔNG có (mất kiểm tra workspace)"))
    say(f"dữ liệu chạy: {HOME}")
    if o.smoke and not bad:
        say("smoke: gọi ask một lần")
        o2 = argparse.Namespace(prompt="Reply with exactly: OK", cwd=tempfile.gettempdir(), model=o.model,
                                effort=o.effort, tier=o.tier, timeout=180, max_print=200, ephemeral=True)
        bad = execute(o2, o2.prompt, "ask", default_tier="lo")
    return bad


# ---------------------------------------------------------------- job nền

def job_dir(job_id):
    return os.path.join(HOME, "jobs", job_id)


def job_state(job_id):
    """('running'|'done'|'cancelled'|'died'|'missing', exit_code)."""
    d = job_dir(job_id)
    job = read_json(os.path.join(d, "job.json"))
    if not job:
        return "missing", None
    if job.get("cancelled"):
        return "cancelled", JOB_CANCELLED
    code = read_text(os.path.join(d, "exit_code")).strip()
    if code:
        return "done", int(code)
    if pid_alive(job.get("pid", -1), job.get("created")):
        return "running", JOB_RUNNING
    time.sleep(0.5)  # tránh đua với lúc ghi exit_code
    code = read_text(os.path.join(d, "exit_code")).strip()
    return ("done", int(code)) if code else ("died", JOB_DIED)


def start_job(args, cwd, parent=None):
    job_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex()
    d = job_dir(job_id)
    os.makedirs(d)
    if "--timeout" not in args:
        args = args + ["--timeout", "3600"]
    job = {"id": job_id, "args": args, "cwd": cwd, "parent": parent,
           "started": dt.datetime.now().isoformat(timespec="seconds")}
    write_json(os.path.join(d, "job.json"), job)
    env = dict(os.environ, CODEX_SKILL_RUN_DIR=os.path.join(d, "run"))
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    with open(os.path.join(d, "stdout.log"), "wb") as out:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "_job-exec", job_id], cwd=cwd, env=env,
                             stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                             creationflags=flags, close_fds=True, start_new_session=os.name != "nt")
    job.update(pid=p.pid, created=proc_created(p.pid))
    write_json(os.path.join(d, "job.json"), job)
    say(f"job {job_id} đã chạy nền: {' '.join(args[:1])} (pid {p.pid})")
    say(f"chờ: job wait {job_id} --timeout 10m  (chạy bằng Bash run_in_background)")
    return job_id


def job_exec(job_id):
    """Tiến trình con của job: chạy lệnh rồi ghi exit_code."""
    d = job_dir(job_id)
    job = read_json(os.path.join(d, "job.json"))
    try:
        code = main([sys.argv[0]] + job["args"])
    except Exception as exc:  # ghi lỗi để job không "chết im lặng"
        print(f"[codex] job lỗi: {exc!r}", flush=True)
        code = CODEX_ERR
    sys.stdout.flush()
    write_text(os.path.join(d, "exit_code"), str(code))
    return code


def parse_duration(text):
    text = str(text).strip().lower()
    mult = {"s": 1, "m": 60, "h": 3600}.get(text[-1:], None)
    return float(text[:-1]) * mult if mult else float(text)


def print_job_report(job_id, state, code):
    d = job_dir(job_id)
    say(f"job {job_id}: {state}" + (f" (mã {code})" if code is not None else ""))
    if state == "died":
        job = read_json(os.path.join(d, "job.json")) or {}
        say(f"job dừng bất thường (pid {job.get('pid')}); đuôi stdout:")
        print(read_text(os.path.join(d, "stdout.log"))[-2000:])
        say(f"stderr codex: {os.path.join(d, 'run', 'stderr.log')}. Có thể chạy lại: job start {' '.join(job.get('args', []))}")
    elif state in ("done", "cancelled"):
        print(read_text(os.path.join(d, "stdout.log")))


def cmd_job(o):
    a = o.job_args
    if not a:
        say("thiếu lệnh con của job: start / wait / result / observe / status / cancel / continue")
        return BAD_ARGS
    sub, rest = a[0], a[1:]
    if sub == "start":
        if not rest or rest[0] not in ("run", "review", "ask"):
            say("job start <run|review|ask> <tham số...>")
            return BAD_ARGS
        start_job(rest, os.path.abspath(o.cwd or os.getcwd()))
        return OK
    if sub == "status" and not rest:
        root = os.path.join(HOME, "jobs")
        for jid in sorted(os.listdir(root) if os.path.isdir(root) else [])[-20:]:
            state, code = job_state(jid)
            job = read_json(os.path.join(job_dir(jid), "job.json")) or {}
            print(f"  {jid}  {state:9} {code if code is not None else '':>3}  {' '.join(job.get('args', [])[:2])[:70]}")
        return OK
    if not rest:
        say(f"job {sub} cần ID")
        return BAD_ARGS
    job_id = rest[0]
    state, code = job_state(job_id)
    if state == "missing":
        say(f"không có job {job_id}")
        return BAD_ARGS
    if sub == "status":
        say(f"job {job_id}: {state}" + (f" (mã {code})" if code is not None else ""))
        return OK
    if sub == "wait":
        limit = parse_duration(rest[rest.index("--timeout") + 1]) if "--timeout" in rest else 600
        end = time.time() + limit
        while state == "running" and time.time() < end:
            time.sleep(2)
            state, code = job_state(job_id)
        if state == "running":
            say(f"job {job_id} vẫn chạy sau {limit:.0f} s (job KHÔNG bị dừng): chờ tiếp bằng job wait")
            return JOB_RUNNING
        print_job_report(job_id, state, code)
        return code
    if sub == "result":
        if state == "running":
            say(f"job {job_id} còn chạy")
            return JOB_RUNNING
        print_job_report(job_id, state, code)
        return code
    if sub == "observe":
        p = read_json(os.path.join(job_dir(job_id), "run", "progress.json")) or {}
        say(f"job {job_id}: {state} | hội thoại={p.get('thread_id')} | lệnh={p.get('commands')} "
            f"| tệp sửa={p.get('file_changes')} | cập nhật {time.time() - p.get('updated', time.time()):.0f} s trước")
        for it in p.get("items", []):
            print(f"  - {it['type']}: {it['desc']}" + (f" (exit {it['exit_code']})" if it.get("exit_code") is not None else ""))
        if p.get("text_tail"):
            print("  câu trả lời gần nhất (đuôi):\n" + p["text_tail"])
        say("đây là ảnh chụp, không phải báo cáo và không có nghĩa là cần can thiệp")
        return OK
    if sub == "cancel":
        if state != "running":
            say(f"job {job_id} không chạy ({state})")
            return code if code is not None else OK
        job = read_json(os.path.join(job_dir(job_id), "job.json"))
        kill_tree(job["pid"])
        for _ in range(50):
            if not pid_alive(job["pid"], job.get("created")):
                break
            time.sleep(0.2)
        job["cancelled"] = True
        write_json(os.path.join(job_dir(job_id), "job.json"), job)
        say(f"đã hủy job {job_id}. Tệp codex đã ghi KHÔNG được hoàn tác; xem git status.")
        return JOB_CANCELLED
    if sub == "continue":
        if state == "running":
            say("job còn chạy: chờ hoặc hủy trước")
            return JOB_RUNNING
        meta = read_json(os.path.join(job_dir(job_id), "run", "meta.json")) or {}
        thread = None
        for line in read_text(os.path.join(job_dir(job_id), "run", "events.jsonl")).splitlines():
            if '"thread.started"' in line:
                thread = json.loads(line).get("thread_id")
        if not thread:
            say("job không có hội thoại để nối tiếp")
            return BAD_ARGS
        turn = rest[1] if len(rest) > 1 and not rest[1].startswith("--") else "Continue the task."
        extra = [x for x in rest[1:] if x != turn]
        args = ["run", turn, "--resume", thread, "--cwd", meta.get("cwd") or os.getcwd()]
        old = read_json(os.path.join(job_dir(job_id), "job.json"))["args"]
        for flag in ("--tier", "--model", "--effort"):  # giữ tier / model / effort đã dùng nếu không ghi đè
            if flag in old and flag not in extra:
                args += [flag, old[old.index(flag) + 1]]
        start_job(args + extra, meta.get("cwd") or os.getcwd(), parent=job_id)
        return OK
    say(f"lệnh job không rõ: {sub}")
    return BAD_ARGS


# ---------------------------------------------------------------- tham số

def common(p):
    p.add_argument("--cwd", help="thư mục codex làm việc (mặc định: thư mục hiện tại)")
    p.add_argument("--tier", choices=list(TIERS), help="lo / std / vision / pro / max (xem lệnh models)")
    p.add_argument("--model", "-m", help="model codex (ghi đè model của tier)")
    p.add_argument("--effort", choices=EFFORTS, help="model_reasoning_effort")
    p.add_argument("--timeout", type=float, default=600, help="giây (mặc định 600)")
    p.add_argument("--max-print", type=int, default=6000)
    p.add_argument("--ephemeral", action="store_true", help="không lưu phiên codex (không nối tiếp được)")
    p.add_argument("--add-dir", action="append", help="thư mục ghi thêm (workspace-write)")


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--tier", choices=list(TIERS))
    p.add_argument("--model")
    p.add_argument("--effort", choices=EFFORTS)

    sub.add_parser("models")

    p = sub.add_parser("ask")
    p.add_argument("prompt", nargs="?")
    common(p)

    p = sub.add_parser("run")
    p.add_argument("prompt", nargs="?")
    p.add_argument("--prompt-file")
    p.add_argument("--sandbox", choices=["read-only", "workspace-write"], default="read-only")
    p.add_argument("--allow", action="append", help="đường dẫn được ghi (nêu trong prompt)")
    p.add_argument("--resume", help="ID hội thoại codex, hoặc 'last' (hội thoại gần nhất của skill ở thư mục này)")
    p.add_argument("--image", "-i", action="append")
    p.add_argument("--schema", help="JSON Schema (chuỗi hoặc tệp) cho câu trả lời cuối")
    p.add_argument("--digest", action="store_true")
    p.add_argument("--digest-words", type=int, default=400)
    p.add_argument("--role", choices=["research"])
    common(p)

    p = sub.add_parser("review")
    p.add_argument("--uncommitted", action="store_true")
    p.add_argument("--base")
    p.add_argument("--commit")
    p.add_argument("--plan", nargs="+")
    p.add_argument("--focus")
    p.add_argument("--adversarial", action="store_true")
    common(p)

    p = sub.add_parser("job")
    p.add_argument("job_args", nargs=argparse.REMAINDER)
    p.add_argument("--cwd")

    p = sub.add_parser("_job-exec")
    p.add_argument("job_id")
    return ap


def main(argv):
    o = parser().parse_args(argv[1:])
    if o.cmd == "_job-exec":
        return job_exec(o.job_id)
    if o.cmd == "job":
        return cmd_job(o)
    return {"doctor": cmd_doctor, "models": cmd_models, "ask": cmd_ask, "run": cmd_run,
            "review": cmd_review}[o.cmd](o)


if __name__ == "__main__":
    setup_stdout()
    sys.exit(main(sys.argv))
