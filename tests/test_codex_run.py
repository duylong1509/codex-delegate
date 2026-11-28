"""Test offline cho codex_run.py với codex giả (tests/fake_codex.py)."""
import json
import os
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "codex_run.py")
FAKE = os.path.join(HERE, "fake_codex.py")

def model(slug, efforts, default="medium"):
    return {"slug": slug, "visibility": "list", "default_reasoning_level": default,
            "supported_reasoning_levels": [{"effort": e} for e in efforts]}


ALL = ("low", "medium", "high", "xhigh")
MODELS = {"models": [
    model("m-big", ALL), model("m-small", ("low", "medium"), "low"),
    # các model mà TIERS trỏ tới
    model("gpt-6-luna", ALL), model("gpt-6.2-sol", ALL), model("gpt-6.1-terra", ALL), model("gpt-6.2-astra", ALL),
]}


@pytest.fixture
def env(tmp_path):
    codex_home = tmp_path / "codex_home"
    codex_home.mkdir()
    (codex_home / "models_cache.json").write_text(json.dumps(MODELS), encoding="utf-8")
    (codex_home / "config.toml").write_text('model = "m-big"\nmodel_reasoning_effort = "medium"\n',
                                            encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    e = dict(os.environ, CODEX_SKILL_CODEX=FAKE, CODEX_SKILL_HOME=str(tmp_path / "skill_home"),
             CODEX_HOME=str(codex_home), FAKE_CODEX_LOG=str(tmp_path / "calls.jsonl"))
    e.pop("FAKE_CODEX_MODE", None)
    e.pop("CODEX_SKILL_RUN_DIR", None)
    return {"env": e, "work": work, "tmp": tmp_path}


def run(env, *args, cwd=None, **extra):
    e = dict(env["env"], **extra)
    r = subprocess.run([sys.executable, SCRIPT, *args], cwd=cwd or env["work"], env=e, capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    return r.returncode, r.stdout + r.stderr


def calls(env):
    path = env["tmp"] / "calls.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def git_init(path):
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "i",
                                                 "--allow-empty"]):
        subprocess.run(["git", *args], cwd=path, check=True, capture_output=True)


def test_ask_ok_defaults(env):
    code, out = run(env, "ask", "2+2?")
    assert code == 0, out
    assert "FAKE ANSWER" in out
    assert "model=gpt-6.2-sol effort=medium (tier std)" in out
    c = calls(env)[-1]
    assert "-s" in c["argv"] and c["argv"][c["argv"].index("-s") + 1] == "read-only"
    assert c["argv"][c["argv"].index("-m") + 1] == "gpt-6.2-sol"
    assert 'model_reasoning_effort="medium"' in c["argv"]
    assert "--skip-git-repo-check" in c["argv"]  # thư mục không phải git
    assert any(a.startswith('projects."') and a.endswith('.trust_level="trusted"') for a in c["argv"])
    assert "Rules for this run" in c["stdin"] and "2+2?" in c["stdin"]
    usage = (env["tmp"] / "skill_home" / "usage.jsonl").read_text(encoding="utf-8")
    assert "thread-fake-1" in usage


@pytest.mark.parametrize("tier,model_slug,effort", [
    ("lo", "gpt-6-luna", "low"), ("vision", "gpt-6.1-terra", "medium"),
    ("pro", "gpt-6.2-astra", "high"), ("max", "gpt-6.2-astra", "xhigh")])
def test_tier_sets_model_and_effort(env, tier, model_slug, effort):
    code, out = run(env, "run", "x", "--tier", tier)
    assert code == 0 and f"(tier {tier})" in out
    argv = calls(env)[-1]["argv"]
    assert argv[argv.index("-m") + 1] == model_slug and f'model_reasoning_effort="{effort}"' in argv


def test_effort_overrides_tier(env):
    code, out = run(env, "run", "x", "--tier", "pro", "--effort", "low")
    assert code == 0 and "tier pro + ghi đè" in out
    argv = calls(env)[-1]["argv"]
    assert argv[argv.index("-m") + 1] == "gpt-6.2-astra" and 'model_reasoning_effort="low"' in argv


def test_model_without_tier_skips_default_tier(env):
    code, out = run(env, "run", "x", "--model", "m-small")
    # effort lấy từ config.toml (medium), vì codex đọc config khi không có -c model_reasoning_effort
    assert code == 0 and "model=m-small effort=medium (tham số)" in out
    assert not any(a.startswith("model_reasoning_effort") for a in calls(env)[-1]["argv"])


def test_image_defaults_to_vision(env):
    img = env["work"] / "a.png"
    img.write_bytes(b"\x89PNG")
    code, out = run(env, "run", "describe", "-i", str(img))
    assert code == 0 and "(tier vision)" in out


def test_unknown_model_stops(env):
    code, out = run(env, "run", "x", "--model", "nope")
    assert code == 14
    assert "m-big" in out and not calls(env)


def test_unsupported_effort_stops(env):
    code, out = run(env, "run", "x", "--model", "m-small", "--effort", "xhigh")
    assert code == 14 and "low, medium" in out


def test_bad_model_from_codex(env):
    code, out = run(env, "run", "x", FAKE_CODEX_MODE="bad_model")
    assert code == 14 and "not supported" in out


def test_not_logged_in(env):
    code, out = run(env, "run", "x", FAKE_CODEX_MODE="not_logged_in")
    assert code == 4


def test_empty_answer(env):
    code, out = run(env, "run", "x", FAKE_CODEX_MODE="empty")
    assert code == 3


def test_answer_then_error(env):
    code, out = run(env, "run", "x", FAKE_CODEX_MODE="answer_then_error")
    assert code == 17 and "FAKE ANSWER" in out


def test_timeout(env):
    code, out = run(env, "run", "x", "--timeout", "2", FAKE_CODEX_MODE="sleep", FAKE_CODEX_SLEEP="30")
    assert code == 12 and "--resume thread-fake-1" in out


def test_readonly_change_warns(env):
    git_init(env["work"])
    code, out = run(env, "run", "x", FAKE_CODEX_MODE="write")
    assert code == 0
    assert "CẢNH BÁO: lệnh chỉ đọc" in out and "new.txt" in out
    assert "--skip-git-repo-check" not in calls(env)[-1]["argv"]


def test_workspace_write_lists_dirty_files(env):
    (env["work"] / "a.txt").write_text("1", encoding="utf-8")
    git_init(env["work"])
    (env["work"] / "a.txt").write_text("2", encoding="utf-8")
    code, out = run(env, "run", "x", "--sandbox", "workspace-write", "--allow", "src", FAKE_CODEX_MODE="write")
    assert code == 0 and "tệp đổi trong lúc chạy" in out
    c = calls(env)[-1]
    assert "workspace-write" in c["argv"]
    assert "Writable paths: src" in c["stdin"] and "a.txt" in c["stdin"]


def test_allow_needs_workspace_write(env):
    code, _ = run(env, "run", "x", "--allow", "src")
    assert code == 2


def test_resume_last(env):
    assert run(env, "run", "first")[0] == 0
    code, out = run(env, "run", "again", "--resume", "last")
    assert code == 0
    argv = calls(env)[-1]["argv"]
    assert argv[argv.index("resume") + 1] == "thread-fake-1"
    assert 'sandbox_mode="read-only"' in argv


def test_resume_last_without_history(env):
    assert run(env, "run", "x", "--resume", "last")[0] == 2


def test_review_preset_has_no_prompt(env):
    git_init(env["work"])
    code, out = run(env, "review")
    assert code == 0, out
    argv = calls(env)[-1]["argv"]
    assert argv[:3] == ["exec", "review", "--uncommitted"] and argv[-1] != "-"
    assert argv[argv.index("-m") + 1] == "gpt-6.2-astra" and 'model_reasoning_effort="high"' in argv


def test_review_focus_uses_custom_prompt(env):
    git_init(env["work"])
    code, out = run(env, "review", "--base", "main", "--adversarial", "--focus", "units")
    assert code == 0
    c = calls(env)[-1]
    assert c["argv"][:2] == ["exec", "review"] and "--base" not in c["argv"] and c["argv"][-1] == "-"
    assert "main...HEAD" in c["stdin"] and "adversarial" in c["stdin"] and "units" in c["stdin"]


def test_review_plan(env):
    (env["work"] / "PLAN.md").write_text("# plan", encoding="utf-8")
    code, out = run(env, "review", "--plan", "PLAN.md")
    assert code == 0
    c = calls(env)[-1]
    assert c["argv"][:2] == ["exec", "-C"] and "PLAN.md" in c["stdin"]


def test_review_needs_git(env):
    assert run(env, "review")[0] == 2


def test_schema_written(env):
    code, out = run(env, "run", "x", "--schema", '{"type":"object"}', FAKE_CODEX_ANSWER='{"a": 1}')
    assert code == 0 and "structured.json" in out
    assert "--output-schema" in calls(env)[-1]["argv"]


def test_models_and_doctor(env):
    code, out = run(env, "models")
    assert code == 0 and "m-small" in out and "model=m-big" in out
    assert "std: gpt-6.2-sol · medium" in out and "KHÔNG có" not in out
    code, out = run(env, "doctor")
    assert code == 0 and "Logged in" in out


def test_job_lifecycle(env):
    code, out = run(env, "job", "start", "run", "hello")
    assert code == 0, out
    job_id = out.split("job ")[1].split()[0]
    code, out = run(env, "job", "wait", job_id, "--timeout", "60s")
    assert code == 0 and "FAKE ANSWER" in out
    code, out = run(env, "job", "result", job_id)
    assert code == 0
    code, out = run(env, "job", "status")
    assert job_id in out and "done" in out
    code, out = run(env, "job", "continue", job_id, "more please")
    assert code == 0
    new_id = out.split("job ")[1].split()[0]
    assert run(env, "job", "wait", new_id, "--timeout", "60s")[0] == 0
    argv = calls(env)[-1]["argv"]
    assert argv[argv.index("resume") + 1] == "thread-fake-1"


def test_install_copies_and_backs_up(tmp_path):
    install = os.path.join(HERE, "..", "install.py")
    claude = tmp_path / ".claude"
    (claude / "agents").mkdir(parents=True)
    (claude / "agents" / "codex-delegate.md").write_text("old", encoding="utf-8")
    r = subprocess.run([sys.executable, install, "--claude-dir", str(claude), "--no-doctor"], capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (claude / "skills" / "codex" / "scripts" / "codex_run.py").exists()
    assert "name: codex-delegate" in (claude / "agents" / "codex-delegate.md").read_text(encoding="utf-8")
    assert list((claude / "agents").glob("codex-delegate.md.bak.*"))


def test_job_wait_expires_then_cancel(env):
    code, out = run(env, "job", "start", "run", "slow", FAKE_CODEX_MODE="sleep", FAKE_CODEX_SLEEP="60")
    job_id = out.split("job ")[1].split()[0]
    time.sleep(1)
    code, out = run(env, "job", "wait", job_id, "--timeout", "2s")
    assert code == 10 and "KHÔNG bị dừng" in out
    code, out = run(env, "job", "observe", job_id)
    assert code == 0 and "ảnh chụp" in out
    code, out = run(env, "job", "cancel", job_id)
    assert code == 11
    assert run(env, "job", "wait", job_id, "--timeout", "5s")[0] == 11
