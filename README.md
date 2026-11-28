# codex-delegate

Skill cho Claude Code để điều phối OpenAI Codex CLI (`codex exec`), kèm subagent `codex-delegate`. Cùng kiểu với [agy-skill](https://github.com/duylong1509/agy-skill). Hướng dẫn chi tiết nằm trong [SKILL.md](SKILL.md).

## Chức năng
- `ask`: hỏi nhanh một câu, không dùng công cụ (cũng là phép thử cài đặt).
- `run`: một lượt hoặc nối tiếp hội thoại (`--resume last|ID`), tóm tắt (`--digest`), hợp đồng bằng chứng (`--role research`), kết quả theo JSON schema, đính kèm ảnh, quyền ghi có kiểm soát (`--sandbox workspace-write --allow ...`).
- `review`: preset gốc của Codex (`--uncommitted`, `--base`, `--commit`), hoặc review có trọng tâm / phản biện (`--focus`, `--adversarial`), hoặc review kế hoạch (`--plan`).
- `job`: chạy nền: start, wait (mã thoát theo trạng thái), observe, result, continue, status, cancel.
- Mọi lần chạy: kiểm tra `--model` / `--effort` với catalogue của Codex, ghi sự kiện JSONL ngay khi nhận, so `git status` trước và sau (cảnh báo khi lệnh chỉ đọc mà tệp đổi), giữ nguyên văn lỗi của Codex, ghi `usage.jsonl`.
- `doctor` (`--smoke` gọi thử một lần), `models`.
- Năm tier: `lo` (gpt-6-luna · low), `std` (gpt-6.2-sol · medium, mặc định), `vision` (gpt-6.1-terra · medium), `pro` (gpt-6.2-astra · high, mặc định của review), `max` (gpt-6.2-astra · xhigh). `--model` / `--effort` ghi đè được.

## Test
```bash
python -m pytest -q tests
```
Chạy offline với codex giả (`tests/fake_codex.py`), không tốn quota.

## Cài trên máy mới (Windows)
Cần có trước: Codex CLI đã cài và đăng nhập (`codex login`), Python 3.11+, git, gh.

```bash
git clone https://github.com/duylong1509/codex-delegate.git ~/.claude/skills/codex
```
```bash
python ~/.claude/skills/codex/install.py
```

`install.py` chép subagent vào `~/.claude/agents/` (backup bản cũ nếu khác) rồi chạy `doctor`. Cài xong thì mở phiên Claude Code mới.

## Cập nhật
Sau khi sửa trên một máy: commit rồi `git push`. Trên các máy khác:

```bash
git -C ~/.claude/skills/codex pull --ff-only
```
```bash
python ~/.claude/skills/codex/install.py
```

Bản gốc của subagent là [agents/codex-delegate.md](agents/codex-delegate.md); sửa ở đó chứ đừng sửa bản đã chép.

## Dữ liệu riêng từng máy
`%LOCALAPPDATA%\codex-skill\` chứa các lần chạy, job và `usage.jsonl`. Không nằm trong repo.
