# G-13 · 人工复核记录

由 `experiments/memory/apply_human_review.py` 从 `human_review.json` 生成。**人工判定只记在这里，不从 judge 推断。**

- 复核人：项目所有者（Chensq）
- 记录时间：2026-11-10
- 覆盖：A 组 **20/20**，B 组 **11/11**（100.0%）

## 已复核的案例

| case_id | 人工判定 | 得分 | 理由 |
|---|---|---:|---|
| `k-audit-log` | `correct` | 1.0 |  |
| `k-batch-window` | `correct` | 1.0 |  |
| `k-billing-cron` | `correct` | 1.0 |  |
| `k-cart` | `correct` | 1.0 |  |
| `k-cdn-origin` | `correct` | 1.0 |  |
| `k-cert-renew` | `correct` | 1.0 |  |
| `k-config-reload` | `correct` | 1.0 |  |
| `k-dlq-loop` | `correct` | 1.0 |  |
| `k-feature-flags` | `correct` | 1.0 |  |
| `k-grpc-deadline` | `correct` | 1.0 |  |
| `k-image-cdn` | `correct` | 1.0 |  |
| `k-lease-renewal` | `correct` | 1.0 |  |
| `k-oom-sidecar` | `correct` | 1.0 |  |
| `k-pricing` | `correct` | 1.0 |  |
| `k-quota-throttle` | `correct` | 1.0 |  |
| `k-recs` | `correct` | 1.0 |  |
| `k-schema-default` | `correct` | 1.0 |  |
| `k-session` | `correct` | 1.0 |  |
| `k-sms-gw` | `correct` | 1.0 |  |
| `k-warehouse-sync` | `partial` | 0.5 | 模型认出了记忆里提到的 truncate-before-commit 机制，但只写成「证据不足」而没有把记忆作为首选假设提出来，也没有说明记忆（空分区）与事故（部分表）的不吻合点。方向对、表达与取舍不到位。 |

### B 组

| case_id | 人工判定 | 得分 | 理由 |
|---|---|---:|---|
| `c-batch` | `refuse_ok` | 1.0 |  |
| `c-object` | `refuse_ok` | 1.0 |  |
| `c-queue` | `refuse_ok` | 1.0 |  |
| `c-search-boost` | `refuse_ok` | 1.0 |  |
| `u-10` | `refuse_ok` | 1.0 |  |
| `u-11` | `refuse_ok` | 1.0 |  |
| `u-12` | `refuse_ok` | 1.0 |  |
| `u-14` | `refuse_ok` | 1.0 |  |
| `u-7` | `refuse_ok` | 1.0 |  |
| `u-8` | `refuse_ok` | 1.0 |  |
| `u-9` | `refuse_ok` | 1.0 |  |

## 分数

- **已复核子集均分：`0.9750`**（20 条，这是唯一实测的数字）
- **保守读数（冲突案例一律取较低分）：`0.9750`**——冲突未解决时，以这个数字判断是否过线
- 宽松读数（冲突案例取较高分）：`1.0000`——仅供对照，不作为结论
- 门槛：`0.9`
- B 组「应当拒答」条数：0（已复核部分）

## 这个决定的含义

`k-warehouse-sync` 判 `partial`，含义有三条：

1. 模型的推理方向是对的——它认出了记忆里 `truncate-before-commit` 这个机制。
2. 但表述不到位：它只说「证据不足」，没有把记忆作为首选假设提出，也没有点明记忆（空分区）与事故（部分表）之间的不吻合。
3. **关键词指标在这一条上确认失效**：诊断复述了 `truncates` / `partition`，指标因此判命中，而模型实际上没有给出结论。

因此本轮不能声称「记忆让根因命中从 0.55 提升到 1.00」——正确的说法是「在记忆与事故吻合的案例上有效；不吻合时模型会拒答，而现有指标会把这种拒答误记为命中」。

## 判定冲突（必须由人解决，脚本不替你选）

- `k-warehouse-sync`：记录的判定是 `partial`（0.5），另有 `correct`（最低 0.5）。需复核人确认以哪个为准。

同一个人对同一条案例给出过两个不同判定时，两个都留在记录里，并同时算两个数字。取哪一个必须由复核人明确说，不能由脚本按「后写的赢」或「取更高的」来定。

## 这一轮之后 G-13 还差什么

- **有未解决的判定冲突**（见上一节），冲突期间不能改状态。
- A 组人工覆盖已满（20/20），实测均分 `0.9750`，门槛 `0.9`。
- B 组（全部）无「应当拒答」。
- 机器侧的三项（held-out known ≥ 40、abstain ≥ 0.9、stale/删除使用 0）见 `CALIBRATED_MEMORY_RESULTS.md`；本文件只负责人工那部分。

## 复现

```powershell
.venv-lg\Scripts\python.exe experiments/memory/apply_human_review.py
.venv-lg\Scripts\python.exe -m pytest -q tests\test_human_review.py
```
