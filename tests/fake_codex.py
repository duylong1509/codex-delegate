"""Codex CLI giả cho test (không gọi model).

Hành vi theo biến FAKE_CODEX_MODE: ok (mặc định), bad_model, not_logged_in, empty,
sleep (ngủ FAKE_CODEX_SLEEP giây), write (ghi tệp FAKE_CODEX_WRITE trong cwd), answer_then_error.
Mỗi lần gọi ghi argv + stdin vào FAKE_CODEX_LOG (JSONL) để test kiểm tra.
"""
import json
import os
import sys
import time


def emit(obj):
    print(json.dumps(obj), flush=True)


def main(argv):
    if argv[:1] == ["--version"]:
        print("codex-cli 0.0.0-fake")
        return 0
    if argv[:2] == ["login", "status"]:
        if os.environ.get("FAKE_CODEX_MODE") == "not_logged_in":
            print("Not logged in")
            return 1
        print("Logged in using ChatGPT")
        return 0
    stdin = "" if sys.stdin is None else sys.stdin.read()
    log = os.environ.get("FAKE_CODEX_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"argv": argv, "stdin": stdin, "cwd": os.getcwd()}) + "\n")
    out = argv[argv.index("-o") + 1] if "-o" in argv else None
    mode = os.environ.get("FAKE_CODEX_MODE", "ok")
    emit({"type": "thread.started", "thread_id": "thread-fake-1"})
    emit({"type": "turn.started"})
    if mode == "bad_model":
        msg = "The 'x' model is not supported when using Codex with a ChatGPT account."
        emit({"type": "error", "message": msg})
        emit({"type": "turn.failed", "error": {"message": msg}})
        return 1
    if mode == "not_logged_in":
        emit({"type": "turn.failed", "error": {"message": "401 Unauthorized: please login"}})
        return 1
    if mode == "sleep":
        time.sleep(float(os.environ.get("FAKE_CODEX_SLEEP", "30")))
    if mode == "write":
        name = os.environ.get("FAKE_CODEX_WRITE", "new.txt")
        with open(name, "w", encoding="utf-8") as fh:
            fh.write("written by fake codex\n")
        emit({"type": "item.completed", "item": {"id": "i1", "type": "file_change",
                                                  "changes": [{"path": name, "kind": "add"}]}})
    emit({"type": "item.completed", "item": {"id": "i0", "type": "command_execution", "command": "echo hi",
                                              "exit_code": 0}}) if mode == "cmd" else None
    text = "" if mode == "empty" else os.environ.get("FAKE_CODEX_ANSWER", "FAKE ANSWER")
    if text:
        emit({"type": "item.completed", "item": {"id": "i2", "type": "agent_message", "text": text}})
    if out and text:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
    if mode == "answer_then_error":
        emit({"type": "error", "message": "stream disconnected: network error"})
        return 1
    emit({"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 50,
                                               "output_tokens": 7, "reasoning_output_tokens": 3}})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
