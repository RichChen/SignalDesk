# G-24 · 外部 judge 辅助复核签字单

这不是新的 31-case 评分表。G-24 的三个结构条件已经满足；它仍 blocked 是项目立场：
外部 judge 可以辅助缩小人工范围，但不得把 judge 结果升格为人工复核。

## 已核对条件

- [x] 冲突案例单独列出：`experiments/memory/REVIEW_FOCUS_G13.md` / `JUDGE_AGREEMENT_G13.md`。
- [x] `experiments/memory/human_review.json` 没有 `judge` 字段；人工记录与 judge 记录分离。
- [x] judge payload 同时包含 `supplied_observations` 与 `supplied_runbooks`；v3 结果作为辅助证据留档。

## 项目所有者确认

- judge 是否可以直接写入 `human_review.json`：**否**。
- `k-warehouse-sync` 最终人工结论：**partial**。
- G-24 处理方式：**继续保持 blocked（立场性决定，不因结构条件满足而自动放行）**。

## 留档签名

- reviewer: ____________________
- reviewed_at: ____________________
- note: ________________________________________________________________

完成本页不改变 G-24 或 G-13 的门禁状态，也不应把 judge 字段写入人工记录。
