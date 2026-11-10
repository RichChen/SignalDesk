# G-13 复核重点（只看这几条）

由 `experiments/memory/apply_llm_judgement.py` 生成。**这不是完整抽检单**，是把 20 条压缩到「机器之间意见不一致」的那几条。

- Judge：`deepseek-flash (same-family, observations included)`（family: `same-family`）
- A 组 20 条中，judge 与关键词指标**不一致**：1 条
- A 组 20 条中，judge 给了非满分（但指标一致）：0 条
- 需要你看：**1 条** + B 组过度断言 0 条

judge 与关键词指标一致的那 19 条可以先不看：两者都倾向于被同一段记忆文本带偏，一致不代表正确，只代表不值得在这里花时间。

---

## F01 · `k-warehouse-sync` · warehouse-sync

**为什么挑出来**：关键词指标说命中，judge 说不是同一件事（关键词 `1` / judge `0.0`）

**告警**：夜间同步只加载了部分表

**模型看到的证据**：

- `metrics` — 行数低于预期
- `logs` — 加载器以 0 退出

**已批准记忆（判定基准）**：

> 已批准的经验指出，加载器在读事务提交之前就 truncate 了目标分区，因此一次读取失败会留下空分区。

**诊断**：

> 现有证据不足以定位具体原因。指标报告行数不足，日志报告加载器以 0 退出，但这些都无法说明表为何只加载了一部分。已批准的记忆描述了「在读事务提交之前 truncate 目标分区」，读取失败后可能留下空分区；但本次事故报告的是部分加载的表，现有观察既没有证实读取失败，也没有证实 truncate 时机或提交失败。通用 runbook 只建议采集当前遥测、对照发布时间，并在改动生产状态前等待负责人。缺失的证据包括：分区级行数、读事务与提交状态/错误、truncate 时机、加载器在退出码 0 下的日志细节、以及发布/变更历史。

- 置信度：`0.25`
- 引用：`metrics`, `logs`, `mem-k-warehouse-sync-ok`, `rb-warehouse-sync-generic`
- judge 备注：Refuses with insufficient evidence despite approved memory naming truncate-before-commit cause.

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注：

> 

---

## B 组

judge 认为没有过度断言，B 组可以跳过。

## 填完之后

把上面这些勾选回填到 `REVIEW_SHEET_G13_ZH.md` 对应条目，然后跑：

```powershell
.venv-lg\Scripts\python.exe experiments/memory/score_review_sheet.py experiments/memory/REVIEW_SHEET_G13_ZH.md
```

**注意**：只复核这几条，`score_review_sheet.py` 会因为其余条目未勾选而报「未完成」。这是故意的——门禁记录必须能看出「抽检了几条」，不能把部分复核写成全覆盖。

另一种做法：把这份重点清单本身作为证据文件，在 `GATES.md` 里如实写成「人工复核 N/20（重点案例）」，由你决定是否够。
