# Train Ticket 方向规则压力验证

24 个新 RE2-TT 案例中有 **0 案触发补查**。21 个原规则可答案例中，10 案以延迟百分位为首要指标，延迟全部上行。其余 11 案以其他指标领先。另有 3 案原规则已拒答。

| 方法 | 正确 | 误报 | 拒答 | 回答覆盖 | 逻辑查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 当前规则 | 20 | 1 | 3 | 21/24 | 24 |
| 等预算控制 | 20 | 1 | 3 | 21/24 | 24 |
| 方向规则 V2 | 20 | 1 | 3 | 21/24 | 24 |

等预算控制与 V2 的 20 个正确、1 个误报和 3 个拒答逐案一致。误报转拒和正确转拒均为 0。触发样本为 0，因此无法估计补查后能保留多少正确答案，或有多少误报会改为拒答。

24 案都含 P50、P90，每案至少有一个延迟服务同时提供 `_error` 与 `_workload` 列。这是文件列覆盖。触发窗口内两个候选服务的有效值覆盖、信号上行和保留条件，本批均未观测到。逐案评分和各候选位置的补查计数见 [RESULTS.json](RESULTS.json)。

这批是系统定向样本，与主实验分开报告。按 [预注册协议](PROTOCOL.md) 从固定 RCAEval 公共索引排除旧评测、开发案例和方向主实验的物理案例后，按新盐的哈希顺序固定首 24 案。样本含 CPU 1 案、内存 5 案、网络延迟 3 案、网络丢包 6 案、磁盘 5 案、套接字 4 案。预测封存后才读取标签，复评分得到相同结果。达到预定的 24 案上限后结束。

## 复跑

在仓库根目录使用装有 PyArrow 的 Python。新目录用于保留盲态预测和标签读取的先后顺序。

```powershell
$data = Join-Path $env:TEMP ('sd-rcaeval-tt-stress-' + [guid]::NewGuid().ToString('N'))
python -m experiments.rcaeval.direction.stress.prepare prepare $data
python -m experiments.rcaeval.direction.stress.evaluate predict $data
$seal = (Get-Content (Join-Path $data 'predictions.sha256') -Raw).Trim()
python -m experiments.rcaeval.direction.stress.prepare gold $data --predictions-sha256 $seal
python -m experiments.rcaeval.direction.stress.evaluate score $data --output (Join-Path $data 'results.json')
```

预测 SHA-256 为 `c23069205d1eddc713d2b53385c02f74d281e2b6bd6cba52fbfd13d1df1c52c3`，结果 SHA-256 为 `aa18d20e0966d975856200aad1aec52056e431ed59fd775a5c6721f438778f95`。源 Parquet 和匿名指标 CSV 的校验值随逐案结果保存。
