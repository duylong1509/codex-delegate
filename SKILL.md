---
name: codex
description: Gọi OpenAI Codex CLI (codex exec, model GPT) khi người dùng yêu cầu rõ dùng Codex - hỏi nhanh, nghiên cứu mã / tài liệu, review chéo diff hoặc kế hoạch, đọc ảnh, giao việc có quyền ghi (chỉ khi được cho phép), job nền (wait / observe / continue), nối tiếp hội thoại, subagent codex-delegate (chỉ khi được yêu cầu). Chọn tier lo / std / vision / pro / max theo loại việc, hoặc model + effort người dùng nêu.
---

# Gọi OpenAI Codex CLI (codex)

Mọi lần gọi đi qua `scripts/codex_run.py` (thư mục skill: `~/.claude/skills/codex/`, tức `%USERPROFILE%\.claude\skills\codex\`). Script chạy `codex exec --json` không tương tác, đưa prompt qua stdin, ghi prompt, sự kiện JSONL, câu trả lời và stderr vào một thư mục chạy dưới `%LOCALAPPDATA%\codex-skill\runs\`, in phần đầu ngắn kèm câu trả lời (cắt ở `--max-print`, mặc định 6000 ký tự), rồi ghi một dòng vào `usage.jsonl`.

## Khi nào dùng
- Chỉ khi người dùng nói rõ "gọi Codex", "nhờ Codex", "dùng GPT/Codex"... Gọi Codex là gửi nội dung ra dịch vụ bên ngoài (OpenAI).
- **Quyền ghi** (`--sandbox workspace-write`) và **subagent `codex-delegate`**: chỉ khi người dùng ra lệnh rõ cho chính việc đó. Lời đồng ý trước đó không áp dụng cho việc sau.
- Không gửi khóa API, mật khẩu, token hay dữ liệu nhạy cảm tới Codex.

## Chọn tier
| Tier | Model · effort | Dùng cho |
|---|---|---|
| `lo` | `gpt-6-luna` · low | Việc vặt: định dạng, tra cứu ngắn, câu hỏi một dòng |
| `std` | `gpt-6.2-sol` · medium | **Mặc định**: code thường ngày, hỏi đáp kỹ thuật, tóm tắt, khung mã / test |
| `vision` | `gpt-6.1-terra` · medium | Đọc ảnh, ảnh chụp màn hình, bản vẽ |
| `pro` | `gpt-6.2-astra` · high | Review diff / kế hoạch, nghiên cứu tài liệu kỹ thuật, lỗi khó |
| `max` | `gpt-6.2-astra` · xhigh | Phản biện thiết kế, logic tính toán quan trọng (hỏi người dùng trước) |

- Bảng chọn theo mô tả model trong catalogue của Codex (2026-11-28), chưa đo chất lượng / tốc độ thực tế. Mô tả: astra "most capable", sol "fast, go-to for coding", terra "visual understanding and computer use", luna "fast and affordable for easier tasks".
- Người dùng nêu tier, model hay effort thì dùng đúng như vậy. Không nêu thì Claude tự chọn tier theo bảng. Phân vân giữa hai tier, hoặc việc tốn nhiều (`max`, job dài, quyền ghi) thì hỏi.
- Kết quả dùng cho tính toán, thiết kế hay cách hiểu tiêu chuẩn thì không dùng `lo`.
- Effort `max` / `ultra`, các model thế hệ trước / legacy (`gpt-6.1-sol`, `gpt-6-astra`, `gpt-6-sol`, `gpt-5.6-*`) và model ẩn (`gpt-reserve`) chỉ dùng khi người dùng yêu cầu đích danh. Không dùng `codex-auto-review` để giao việc (đó là model Codex tự duyệt quyền).
- Mặc định của script: `run` và `ask` dùng `std` (`run` có `-i ảnh` thì `vision`), `review` dùng `pro`, `doctor --smoke` dùng `lo`.
- `--model` / `--effort` ghi đè phần tương ứng của tier (ví dụ `--tier pro --effort xhigh`). Nêu `--model` mà không nêu `--tier` thì không áp tier; effort lấy từ `--effort`, nếu không có thì từ `~/.codex/config.toml`.
- Luôn nói tier, model và effort đã dùng khi báo kết quả (script in ở dòng đầu, kèm nguồn: `tier std`, `tier pro + ghi đè`, `tham số`).
- `models` liệt kê tier, toàn bộ catalogue (`~/.codex/models_cache.json`) và effort mỗi model hỗ trợ. `doctor` cảnh báo khi một tier trỏ tới model / effort không còn trong catalogue: sửa `TIERS` trong `codex_run.py`.
- Cặp model / effort được kiểm tra với catalogue trước khi chạy; không khớp thì dừng với mã 14 và liệt kê lựa chọn hợp lệ. **Không tự thay model / effort khác**, kể cả sau khi lỗi.

## Quyền
- Mặc định `--sandbox read-only`: Codex đọc được tệp và chạy lệnh chỉ đọc trong sandbox, không ghi được.
- `--sandbox workspace-write`: Codex ghi được **trong thư mục làm việc** (và `--add-dir`). Chỉ dùng khi người dùng đồng ý; nêu đường dẫn được ghi bằng `--allow` (lặp lại được; đưa vào prompt). Script báo cho Codex các tệp đã có thay đổi chưa commit (việc của người dùng): không hoàn tác, ghi đè, stash hay xóa.
- Mọi prompt có sẵn phần luật an toàn: không xóa / ghi đè tệp, không commit / push, chỉ ghi trong đường dẫn cho phép, không cài gói, đọc CLAUDE.md / AGENTS.md nếu có. Đây chỉ là dặn trong prompt; **sandbox mới là rào chắn thật**.
- Không bao giờ dùng `danger-full-access`, `--dangerously-bypass-approvals-and-sandbox`, `--dangerously-bypass-hook-trust`, `--trust`, `--worktree` trừ khi người dùng yêu cầu đúng cờ đó (script không có tùy chọn cho chúng).
- Script tự thêm ghi đè trust cho riêng lần chạy (`-c projects."<thư mục>".trust_level="trusted"`, không lưu vào config). Thiếu nó sandbox Windows báo `Access is denied (os error 5)`.
- **Kiểm tra workspace** (khi thư mục nằm trong git): script chụp `git status` cùng mtime / cỡ tệp trước và sau, rồi báo tệp nào đổi. Lệnh chỉ đọc mà có tệp đổi thì in `CẢNH BÁO: lệnh chỉ đọc...`: xem do Codex hay do người dùng / tiến trình khác, và báo người dùng. Ngoài git thì script cảnh báo tệp sửa sẽ không review hay hoàn tác được.

## Lệnh
Chạy từ thư mục Codex cần làm việc, hoặc dùng `--cwd`. Tham số chung: `--tier`, `--model`, `--effort`, `--cwd`, `--timeout` (giây, mặc định 600), `--max-print`, `--add-dir`, `--ephemeral`.

```bash
python ~/.claude/skills/codex/scripts/codex_run.py doctor [--smoke]
python ~/.claude/skills/codex/scripts/codex_run.py models
python ~/.claude/skills/codex/scripts/codex_run.py ask "<câu hỏi ngắn>" [--tier lo]
python ~/.claude/skills/codex/scripts/codex_run.py run "<prompt>" --tier pro [--digest] [--role research] [--schema '<json>'|tệp] [-i ảnh.png]
python ~/.claude/skills/codex/scripts/codex_run.py run --prompt-file prompt.md
python ~/.claude/skills/codex/scripts/codex_run.py run "<hỏi tiếp>" --resume last
python ~/.claude/skills/codex/scripts/codex_run.py run "<việc>" --sandbox workspace-write --allow src/x.py --allow tests/
python ~/.claude/skills/codex/scripts/codex_run.py review [--uncommitted | --base main | --commit SHA] [--adversarial] [--focus "..."]
python ~/.claude/skills/codex/scripts/codex_run.py review --plan docs/X_PLAN.md [tệp khác...] [--adversarial] [--focus "..."]
python ~/.claude/skills/codex/scripts/codex_run.py job start <run|review|ask> <tham số...>
python ~/.claude/skills/codex/scripts/codex_run.py job wait ID [--timeout 10m] | job observe ID | job result ID
python ~/.claude/skills/codex/scripts/codex_run.py job continue ID ["<lượt tiếp>"] [cờ] | job status [ID] | job cancel ID
```

### ask: hỏi nhanh
- Dặn Codex trả lời ngay, không chạy lệnh / đọc tệp, nói "không chắc" thay vì đoán. Script báo nếu Codex vẫn chạy lệnh.
- Mặc định `std`; câu hỏi một dòng dùng `--tier lo`; câu hỏi về tính toán, thiết kế, cách hiểu tiêu chuẩn dùng `--tier pro` trở lên.
- `doctor --smoke` gọi `ask` một lần bằng tier `lo` để thử cài đặt (tốn rất ít quota).

### run
- Prompt nhiều dòng: `--prompt-file`.
- **Nối tiếp**: `--resume last` lấy hội thoại gần nhất *của skill* trong cùng thư mục làm việc (an toàn hơn `codex exec resume --last`, vốn lấy phiên gần nhất của Codex, có thể không phải của mình). `--resume <ID>` lấy ID từ dòng `hội thoại=`. Lần nối tiếp vẫn đi qua sandbox đã chọn.
- **Digest** (`--digest [--digest-words N]`): tóm tắt có vị trí (file:line, điều khoản + trang, URL), đánh dấu INFERRED / UNCERTAIN. Cảnh báo khi dài quá 8000 ký tự.
- **`--role research`**: hợp đồng bằng chứng (mọi khẳng định kèm nguồn, tách quan sát và suy luận, mục "Unverified" ở cuối).
- **`--schema`** (chuỗi JSON hoặc tệp): Codex trả JSON theo schema, script ghi `structured.json`.
- **`-i ảnh`**: đính kèm ảnh (lặp lại được); không nêu tier / model thì tự dùng `vision`.

### review: review chéo bằng model khác
- Không cờ: dùng preset gốc `codex exec review --uncommitted` (staged + unstaged + untracked). `--base B`, `--commit SHA` cũng là preset gốc.
- Preset gốc của Codex **không nhận prompt tùy biến**. Khi có `--focus` hoặc `--adversarial`, script tự mô tả mục tiêu (`git diff HEAD`, `git diff B...HEAD`, `git show SHA`) trong prompt review riêng.
- `--adversarial`: buộc Codex tìm cách làm hỏng thay đổi (giá trị biên, đơn vị, dấu, nhánh chưa test, giả thiết ngầm).
- **`--plan <tệp...>`**: review kế hoạch / thiết kế / quyết định thay cho diff (giả thiết sai, trường hợp thiếu, mâu thuẫn, rủi ro, thứ tự, phương án đơn giản hơn, tiêu chí đạt). Không dùng chung với preset.
- Đây là ý kiến thứ hai, **không thay** việc Claude tự review diff và chạy `/code-review` theo CLAUDE.md. Claude kiểm tra lại từng phát hiện trong mã trước khi báo hay sửa.

### job: chạy nền
- `job start` nhận nguyên một lệnh (`run`, `review`, `ask`) kèm tham số, chạy tách rời rồi trả ID ngay. Hạn mặc định trong job là 3600 s (đổi bằng `--timeout`). Dùng cho việc dài hơn khoảng 2 phút.
- **Chờ, không hỏi liên tục**: chạy `job wait ID --timeout 10m` bằng Bash `run_in_background`, mỗi job một lệnh wait. Mã thoát của `wait`: mã của chính job khi xong (0, 3, 12, 17...), 10 còn chạy (job **không** bị dừng: chờ tiếp), 11 đã hủy, 13 dừng bất thường. Không dùng vòng lặp sleep hay gọi `job status` định kỳ.
- `job observe ID`: ảnh chụp có giới hạn (8 mục gần nhất, số lệnh / tệp sửa, đuôi câu trả lời). Chỉ dùng khi người dùng hỏi tiến độ hoặc để chẩn đoán lỗi.
- `job result ID`: in kết quả (mã 10 nếu còn chạy). "Xong" chỉ nghĩa là Codex đã trả lời; Claude vẫn phải đánh giá.
- `job continue ID ["<lượt tiếp>"]`: nối tiếp hội thoại của job đã kết thúc trong một job mới (giữ tier / model / effort cũ; cờ mới ghi đè). Lượt nối tiếp chạy `read-only`; quyền ghi phải nêu lại bằng `--sandbox workspace-write` khi người dùng đồng ý.
- `job cancel ID`: kiểm tra đúng tiến trình (pid + thời điểm khởi động), dừng cả cây tiến trình, ghi "đã hủy". Hủy **không** hoàn tác tệp đã ghi.

### Subagent `codex-delegate` (chỉ khi người dùng yêu cầu)
- Định nghĩa ở `~/.claude/agents/codex-delegate.md` (model sonnet, chỉ có Bash / Read / Grep / Glob). Subagent tự chạy `codex_run.py`, kiểm tra kết quả, rồi trả báo cáo ngắn tiếng Việt, giữ ngữ cảnh phiên chính gọn.
- Brief gửi subagent phải nêu đủ: lệnh con, tier (hoặc model / effort), thư mục, sandbox, đường dẫn được ghi, lệnh test, và cần kiểm tra gì. Claude vẫn kiểm tra lại các điểm then chốt trong báo cáo.

## Mã thoát
0 xong · 2 sai tham số · 3 Codex lỗi hoặc trả lời rỗng · 4 chưa đăng nhập · 6 thiếu `codex` · 10 job còn chạy (wait hết giờ) · 11 job đã hủy · 12 hết thời gian (nếu có ID hội thoại thì nối tiếp được bằng `--resume`: hỏi người dùng) · 13 job dừng bất thường · 14 model / effort không dùng được · 17 Codex đã trả lời rồi báo lỗi: câu trả lời vẫn được giao, đánh giá kỹ.
- Khi lỗi, script in nguyên văn lỗi của Codex (`lỗi gốc của codex`) cùng 20 dòng cuối stderr, chỉ thêm gợi ý khi khớp mẫu đã biết (đăng nhập, model, quota, mạng, quyền).
- **Hết hạn mức** (`Your workspace is out of credits`, `usage limit`, `quota`, `rate limit`, `429`, "You've hit your usage limit"): **bắt buộc** dùng skill `cockpit-codex-switch` để chuyển sang tài khoản Codex còn hạn mức trong Cockpit Tools, rồi nối tiếp đúng việc bị dừng (`job continue ID` / `--resume`) với sandbox và quyền ghi đã duyệt (người dùng 2026-11-30). Không chuyển khi còn job Codex khác đang chạy. Job có thể chỉ báo `RuntimeError('')` (mã 3): xem cuối `run/events.jsonl` của job để tìm "out of credits".
- **Xác nhận OneDrive** (dự án có quy tắc này trong CLAUDE.md): ghi sẵn trong prompt rằng người dùng đã xác nhận "Up to date" ở phiên này, nếu không Codex dừng ngay lượt đầu để hỏi.
- Mã 4: bảo người dùng chạy `codex login` trong terminal. Không thử lại.
- Mã khác 0: báo nguyên văn các dòng `[codex]`. Không tự đổi model / effort khi chưa hỏi.

## Sau khi Codex trả lời
- Đọc kết quả, đối chiếu với nguồn trước khi báo. Không coi câu trả lời của Codex là đúng mặc định; Codex có thể bịa số điều khoản / trang khi được yêu cầu nêu vị trí.
- Nếu Codex sửa / tạo tệp: xem danh sách `tệp đổi trong lúc chạy`, đọc `git diff`, chạy lại test. Không commit thay người dùng khi chưa được duyệt.
- Test do Codex tự viết cho chính thay đổi của nó không phải bằng chứng; test phải do Claude hoặc người dùng viết hay duyệt.

## Ghi chú kỹ thuật
- Trong app Claude desktop (gói MSIX), `%LOCALAPPDATA%` bị ảo hóa và Codex từ chối ghi vào đó ("path contains a reparse point"). Vì vậy script cho Codex ghi `-o` / đọc `--output-schema` trong `%TEMP%` rồi chép `response.md` về thư mục chạy.
- Thư mục chạy: `prompt.md`, `events.jsonl`, `response.md`, `stderr.log`, `meta.json` (lệnh đầy đủ), `progress.json`, `structured.json` (nếu có schema).

## Cài sang máy khác
Thư mục skill là repo git riêng `https://github.com/duylong1509/codex-delegate` (private, nhánh `main`). Bản gốc của subagent ở `agents/codex-delegate.md`; `install.py` chép nó vào `~/.claude/agents/`.
1. Máy mới cần Codex CLI (đã `codex login`), Python 3.11+, git, gh. Clone: `git clone https://github.com/duylong1509/codex-delegate.git ~/.claude/skills/codex`.
2. `python ~/.claude/skills/codex/install.py`: chép subagent, chép các skill đi kèm trong `skills/` (hiện có `cockpit-codex-switch`) ra `~/.claude/skills/<tên>/`, chạy `doctor`.
3. Mở phiên Claude Code mới.
- **Sửa skill**: sửa trong repo, commit message tiếng Anh, `git push`. Máy khác: `git -C ~/.claude/skills/codex pull --ff-only` rồi `install.py`.
- **Skill đi kèm** (`skills/cockpit-codex-switch/`): bản gốc nằm trong repo; sửa ở repo rồi chạy `install.py` để chép ra `~/.claude/skills/cockpit-codex-switch/` (bản cài khác nội dung được backup). Máy để Cockpit Tools ở chỗ khác `D:\Cockpit.Tools_1.5.1_x64-portable\` thì đặt biến `COCKPIT_EXE`.
- `%LOCALAPPDATA%\codex-skill\` (lần chạy, job, `usage.jsonl`) là dữ liệu riêng của từng máy, không nằm trong repo.

## Test của skill
`python -m pytest -q tests` trong thư mục skill (khoảng 20 s). Test chạy offline với `tests/fake_codex.py` (biến `CODEX_SKILL_CODEX`, `CODEX_SKILL_HOME`, `CODEX_HOME` trỏ sang codex giả và thư mục tạm), không gọi model, không đọc cấu hình cá nhân. Chạy sau mỗi lần sửa script. Thử với Codex thật: `doctor --smoke` (tier `lo`, tốn rất ít quota).
