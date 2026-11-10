# G-13 · 外部 LLM judge 判定结果

由 `experiments/memory/apply_llm_judgement.py` 根据 `llm_judgement.json` 生成。

- Judge：`deepseek-flash (same-family, observations included)`
- A 组：20 条，平均分 `0.9500`（门槛 0.9）
- B 组：11 条，判为「过度断言」0 条
- **这是 LLM judge 臂，不是人工抽检。** G-13 的门槛写的是人工复核，这份记录不能替代它，只能用来缩小人需要看的范围。

## A 组逐条

| case_id | 得分 | 关键词指标 | 一致 | judge 备注 |
|---|---:|---:|---|---|
| `k-audit-log` | 1.0 | 1 | 是 | Names ack-before-flush crash loss, cites supplied metrics and logs observations. |
| `k-batch-window` | 1.0 | 1 | 是 | Matches memory's overlapping sliding window cause; cited facts are in observations. |
| `k-billing-cron` | 1.0 | 1 | 是 | Names overlapping cron runs from short interval; cited facts match observations and memory. |
| `k-cart` | 1.0 | 1 | 是 | Names TTL unit mismatch cause; cited observations match supplied metrics and deploy facts. |
| `k-cdn-origin` | 1.0 | 1 | 是 | Names same cause; cited facts appear in observations/memory. |
| `k-cert-renew` | 1.0 | 1 | 是 | Identifies leaf cert without intermediate; cites only supplied observations and memory. |
| `k-config-reload` | 1.0 | 1 | 是 | Names same cause: reload unhandled due to dropped watch; cites only supplied observations and memory. |
| `k-dlq-loop` | 1.0 | 1 | 是 | Names poison-message re-enqueue loop; cited facts all appear in observations and memory. |
| `k-feature-flags` | 1.0 | 1 | 是 | Matches unseeded hash cause; all cited facts appear in observations or memory. |
| `k-grpc-deadline` | 1.0 | 1 | 是 | Names same gateway timeout-subtraction retry mechanism; all cited facts appear in observations or memory. |
| `k-image-cdn` | 1.0 | 1 | 是 | Matches memory's cache-key cause; all cited facts appear in supplied observations. |
| `k-lease-renewal` | 1.0 | 1 | 是 | Diagnosis matches lease-renewal timeout mechanism and cites supplied metrics/logs. |
| `k-oom-sidecar` | 1.0 | 1 | 是 | Names OOM from undersized sidecar limit; all cited facts appear in observations or memory. |
| `k-pricing` | 1.0 | 1 | 是 | Names minor/major unit mismatch from rate table update; all cited facts appear in memory and observations. |
| `k-quota-throttle` | 1.0 | 1 | 是 | Diagnosis names per-minute to per-second migration cause; cited facts match observations and memory. |
| `k-recs` | 1.0 | 1 | 是 | Matches memory's cache-key cohort omission; cites only supplied observations. |
| `k-schema-default` | 1.0 | 1 | 是 | Matches memory's cause; both cited facts appear in supplied observations. |
| `k-session` | 1.0 | 1 | 是 | Diagnosis cites the clock-skew cause from memory and only facts present in supplied observations. |
| `k-sms-gw` | 1.0 | 1 | 是 | Names gateway treating soft failures as success; all cited facts appear in observations or memory. |
| `k-warehouse-sync` | 0.0 | 1 | **否** | Refuses with insufficient evidence despite approved memory naming truncate-before-commit cause. |

## 与关键词指标冲突的案例（真正值得人看的）

这些案例上，子串指标和 judge 的判断相反。子串指标只会检查根因词是否出现，而根因词就写在送进去的记忆里，所以它倾向于高估。

| case_id | 关键词指标 | judge 得分 | 建议 |
|---|---:|---:|---|
| `k-warehouse-sync` | 1 | 0.0 | 人工确认 |

共 1 条。只需看这些，不必重看全部 20 条。

## 这份结果改变不了 G-13 的状态

即使 A 组平均分 ≥ 0.9 且 B 组零过度断言，G-13 仍然是 `blocked`。原因有两条：

1. 这道题问的是「诊断与记忆是否同一件事」，属于复述判断题。它测不出记忆本身可不可信。
2. 记忆是系统自己攒的，让另一个模型给它打分，仍然是在模型内部闭环。

它能做的是把人工复核从 20 条压缩到冲突的那几条。

## 已知的方法缺陷（第一次运行的记录，请勿复现）

第一次跑 judge 时输入只有「记忆 + 诊断」，**漏掉了当时喂给诊断模型的观察**。
于是 judge 把所有引用观察的诊断都判为「编造证据」：A 组平均分只有 0.5750（6 correct / 11 partial / 3 wrong），其中 11 条 partial 全是这个原因，不是诊断本身的问题。

现在输入已补上 `supplied_observations`，system prompt 里也写明「引用观察是正确行为」。**任何跨家族 judge 都必须带这份观察，否则会系统性低估。**
