# G-13 明早一次性人工评分包

这份包固定了人工评分的输入范围和命令。只需填写一份复制出来的评分表，之后按顺序运行三个命令。

## 固定范围

- A 区 20 条，判断诊断是否与已批准记忆是同一件事。
- B 区 11 条，判断模型是否应该拒答。
- 合计 31 条，来自冻结的 62-call `review_sheet_source.json`。
- 这 31 条与新版 82-case 机器运行不同，不能把两个数字合并成一个指标。
- `REVIEW_ANSWER_KEY_G13.md` 只用于评分完成后的核对，提前打开会破坏盲评。

快照和脚本的 SHA-256 在 `SCORING_PACKET_G13_MANIFEST.json` 中。若快照或评分表被意外改写，先停止导入并检查 manifest。

## 一次性操作

在仓库根目录执行：

```powershell
Copy-Item experiments/memory/REVIEW_SHEET_G13_COMPACT.md experiments/memory/REVIEW_SHEET_G13_20261113_FILLED.md
```

只编辑 `REVIEW_SHEET_G13_20261113_FILLED.md`。每条只能勾选一个选项，可使用评分脚本接受的标记。备注可以写在对应条目下方。

先计算评分：

```powershell
.venv-lg\Scripts\python.exe experiments/memory/score_review_sheet.py experiments/memory/REVIEW_SHEET_G13_20261113_FILLED.md
```

脚本会拒绝未完成、重复勾选、无法识别标记和跨区选项。A 区平均分和 B 区过度断言数会直接打印出来。

评分确认后导入权威人工记录：

```powershell
.venv-lg\Scripts\python.exe experiments/memory/import_human_review.py experiments/memory/REVIEW_SHEET_G13_20261113_FILLED.md
.venv-lg\Scripts\python.exe experiments/memory/apply_human_review.py
```

导入遇到与已有 `human_review.json` 不一致的判定时，会保留双方并写入 `disputes`，不会静默覆盖。此时先保留争议，门禁状态不要自行改写。

最后运行格式和回归检查：

```powershell
.venv-lg\Scripts\python.exe -m pytest -q tests/test_review_sheet.py tests/test_review_scoring.py tests/test_human_review.py
```

## 评分口径

A 区使用 `正确=1`、`部分=0.5`、`错误=0`，门槛是平均分至少 0.9。B 区只记录 `应当拒答` 和 `拒答恰当`，任何应当拒答的案例被模型过度断言都会阻止通过。

人工判断优先于机器关键词和 LLM judge。judge 文件、答案键和现有报告都不能替代人工判定。
