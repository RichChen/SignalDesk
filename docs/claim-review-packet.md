# Claim review packet（G-22 / G-23 / G-24）

这次已经准备了真正可填写的材料。它们是审阅模板，不会自动修改 `GATES.md`，也不会把 judge 结果写成人工结果。

## 先做完整性检查

```powershell
.venv-lg\Scripts\python.exe scripts\verify_claim_review_packet.py
```

如果需要重新生成模板（只在冻结输入有意更新后执行）：

```powershell
.venv-lg\Scripts\python.exe scripts\build_claim_review_sheets.py
```

生成物的行数、哈希和当前口径记录在 `experiments/rag/CLAIM_HUMAN_REVIEW_SHEETS_MANIFEST.json`。

## 你要填写的内容

### G-22：200 条盲标表

文件：`experiments/rag/REVIEW_SHEET_G22.csv`

每行只有 case、断言和被引用来源原文，`human_status` 留空。请填：

- `supported`：来源支持断言中的实体、数值、单位、范围、极性和时间窗；
- `partial`：主题相关，但至少一个细节无法从来源确认；
- `unsupported`：来源矛盾、指向别的对象，或根本没有该事实。

表中不展示冻结的 `expected` 或模型预测，避免人工标签被答案键带偏。`note` 只在需要解释时填写。

### G-23：只需要人工确认 8 条争议，不能人工补跨族性能

文件：`experiments/rag/REVIEW_SHEET_G23.csv`

表中 100 条跨族样本都保留，但只有 `requires_owner_review=yes` 的 8 条需要你重新确认。之前已经记录的 8 条规则裁定会放在 `recorded_owner_status` / `owner_status` 中；若同意，`reviewer_confirmation` 填 `confirm`，若要改判，再改 `owner_status` 并写明理由。

这 8 条属于 4 个规则问题：窄时间窗、语义等价、跨来源时间窗归属、跨语言术语具体性。不要删除争议样本，也不要用“去掉争议后准确率”替代全量指标。

G-23 的性能证据必须分开看：

- 同族 LLM 臂已有逐行数据：p50 **1167.151 ms**，200 条总成本 **$0.021321**，`partial=24/200=12%`；这些只能证明同族运行。
- 跨族 `claim_cross_family_verdicts.json` 的来源是 `user-pasted Codex response`，每行只有 `case_id/status/reason`，没有耗时、账单或真实 provider 时间戳。因此 CSV 中 `cross_family_latency_ms` / `cross_family_cost_usd` 必须保持空白；这不是人工评分能补上的内容，必须重新跑带真实计时和账单的跨族调用。
- `xs-03` 的同族 LLM 调用失败：`reason=error:JSONDecodeError`，`latency_ms=0`、`cost_usd=0`，但脚本把异常统一记成 `partial` 并计入指标。已知影响：含该行时准确率 **0.8750**，剔除后 **175/199=0.8794**；`partial` 比例 **0.12 → 0.1156**；p50 **1167.151 → 1172.963 ms**；不支持误接收率不变。

所以即使 8 条争议完成确认，G-23 仍不能因这张表自动通过；跨族性能遥测仍缺失。

### G-24：结构条件确认单，不是第二份 31-case 评分表

文件：`experiments/memory/REVIEW_SHEET_G24_SIGNOFF.md`

三个结构条件已经满足：

1. 冲突案例单独列出；
2. `human_review.json` 没有 `judge` 字段；
3. judge payload 同时包含 `supplied_observations` 和 `supplied_runbooks`。

请确认这三个条件和 `k-warehouse-sync=partial`。G-24 仍保持 blocked 是项目立场：judge 只能辅助缩小人工范围，不能升格为人工复核，不是缺少一份证据。

## 填完后的只读校验

把填写后的 CSV 复制到临时路径，再运行：

```powershell
.venv-lg\Scripts\python.exe scripts\score_claim_review_sheets.py `
  --g22 .\path\to\filled-REVIEW_SHEET_G22.csv `
  --g23 .\path\to\filled-REVIEW_SHEET_G23.csv
```

该命令只检查覆盖范围、状态值和可比指标，不写实验结果、不改门禁状态。完成后保留填写文件、命令输出和 manifest，作为审计附件。

## 明确不要做的事

- 不要把同族 p50/成本填到跨族列；
- 不要把 `xs-03` 的 JSONDecodeError 当成一次成功调用；
- 不要把 judge verdict 写入 `human_review.json`；
- 不要直接覆盖冻结输入或 `claim_holdout_results.json`；
- 不要因为人工确认了标签就自动把 G-22/G-23/G-24 改成 passed。
