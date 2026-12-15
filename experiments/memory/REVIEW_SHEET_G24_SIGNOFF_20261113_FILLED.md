# G-24 · 外部 judge 辅助复核签字单（2026-11-13 核对副本）

这不是新的 31-case 评分表。G-24 的三个结构条件已经满足；它仍 blocked 是项目立场：
外部 judge 可以辅助缩小人工范围，但不得把 judge 结果升格为人工复核。

## 已核对条件

- [x] 冲突案例单独列出：`experiments/memory/REVIEW_FOCUS_G13.md` / `JUDGE_AGREEMENT_G13.md`。
- [x] `experiments/memory/human_review.json` 没有 `judge` 字段；人工记录与 judge 记录分离。
- [x] judge payload 同时包含 `supplied_observations` 与 `supplied_runbooks`；v3 结果作为辅助证据留档。

## 本副本的逐项复验（2026-11-13）

| 条件 | 复验方法 | 结果 |
|---|---|---|
| 冲突案例单独列出 | `REVIEW_FOCUS_G13.md` 是否点名 `k-warehouse-sync` | 通过 |
| 人工记录无 judge 字段 | 遍历 `human_review.json` 所有键 | 通过（顶层键只有 `_note / reviewer / recorded_at / scope / verdicts / disputes`；"judge" 仅出现在 `_note` 的禁止条款文字里，不是字段） |
| payload 双字段 | `JUDGE_PROMPT_G13.md` 内同时检索 `supplied_observations` 与 `supplied_runbooks` | 通过（各 32 处） |
| `k-warehouse-sync` 人工结论 | `human_review.json` 中该条 verdict | `partial` |

## 项目所有者确认

- judge 是否可以直接写入 `human_review.json`：**否**。
- `k-warehouse-sync` 最终人工结论：**partial**。
- G-24 处理方式：**继续保持 blocked（立场性决定，不因结构条件满足而自动放行）**。

## 留档签名

- reviewer: ____________________（待项目所有者签署）
- reviewed_at: ____________________
- note: 本副本的三个条件由 AI 助理按上表复验并填写；条件确认不等于人工签字，
  也不改变 G-24 / G-13 的门禁状态。

完成本页不改变 G-24 或 G-13 的门禁状态，也不应把 judge 字段写入人工记录。
