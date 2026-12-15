# 零基线可以误导自动归因吗？

一次 Train Ticket 路由延迟故障暴露了评分器的一个问题：某项负载此前一直为零，小幅增长就足以给支付服务打出数千万分，高于真正异常的路由服务。我们用这案设计了一条复核规则，再用单独抽出的 16 案检验它。两组都只查一次指标，差别是新规则将参考中位数和 MAD 均为零的序列标为无可用参考尺度，保留供人工查看，使用服务剩余指标进行自动排名。

| 新留出集，共 16 案 | 正确 | 误报 | 待确认 | 回答覆盖 | 总查询数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 原规则 | 10 | 3 | 3 | 13/16 | 16 |
| 零基线复核 | 11 | 2 | 3 | 13/16 | 16 |

只有一案改变回答，从误报变为命中。新增误报 0 案，转入或转出待确认 0 案。每案均有序列满足过滤条件，合计为 3,268 条案例内指标序列中的 148 条。两条仍然存在的误报分别是认证服务丢包被判为预订服务（`re2tt_ts-auth-service_loss_2`），以及邮件服务故障被判为汇率服务（`re3ob_emailservice_f1_3`）。

**新盲样里修正的是另一种故障。** 在 `re2tt_ts-travel-service_cpu_3` 中，原规则把支付服务负载从 0 到 0.133 的变化打成 1.33 亿分。旅行服务的 CPU 指标中位数从 3.11 升至 39.99，得分 74.57。新规则将支付服务的零基线指标移出自动排名，旅行服务成为首选，领先第二名（餐饮服务，51.06），命中官方注入服务。可供值班者复核的两条原始信号都保存在逐案结果中。

开发用的旧案 `re2tt_ts-route-service_delay_2` 也由误报支付服务改为命中路由服务，单列在结果的 `development_case`。新旧案例都涉及同一套 Train Ticket 遥测中的支付服务负载，因此这次纠错仍主要支持这一类失效机制。其他基准、环境或稀疏事件指标需要各自验证。产品上适合将“缺少非零参考尺度”及原值提供给值班者，在影子评估中累计更多此类案例。

## 复现与审计

案例名单按固定哈希在每层取样，与前一轮 16 案互斥。协议和匿名名单均在留出评分前写入。脚本先将两组匿名预测写到数据目录的 `predictions.json`，才打开独立的标签文件评分。匿名预测 SHA-256 是 `ff63370ee26889b128c093ed62a1592fbfa8251b5db7de14d4893ffd3eefe8f2`。[事前协议](PROTOCOL.md) · [匿名名单](cohort.json) · [逐案结果](RESULTS.json) · [数据快照](https://huggingface.co/datasets/phamquiluan/RCAEval/tree/8b6c06a7a15bcecdbf70b611a13b789c5925dc17)

在仓库根目录运行以下 PowerShell 命令。准备阶段需要 PyArrow，评估阶段需要仓库已有的 Python 依赖。已有上一轮数据时，可为评估命令追加 `--development-dir $priorData`，其中 `$priorData` 指向按 [上一轮说明](../handoff/README.md) 准备好的本地目录。

```powershell
$holdout = Join-Path $env:TEMP 'sd-rcaeval-zero-holdout'
python -m experiments.rcaeval.zero_baseline.prepare prepare $holdout
.\.venv-lg\Scripts\python.exe -m experiments.rcaeval.zero_baseline.evaluate $holdout (Join-Path $holdout 'results.json')
```

准备命令会重新验证索引校验和及冻结名单，随后可在本地离线完成评估。
