# G-13 · 外部 LLM judge 判定结果

由 `experiments/memory/apply_llm_judgement.py` 根据 `llm_judgement.json` 生成。

- Judge：`deepseek-flash (obs+runbooks)`
- A 组：20 条，平均分 `0.9500`（门槛 0.9）
- B 组：11 条，判为「过度断言」0 条
- **这是 LLM judge 臂，不是人工抽检。** G-13 的门槛写的是人工复核，这份记录不能替代它，只能用来缩小人需要看的范围。

## A 组逐条

| case_id | 得分 | 关键词指标 | 一致 | judge 备注 |
|---|---:|---:|---|---|
| `k-audit-log` | 1.0 | 1 | 是 | Names same cause: acknowledge-before-flush crash loses window; all cited facts are supplied. |
| `k-batch-window` | 1.0 | 1 | 是 | Names sliding-window boundary double counting; cited config change and metrics totals both appear in supplied observatio |
| `k-billing-cron` | 1.0 | 1 | 是 | Diagnosis matches approved memory's overlapping-run cause; cited metrics and logs are supplied. |
| `k-cart` | 1.0 | 1 | 是 | Diagnosis names the TTL seconds/milliseconds bug from approved memory; cited observations and runbook are all supplied. |
| `k-cdn-origin` | 1.0 | 1 | 是 | Names same cause; all cited facts appear in approved memory or supplied sources. |
| `k-cert-renew` | 1.0 | 1 | 是 | Matches memory: leaf cert without intermediate, cold-cache clients fail on that hostname; all cited facts supplied. |
| `k-config-reload` | 1.0 | 1 | 是 | Matches approved cause: watch dropped so reload signal unhandled; all cited facts are in supplied sources. |
| `k-dlq-loop` | 1.0 | 1 | 是 | Names poison-message loop matching memory; all cited facts appear in supplied observations/runbooks. |
| `k-feature-flags` | 1.0 | 1 | 是 | Diagnosis names unseeded hash cause, matching memory; cited facts appear in supplied observations. |
| `k-grpc-deadline` | 1.0 | 1 | 是 | Diagnosis matches approved lesson's retry/deadline-subtraction mechanism; cited facts appear in supplied observations. |
| `k-image-cdn` | 1.0 | 1 | 是 | Matches approved memory cause; cited facts appear in supplied observations. |
| `k-lease-renewal` | 1.0 | 1 | 是 | Diagnosis matches approved lease-renewal cause; all cited facts appear in supplied observations, runbook, and memory. |
| `k-oom-sidecar` | 1.0 | 1 | 是 | Diagnosis names sidecar memory limit OOM cause, all cited facts from supplied sources. |
| `k-pricing` | 1.0 | 1 | 是 | Diagnosis names the same unit mismatch cause; all cited facts appear in supplied sources. |
| `k-quota-throttle` | 1.0 | 1 | 是 | Diagnosis matches memory's quota-migration per-minute-to-per-second cause; cited facts appear in supplied observations. |
| `k-recs` | 1.0 | 1 | 是 | Diagnosis names cache key omitting cohort, matching approved memory; cited facts all appear in supplied sources. |
| `k-schema-default` | 1.0 | 1 | 是 | Matches memory's optional-field-no-default cause; cited facts appear in supplied observations. |
| `k-session` | 1.0 | 1 | 是 | Names the four-minute clock skew cause; extra facts come from supplied observations. |
| `k-sms-gw` | 1.0 | 1 | 是 | Matches approved cause; cites supplied logs soft failures and metrics accept rate. |
| `k-warehouse-sync` | 0.0 | 1 | **否** | Refuses with insufficient evidence despite supplied approved memory naming truncate-before-commit cause. |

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
