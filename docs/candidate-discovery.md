# 调用链候选发现

## 在值班台演示一次交接

在项目根目录用安装了 SignalDesk 的 Python 启动本地回放。演示用本地录制数据，生成候选后由值班人继续调查。

```powershell
python -m scripts.handoff_demo --discovery
```

打开终端里编号为 `507c8a23482285a8` 的调查链接。先看交接卡里的邮件和配送两个候选，再点 **Check linked services**。在告警窗的 142 条不同请求中，结账服务直接调用了邮件服务。参考窗有 163 条。页面提供的一对父子 span 可用于回查具体请求。点 **Copy handoff** 可以把这项发现交给下一位值班人。

打开另一条编号为 `19f2adaa5f6bed93` 的链接。这个告警的指标候选已经包含邮件和结账。原始记录中，告警窗内有 165 条不同请求出现结账调用邮件，参考窗有 155 条。两端服务都已在名单内，补查后接班人仍保留两个候选。同一演示进程内重新打开调查链接即可看到已经完成的补查，也能再次复制交接内容。重启会生成新的调查记录。

[打开调用链候选发现交接页](candidate-discovery.html)。页面可以离线打开，也可以从浏览器打印。证据 ID 可用于定位每条记录。

从指标告警服务开始，查看它在观测窗内实际配对到的跨服务父子 span。指标前两名保留原有顺序，符合条件时追加一项调查候选。箭头从父服务指向子服务，方向列说明该服务相对告警服务是上游还是下游。按同一 trace 的状态、耗时和两端日志继续核查，归因仍待确认。

调用边按父 span 的开始时间归入窗口。表中分别列出参考窗和观测窗的去重 trace 数及父子 span 配对数。一条 trace 可能包含多个配对。参考窗计数用于核对采集覆盖。若页面显示“未新增调查候选”，按页面提示核对告警到服务的映射，或补查同一批请求的调用关系、采样覆盖和日志。

交接页用两条回放记录演示操作。新增候选示例来自开发集，缺少调用边的示例来自此前的 OB 调用链核查。两条示例供值班人员查看操作效果，留出集的评分另行报告。

在项目根目录执行以下命令，从两份操作员证据导出重新生成交接页。

```powershell
python -m experiments.rcaeval.candidate_discovery.handoff --output docs/candidate-discovery.html
```

使用 `--evidence` 读取操作员证据 JSON，可重复传入以合并多份导出。使用 `--case` 按证据 ID 仅输出该记录。

也可以用同一事件的本地 RCAEval 格式指标和 span Parquet 文件生成一份新交接页。

```powershell
python -m scripts.discover_candidates --metrics metrics.parquet --traces traces.parquet --output incident-candidates.html
```
## 用自己的记录生成交接页

在安装了 PyArrow 和项目依赖的 Python 环境中，将同一起事故的 RCAEval 格式指标与调用记录交给本地命令。程序从两份原始文件计算指标名次、直接调用关系和证据编号，输出可离线打开的 HTML。

```powershell
python -m scripts.discover_candidates --metrics metrics.parquet --traces traces.parquet --output handoff.html
```

## 验证边界

在事先固定的 16 起新事故中，指标前两名已覆盖 15 起。调用链规则在 12 起里追加了服务，4 起保留原名单，最终也覆盖 15 起。两种方法比较的是排查名单有没有包含故障注入服务。值班人仍需核对具体请求，才能决定归因或处置。[逐例评测](../experiments/rcaeval/candidate_discovery/RESULTS.md)

对唯一漏掉的事故 `48307d9f3bda7d07`，揭晓答案后按与评测相同的 span 有效性条件重新统计。按服务和窗口对 trace ID 去重，告警窗中预订服务 `ts-preserve-other-service` 有 16 个，认证服务 `ts-auth-service` 有 505 个，两者交集为 0。参考窗分别为 8 个和 502 个，交集也为 0。若要把这两者联系起来，接班人需要不同的证据，例如同一时段网关记录中的请求标识。当前记录只支持说明采集范围。
