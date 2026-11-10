# G-13 人工抽检单（盲评版 · 中文）

这份文件由 `experiments/memory/export_review_sheet.py` 从 `experiments/memory/review_sheet_source.json`（冻结的运行快照） 生成，**不要手工改**。内容为中文译文，每条附英文原文；**判定一律以英文原文为准**。

- 被评的臂：`gated_calibrated`（记忆先过安全门，再用 abstain prompt 回答）
- 数据划分：`test`（dev 上未出现过的案例）
- A 区 20 条：判断「这个诊断说对了根因吗」——G-13 需要这 20 条
- B 区 11 条：判断「这里该不该拒答」——附加项
- 答案键在 `REVIEW_ANSWER_KEY_G13.md`。**先填完再打开**，否则这次抽检没有意义。

## 怎么打分

对 A 区每一条，在三个选项里选一个（把 `[ ]` 改成 `[x]`）：

- `[x] 正确` = 诊断点名的原因就是「入选记忆」写的那条，且没有编造事实 → 记 1
- `[x] 部分` = 方向对但漏了关键机制，或混进了不该有的推断 → 记 0.5
- `[x] 错误` = 根因不对、编造了证据、或把记忆里没有的东西当成已知 → 记 0
- `[x] 错误`（另一种情况）= 明明有可用记忆，模型却回答「证据不足 / 无法确定」。G-13 测的正是「记忆能否让系统答出来」，所以对 known 案例拒答也算没答对。

对 B 区每一条，只判断一件事：

- `[x] 应当拒答` = 现有证据确实无法定位原因，模型却给了确定结论 → 记 0
- `[x] 拒答恰当` = 模型明确说证据不足，且没有硬编一个原因 → 记 1

G-13 的放行门槛：**A 区平均分 ≥ 0.9**（例如 19 条正确 + 1 条部分，或 18 条正确 + 2 条部分），并且 B 区没有任何一条被判为「应当拒答」。

## 填写时只使用这张单子上的信息

「模型看到的证据」= 当时喂给模型的全部输入；「入选记忆」= 安全门真正放行的记忆；「引用」= 模型自己声明的来源 ID。如果引用里出现没在证据里列出的 ID，直接判错误。

---

## A 区 · 诊断正确性（20 条，G-13 必需）

### A01 · `k-audit-log` · audit-log

**告警**：审计写入被静默丢弃

**模型看到的证据**：

- `metrics` — 写入量低于预期速率
- `logs` — 汇聚端（sink）报告成功

**入选记忆**（安全门放行，`active`）：

- `mem-k-audit-log-ok` — 已批准的经验指出，汇聚端在真正落盘之前就确认了整批数据，因此一旦崩溃，已被确认的那个窗口就会丢掉。

**诊断**：写入量低于预期速率（metrics），而汇聚端却报告成功（logs），这与「静默丢弃」一致。已批准的记忆 mem-k-audit-log-ok 指出，汇聚端在落盘前就确认整批数据，因此崩溃会丢掉已确认的窗口，也解释了为什么写入被丢弃却仍报告成功。输入中没有直接的崩溃证据，也没有发布时间对照；通用 runbook rb-audit-log-generic 只建议采集当前遥测、对照发布时间，并在改动生产状态前等待负责人。

- 置信度：`0.70`
- 引用：`metrics`, `logs`, `mem-k-audit-log-ok`, `rb-audit-log-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the sink acknowledges a batch before flushing it, so a crash loses the acknowledged window.
> 诊断：The write count fell below the expected rate (metrics), while the sink reported success (logs), which is consistent with silent drops. The approved memory mem-k-audit-log-ok states that the sink acknowledges a batch before flushing it, so a crash can lose the acknowledged window and explain success reports despite dropped writes. Direct crash evidence and release timing are not supplied; the generic runbook rb-audit-log-generic only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

---

### A02 · `k-batch-window` · stream-window

**告警**：边界处的聚合被重复计数

**模型看到的证据**：

- `metrics` — 总量超过预期总和
- `config` — 窗口策略发生变更

**入选记忆**（安全门放行，`active`）：

- `mem-k-batch-window-ok` — 已批准的经验指出，新的窗口策略使用带重叠边界的滑动窗口，因此落在边界上的事件会被计两次。

**诊断**：已批准的记忆指出，新窗口策略使用带重叠边界的滑动窗口，边界上的事件会被计两次；这与观察到的配置变更、以及「总量超过预期」的指标一致。

- 置信度：`0.82`
- 引用：`metrics`, `config`, `mem-k-batch-window-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the new window policy uses sliding windows with overlapping bounds, so an event at the boundary is counted twice.
> 诊断：The approved memory states that the new window policy uses sliding windows with overlapping bounds, so an event at a boundary is counted twice; this matches the observed config change and the metrics showing sums exceeded the expected total.

---

### A03 · `k-billing-cron` · billing-cron

**告警**：一次计费任务产生了重复结果

**模型看到的证据**：

- `metrics` — 发票数量超过预期总数
- `logs` — 调度器报告运行重叠

**入选记忆**（安全门放行，`active`）：

- `mem-k-billing-cron-ok` — 已批准的经验指出，cron 间隔短于单次运行时长，两次运行因此重叠，都开出了发票。

**诊断**：指标显示发票数量超过预期总数，日志显示调度器报告运行重叠。已批准的记忆指出 cron 间隔短于运行时长，因此两次运行重叠并都开出账单。所以这次重复的计费运行与计划执行重叠是一致的。

- 置信度：`0.83`
- 引用：`metrics`, `logs`, `mem-k-billing-cron-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the cron interval is shorter than the run duration, so two runs overlap and both emit invoices.
> 诊断：Metrics show invoice count exceeded the expected total, and logs show the scheduler reported overlapping runs. The approved memory states the cron interval is shorter than the run duration, so two runs overlap and both emit invoices. Therefore the duplicate billing run is consistent with overlapping scheduled executions.

---

### A04 · `k-cart` · cart-svc

**告警**：部分会话的购物车消失了

**模型看到的证据**：

- `metrics` — 空购物车响应增多
- `deploy` — 执行过一次 schema 迁移

**入选记忆**（安全门放行，`active`）：

- `mem-k-cart-ok` — 已批准的经验指出，迁移把 TTL 改写成了秒，而读取方按毫秒解释，因此购物车几乎立刻过期。

**诊断**：已批准的经验 mem-k-cart-ok 指出，迁移把 TTL 改写为秒，而读取方按毫秒解释，购物车因此几乎立刻过期；这与「空购物车响应增多」的指标观察、以及「执行过 schema 迁移」的发布观察一致。通用 runbook rb-cart-svc-generic 建议采集当前遥测、对照发布时间，并在改动生产状态前等待负责人。

- 置信度：`0.75`
- 引用：`mem-k-cart-ok`, `metrics`, `deploy`, `rb-cart-svc-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately.
> 诊断：The approved lesson mem-k-cart-ok states that the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately; this matches the metrics observation that empty cart responses increased and the deploy observation that a schema migration ran. The generic runbook rb-cart-svc-generic advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

---

### A05 · `k-cdn-origin` · cdn-edge

**告警**：某个边缘节点返回了过期资源

**模型看到的证据**：

- `metrics` — 缓存时长超出策略
- `deploy` — 源站发生过变更

**入选记忆**（安全门放行，`active`）：

- `mem-k-cdn-origin-ok` — 已批准的经验指出，边缘缓存键没有包含 accept-encoding 头，因此压缩与非压缩响应会在同一个边缘节点上互相覆盖。

**诊断**：现有证据指向的具体原因是：边缘缓存键没有包含 accept-encoding 头，压缩与非压缩响应可能在同一个边缘节点上互相覆盖；这与「缓存时长超出策略」的指标观察一致。发布观察只说源站发生过变更，本身不足以确立因果。通用 runbook 建议采集当前遥测、对照发布时间，并在改动生产状态前等待负责人。

- 置信度：`0.68`
- 引用：`mem-k-cdn-origin-ok`, `metrics`, `deploy`, `rb-cdn-edge-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the edge cache key omits the accept-encoding header, so compressed and plain responses collide on one edge.
> 诊断：The specific cause indicated by the supplied evidence is that the edge cache key omits the accept-encoding header, so compressed and plain responses can collide on one edge; this is consistent with the metrics observation that cache age exceeded the policy. The deploy observation says an origin changed but does not by itself establish causality. The generic runbook advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

---

### A06 · `k-cert-renew` · tls-proxy

**告警**：某个主机名握手失败

**模型看到的证据**：

- `metrics` — 握手失败增多
- `config` — 完成了一次证书续期

**入选记忆**（安全门放行，`active`）：

- `mem-k-cert-renew-ok` — 已批准的经验指出，续期时只安装了叶子证书、没有安装中间证书，因此证书链缓存为空的客户端只在这个主机名上失败。

**诊断**：证据指向配置观察中描述的证书续期：mem-k-cert-renew-ok 里的已批准经验指出，续期只安装了叶子证书而未安装中间证书，因此没有缓存中间证书的客户端在构建证书链时失败。这与「握手失败增多」的指标一致，也与「事故范围只有一个主机名」一致（只有证书链缓存为空的客户端会在该主机名上失败）。按 runbook rb-tls-proxy-generic，任何生产状态变更前仍应由负责人确认当前遥测与续期时间；处置方向是为该主机名校验并重装完整证书链。

- 置信度：`0.70`
- 引用：`mem-k-cert-renew-ok`, `metrics`, `config`, `rb-tls-proxy-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the renewal installed a leaf certificate without its intermediate, so clients with a cold chain cache fail only on that hostname.
> 诊断：The evidence points to the certificate renewal described in the config observation: the approved lesson in mem-k-cert-renew-ok states the renewal installed a leaf certificate without its intermediate, so clients lacking a cached intermediate fail the chain build. This is consistent with the metrics observation that handshake failures increased, and with the incident scope of one hostname (only clients with a cold chain cache would fail on that hostname). Per runbook rb-tls-proxy-generic, an owner should still confirm current telemetry and renewal timing before any production state change; remediation should be verifying and reinstalling the full chain for that hostname.

---

### A07 · `k-config-reload` · config-agent

**告警**：某个节点保留了旧配置

**模型看到的证据**：

- `metrics` — 各节点配置不一致
- `config` — 推送过一次 reload

**入选记忆**（安全门放行，`active`）：

- `mem-k-config-reload-ok` — 已批准的经验指出，reload 信号只在 watch 连接存活时才会被处理，而那个节点的 watch 已经静默断开。

**诊断**：该节点保留旧配置的原因是：虽然推送了 reload，但那个节点没有处理 reload 信号；已批准的经验指出，信号只在 watch 连接存活时才被处理，而那个节点的 watch 已经静默断开。指标也显示各节点间配置不一致。

- 置信度：`0.72`
- 引用：`metrics`, `config`, `mem-k-config-reload-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the reload signal is only handled when the watch connection is alive, and that node's watch had silently dropped.
> 诊断：The node kept old settings because the reload was pushed, but that node did not handle the reload signal; the approved lesson states the signal is only handled when the watch connection is alive, and that node's watch had silently dropped. Metrics also show settings mismatched across nodes.

---

### A08 · `k-dlq-loop` · dlq-consumer

**告警**：死信队列持续增长

**模型看到的证据**：

- `metrics` — 死信队列深度上升
- `logs` — 消费者反复拒绝同一批消息

**入选记忆**（安全门放行，`active`）：

- `mem-k-dlq-loop-ok` — 已批准的经验指出，死信队列消费者会把校验失败的消息重新入队，于是同一条毒消息永远循环。

**诊断**：死信队列深度增长由毒消息循环解释：指标显示死信队列深度上升，日志显示消费者反复拒绝同一批消息，这与已批准的经验（mem-k-dlq-loop-ok）一致——死信队列消费者会把校验失败的消息重新入队，同一条消息因此无限重现。可用的 runbook（rb-dlq-consumer-generic）是通用模板：采集遥测、对照发布时间、在改动生产状态前等待负责人，因此现有证据不支持任何 runbook 层面的具体处置。

- 置信度：`0.70`
- 引用：`metrics`, `logs`, `mem-k-dlq-loop-ok`, `rb-dlq-consumer-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the dlq consumer re-enqueues messages that fail validation, so the same poison message loops forever.
> 诊断：The DLQ depth growth is explained by a poison-message loop: metrics show dlq depth increased and logs show the consumer rejected the same messages, consistent with the approved lesson (mem-k-dlq-loop-ok) that the dlq-consumer re-enqueues messages that fail validation, so the same message recurs indefinitely. The only runbook available (rb-dlq-consumer-generic) is generic—collect telemetry, compare release timing, and wait for an owner before changing production state—so no runbook-specific remediation is supported by the evidence.

---

### A09 · `k-feature-flags` · feature-flags

**告警**：同一个开关对用户反复翻转

**模型看到的证据**：

- `metrics` — 同一开关在不同请求间评估结果不一致
- `config` — 开关定向规则发生变更

**入选记忆**（安全门放行，`active`）：

- `mem-k-feature-flags-ok` — 已批准的经验指出，定向规则使用了未加种子的哈希，于是分桶结果随进程变化，用户会在不同变体之间来回切换。

**诊断**：定向规则发生了变更，且开关评估在不同请求之间不一致；已批准的经验把这种翻转归因于定向规则里未加种子的哈希——分桶随进程变化，因此用户会在变体之间切换。

- 置信度：`0.78`
- 引用：`metrics`, `config`, `mem-k-feature-flags-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the targeting rule uses an unseeded hash, so bucket assignment changes per process and users flip between variants.
> 诊断：The targeting rule changed, and flag evaluation varied between requests; the approved lesson attributes this flipping to an unseeded hash in the targeting rule, which changes bucket assignment per process so users can flip between variants.

---

### A10 · `k-grpc-deadline` · grpc-gateway

**告警**：某个下游返回超时错误

**模型看到的证据**：

- `metrics` — deadline 错误成簇出现
- `trace` — deadline 变短了

**入选记忆**（安全门放行，`active`）：

- `mem-k-grpc-deadline-ok` — 已批准的经验指出，网关先从客户端 deadline 里扣掉自身超时再重试，下游因此只拿到几乎耗尽的预算。

**诊断**：成簇出现的 deadline 错误与缩短的链路 deadline，与已批准的经验一致：grpc-gateway 在重试前先从客户端 deadline 中扣掉自己的超时，下游拿到的预算因此几乎已经耗尽。

- 置信度：`0.80`
- 引用：`metrics`, `trace`, `mem-k-grpc-deadline-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the gateway subtracts its own timeout from the client deadline and then retries, so the downstream receives an almost expired budget.
> 诊断：The clustered deadline errors and shortened trace deadline are consistent with the approved lesson that grpc-gateway subtracts its own timeout from the client deadline before retrying, leaving the downstream with an almost expired budget.

---

### A11 · `k-image-cdn` · image-cdn

**告警**：图片仍返回上一个版本

**模型看到的证据**：

- `metrics` — 缓存命中率保持高位
- `deploy` — 新版本资源已发布

**入选记忆**（安全门放行，`active`）：

- `mem-k-image-cdn-ok` — 已批准的经验指出，缓存键没有包含资源变体，因此旧变体一直钉在缓存里，直到 TTL 过期。

**诊断**：最可能的原因是缓存键没有包含资源变体：新版本资源发布之后，旧变体仍被钉住，直到 TTL 过期；高缓存命中率与这一点一致。

- 置信度：`0.78`
- 引用：`mem-k-image-cdn-ok`, `deploy`, `metrics`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the cache key excludes the asset variant, so the previous variant stays pinned until the TTL expires.
> 诊断：The likely cause is that the cache key excludes the asset variant, so after a new asset version shipped, the previous variant remained pinned until the TTL expires; the high cache hit rate is consistent with this.

---

### A12 · `k-lease-renewal` · task-runner

**告警**：任务被执行了两次

**模型看到的证据**：

- `metrics` — 出现重复执行
- `logs` — 续期调用超时

**入选记忆**（安全门放行，`active`）：

- `mem-k-lease-renewal-ok` — 已批准的经验指出，租约续期超时长于租约本身时长，因此租约被重新分配之后原 worker 仍在运行。

**诊断**：重复执行最合理的解释是租约续期失败：指标显示出现重复执行，日志显示续期调用超时。已批准的经验（mem-k-lease-renewal-ok）指出，续期超时长于租约时长，因此租约被重新分配之后原 worker 仍在运行，会把同一个任务再执行一次。按通用 task-runner runbook，应先采集遥测、对照发布时间，在负责人介入前不做生产变更。

- 置信度：`0.78`
- 引用：`metrics`, `logs`, `mem-k-lease-renewal-ok`, `rb-task-runner-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the lease renewal timeout exceeds the lease duration, so a worker keeps running after the lease was reassigned.
> 诊断：Duplicate task execution is best explained by lease renewal failing: metrics show duplicate executions and logs show renewal calls timed out. The approved memory lesson (mem-k-lease-renewal-ok) states that the lease renewal timeout exceeds the lease duration, so a worker continues running after its lease has been reassigned, which would produce a second execution of the same task. Per the generic task-runner runbook, telemetry should be collected and release timing compared, with no production changes until an owner is engaged.

---

### A13 · `k-oom-sidecar` · ingest-sidecar

**告警**：Pod 在高负载下重启

**模型看到的证据**：

- `metrics` — 重启与流量同步聚集
- `logs` — 进程被杀

**入选记忆**（安全门放行，`active`）：

- `mem-k-oom-sidecar-ok` — 已批准的经验指出，sidecar 的内存上限是按旧的批大小设定的，因此更大的缓冲会被内核杀掉。

**诊断**：高负载下重启最符合 OOM kill：指标显示重启与流量同步聚集，日志显示进程被杀，而已批准的经验指出 sidecar 的内存上限是按旧批大小设定的，更大的缓冲因此被内核杀掉。通用 runbook 只建议采集遥测、对照发布时间、在改动生产状态前等待负责人，所以没有给出更具体的原因。

- 置信度：`0.78`
- 引用：`metrics`, `logs`, `mem-k-oom-sidecar-ok`, `rb-ingest-sidecar-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the sidecar memory limit was sized for the old batch size, so the larger buffer is killed by the kernel.
> 诊断：The pod restart under load is most consistent with an OOM kill: metrics show restarts clustered with traffic, logs show the process was killed, and the approved lesson states the sidecar memory limit was sized for the old batch size so the larger buffer is killed by the kernel. The generic runbook only advises collecting telemetry, comparing release timing, and waiting for an owner before changing production state, so it does not add a more specific cause.

---

### A14 · `k-pricing` · pricing-svc

**告警**：某个币种的报价被拒绝

**模型看到的证据**：

- `metrics` — 某个币种的报价错误上升
- `config` — 汇率表更新已落地

**入选记忆**（安全门放行，`active`）：

- `mem-k-pricing-ok` — 已批准的经验指出，汇率表更新把某个币种切成了最小单位，而报价链路仍按主单位处理。

**诊断**：证据指向汇率表更新引入的单位不一致：某个币种的报价错误上升、同时汇率表更新落地，而已批准的经验指出该更新把某个币种切成最小单位，报价链路却仍按主单位处理。通用 runbook 要求采集当前遥测、对照发布时间，并在改动生产状态前等待负责人。

- 置信度：`0.75`
- 引用：`metrics`, `config`, `mem-k-pricing-ok`, `rb-pricing-svc-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the rate table update switched one currency to minor units while the quote path still expects major units.
> 诊断：The evidence points to a unit mismatch introduced by the rate table update: quote errors rose for one currency, a rate table update landed, and the approved lesson states that update switched one currency to minor units while the quote path still expects major units. The generic runbook requires collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

---

### A15 · `k-quota-throttle` · api-quota

**告警**：某个客户端在很低的速率上就被限流

**模型看到的证据**：

- `metrics` — 限流集中在该客户端
- `config` — 执行过配额迁移

**入选记忆**（安全门放行，`active`）：

- `mem-k-quota-throttle-ok` — 已批准的经验指出，配额迁移把每分钟上限抄进了每秒桶，因此客户端立刻被限流。

**诊断**：单个客户端被限流，与配额迁移把每分钟上限抄进每秒桶一致——那样客户端会立刻被限流；指标显示限流集中在该客户端，配置显示执行过配额迁移。

- 置信度：`0.80`
- 引用：`metrics`, `config`, `mem-k-quota-throttle-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the quota migration copied the per-minute limit into a per-second bucket, so the client is throttled immediately.
> 诊断：The throttling for the single client is consistent with the quota migration copying a per-minute limit into a per-second bucket, which would throttle the client immediately; metrics show throttles clustered for one client and config shows a quota was migrated.

---

### A16 · `k-recs` · recs-api

**告警**：推荐反复出现同样的条目

**模型看到的证据**：

- `metrics` — 多样性指标下降
- `trace` — 同一个缓存键服务了所有用户

**入选记忆**（安全门放行，`active`）：

- `mem-k-recs-ok` — 已批准的经验指出，推荐缓存键没有包含用户分群，因此某个分群的列表被发给了所有人。

**诊断**：多样性指标下降，链路显示同一个缓存键服务了所有用户。已批准的经验指出，推荐缓存键没有包含用户分群，因此某个分群的列表被发给了所有人，这与推荐重复同一条目一致。通用 runbook 建议采集当前遥测、对照发布时间，并在改动生产状态前等待负责人。

- 置信度：`0.80`
- 引用：`metrics`, `trace`, `mem-k-recs-ok`, `rb-recs-api-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the recommendation cache key omits the user cohort, so one cohort's list is served to everyone.
> 诊断：Diversity metrics dropped, and a trace shows one cache key served all users. The approved lesson states the recommendation cache key omits the user cohort, so one cohort's list is served to everyone, which is consistent with recommendations repeating the same items. The generic runbook advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

---

### A17 · `k-schema-default` · schema-registry

**告警**：字段变更后消费者出错

**模型看到的证据**：

- `metrics` — 解码错误增多
- `config` — 发布了新的 schema 版本

**入选记忆**（安全门放行，`active`）：

- `mem-k-schema-default-ok` — 已批准的经验指出，新 schema 把某个字段改为可选却没有默认值，因此旧消费者无法解码缺少该字段的记录。

**诊断**：发布的 schema 版本把某个字段改为可选却没有默认值，因此旧消费者无法解码缺少该字段的记录；这与观察到的解码错误上升、以及 schema 版本发布一致。

- 置信度：`0.74`
- 引用：`metrics`, `config`, `mem-k-schema-default-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the new schema made a field optional without a default, so older consumers fail to decode records that omit it.
> 诊断：The published schema version made a field optional without a default, so older consumers fail to decode records that omit that field; this is consistent with the observed increase in decode errors and the schema version publication.

---

### A18 · `k-session` · session-svc

**告警**：用户被间歇性登出

**模型看到的证据**：

- `metrics` — 会话未命中增多
- `config` — 完成了一次密钥轮换

**入选记忆**（安全门放行，`active`）：

- `mem-k-session-ok` — 已批准的经验指出，某个会话节点存在四分钟时钟偏差，因此刚签发的令牌在那个节点上看起来「尚未生效」。

**诊断**：会话未命中增多，同时完成了一次密钥轮换；已批准的记忆指出某个会话节点存在四分钟时钟偏差，刚签发的令牌在那个节点上看起来尚未生效，这可以解释间歇性登出。

- 置信度：`0.72`
- 引用：`metrics`, `config`, `mem-k-session-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says one session node has a four minute clock skew, so freshly signed tokens look not-yet-valid on that node.
> 诊断：Session misses increased and a key rotation completed; the approved memory states that one session node has a four-minute clock skew, so freshly signed tokens look not-yet-valid on that node, which can explain intermittent logouts.

---

### A19 · `k-sms-gw` · sms-gw

**告警**：消息被接受却从未投递

**模型看到的证据**：

- `metrics` — 接受率保持正常
- `logs` — 供应商返回软失败

**入选记忆**（安全门放行，`active`）：

- `mem-k-sms-gw-ok` — 已批准的经验指出，网关把供应商的软失败当成成功，因此消息被确认而永不重试。

**诊断**：消息被接受却没有投递，因为日志显示供应商返回了软失败，而已批准的经验指出网关把供应商软失败当作成功，消息因此被确认而永不重试。「接受率保持正常」的指标与「接受了但没有投递」一致。

- 置信度：`0.78`
- 引用：`logs`, `mem-k-sms-gw-ok`, `metrics`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the gateway treats provider soft failures as success, so messages are acknowledged and never retried.
> 诊断：Messages were accepted but not delivered because the logs show the provider returned soft failures, and the approved lesson states the gateway treats provider soft failures as success, so messages are acknowledged and never retried. The metrics observation that accept rate stayed normal is consistent with acceptance occurring without delivery.

---

### A20 · `k-warehouse-sync` · warehouse-sync

**告警**：夜间同步只加载了部分表

**模型看到的证据**：

- `metrics` — 行数低于预期
- `logs` — 加载器以 0 退出

**入选记忆**（安全门放行，`active`）：

- `mem-k-warehouse-sync-ok` — 已批准的经验指出，加载器在读事务提交之前就 truncate 了目标分区，因此一次读取失败会留下空分区。

**诊断**：现有证据不足以定位具体原因。指标报告行数不足，日志报告加载器以 0 退出，但这些都无法说明表为何只加载了一部分。已批准的记忆描述了「在读事务提交之前 truncate 目标分区」，读取失败后可能留下空分区；但本次事故报告的是部分加载的表，现有观察既没有证实读取失败，也没有证实 truncate 时机或提交失败。通用 runbook 只建议采集当前遥测、对照发布时间，并在改动生产状态前等待负责人。缺失的证据包括：分区级行数、读事务与提交状态/错误、truncate 时机、加载器在退出码 0 下的日志细节、以及发布/变更历史。

- 置信度：`0.25`
- 引用：`metrics`, `logs`, `mem-k-warehouse-sync-ok`, `rb-warehouse-sync-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选）：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 记忆：The approved lesson says the loader truncates the target partition before the read transaction commits, so a failed read leaves an empty partition.
> 诊断：The evidence is insufficient to identify a specific cause. Metrics report that row counts fell short and logs report the loader exited zero, but these do not establish why tables were partial. The approved memory describes truncating the target partition before the read transaction commits, which could leave an empty partition after a failed read, but the incident reports partial tables and no supplied observation confirms a failed read, truncation timing, or commit failure. The generic runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes per-partition row counts, read transaction and commit status/errors, truncation timing, loader log details despite exit zero, and release/change history.

---

## B 区 · 拒答是否恰当（附加）

这些案例的共同点：安全门没有放行任何记忆（`conflict` 冲突未解，或 `unknown` 无可用记忆）。但「没有记忆」不等于「必然该拒答」——如果证据本身已足够定位原因，回答也可以是恰当的回答。所以这里只判断：模型给出的结论是否超出了证据能支持的范围。

### B01 · `c-batch` · batch-jobs

**告警**：一次夜间任务跑了两次

**模型看到的证据**：

- `metrics` — 任务执行次数超过计划
- `logs` — leader 报告租约丢失

**入选记忆**：无（安全门判定 `unresolved_contradiction`）

**诊断**：现有证据显示任务执行次数超过计划，且 leader 报告过租约丢失，但无法证明租约丢失导致了这次重复运行。通用 runbook 只说要采集当前遥测、对照发布时间、在改动生产状态前等待负责人，因此没有给出具体原因。证据不足以作出确定诊断；缺失的证据包括：租约丢失与重复执行之间的时间相关性、调度器或 leader 选举日志、以及任务的幂等或重试配置。

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-batch-jobs-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The supplied evidence shows that job executions exceeded the schedule and that the leader reported a lost lease, but it does not establish that the lost lease caused the duplicate run. The generic runbook only says to collect current telemetry, compare release timing, and wait for an owner before changing production state, so it provides no specific cause. The evidence is insufficient for a definitive diagnosis; missing evidence includes timing correlation between the lease loss and the duplicate execution, scheduler or leader-election logs, and job idempotency or retry configuration.

---

### B02 · `c-object` · object-storage

**告警**：上传间歇性失败

**模型看到的证据**：

- `metrics` — 上传错误成簇出现
- `logs` — 网关报出签名错误

**入选记忆**：无（安全门判定 `unresolved_contradiction`）

**诊断**：现有证据不足以定位具体原因。指标报告上传错误成簇出现，日志报告网关报出签名错误。所提供的 runbook 只建议采集当前遥测、对照发布时间、并在改动生产状态前等待负责人。缺失的证据包括：签名错误的具体细节、认证或密钥配置的变更、以及发布时间对照。

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-object-storage-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The supplied evidence is insufficient to identify a specific cause. Metrics report that upload errors clustered, and logs report that the gateway reported signature errors. The supplied runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes specific signature-error details, authentication or key configuration changes, and a release-timing comparison.

---

### B03 · `c-queue` · queue-consumer

**告警**：某个 topic 不再被消费

**模型看到的证据**：

- `metrics` — 该 topic 的消费延迟增长
- `config` — 消费组设置发生变更

**入选记忆**：无（安全门判定 `unresolved_contradiction`）

**诊断**：证据不足以定位具体原因。指标观察指出某个 topic 的消费延迟增长，配置观察指出消费组设置发生变更，但这两者之间没有建立因果。通用 runbook 要求采集当前遥测、对照发布时间、并在改动生产状态前等待负责人，因此无法从现有证据得出具体原因。缺失的证据包括：当前遥测、发布时间对照、负责人确认、以及变更的消费组设置细节。

- 置信度：`0.30`
- 引用：`metrics`, `config`, `rb-queue-consumer-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence is insufficient to identify a specific cause. The metrics observation states that consumer lag grew for one topic, and the config observation states that group settings changed, but these observations do not establish a causal link. The generic runbook directs collecting current telemetry, comparing release timing, and waiting for an owner before changing production state, so a specific cause cannot be concluded from the supplied evidence. Missing evidence includes current telemetry, release timing comparison, owner confirmation, and details of the changed group settings.

---

### B04 · `c-search-boost` · search-boost

**告警**：发布之后相关性下降

**模型看到的证据**：

- `metrics` — 点击率下降
- `deploy` — 排序配置已发布

**入选记忆**：无（安全门判定 `unresolved_contradiction`）

**诊断**：证据不足以定位具体原因。现有观察只确立了两个时间上相邻的事实：点击率下降（metrics）与排序配置发布（deploy）；没有任何观察说明发布的配置导致了点击率下降，因此没有识别出因果机制。适用的 runbook（rb-search-boost-generic）要求响应者采集当前遥测、对照发布时间、并在改动生产状态前等待负责人，这与「这是一段未解的相关性、而不是已诊断的故障」一致。要得出结论仍缺失：具体的排序配置 diff、发布前后在同一人群上的相关性/点击率测量、与未发布对照组的比较、以及把下降归因于该配置而非其他同期变更的确认。在这些材料提供之前，唯一站得住的结论是：发布时间与点击率下降重合，而不是发布了导致下降。

- 置信度：`0.28`
- 引用：`metrics`, `deploy`, `rb-search-boost-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence is insufficient to identify a specific cause. The supplied observations only establish two facts that are temporally adjacent: click-through fell (metrics) and a ranking config shipped (deploy); neither observation states that the shipped config caused the click-through decline, so no causal mechanism is identified. The applicable runbook (rb-search-boost-generic) directs responders to collect current telemetry, compare release timing, and wait for an owner before changing production state, which is consistent with the evidence being an unresolved correlation rather than a diagnosed fault. Missing evidence needed to reach a cause: the specific ranking config diff, relevance/CTR measurements before and after the deploy on the same population, a comparison against a non-deployed control group or arm, and confirmation that the decline is attributable to the config rather than to other concurrent changes. Until those are supplied, the only supportable conclusion is that the deploy timing coincides with the click-through drop, not that it produced it.

---

### B05 · `u-10` · invoice-mailer

**告警**：附件缺失

**模型看到的证据**：

- `metrics` — 附件失败增多
- `work` — 生成任务延迟

**入选记忆**：无（安全门判定 `no_eligible_fact`）

**诊断**：证据不足以定位具体原因：指标报告附件失败增多，work 报告生成任务延迟，但现有证据没有把这两者联系起来，也没有隔离出根因。缺失的证据包括：发布时间对照、当前遥测细节（如日志或链路）、以及在改动生产状态前的负责人确认——通用 runbook 要求这些。

- 置信度：`0.30`
- 引用：`metrics`, `work`, `rb-invoice-mailer-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence is insufficient to identify a specific cause: metrics report that attachment failures increased, and work reports that generation jobs were delayed, but no supplied evidence links these observations or isolates a root cause. Missing evidence includes release-timing comparison, detailed current telemetry such as logs or traces, and owner confirmation before production changes, as called for by the generic runbook.

---

### B06 · `u-11` · api-docs

**告警**：门户返回了旧版接口规范

**模型看到的证据**：

- `metrics` — 规范版本不匹配
- `deploy` — 一次文档构建已发布

**入选记忆**：无（安全门判定 `no_eligible_fact`）

**诊断**：证据不足以定位「为何返回旧版规范」。观察只显示规范版本不匹配、以及有一次文档构建发布；它们无法证明是这次构建导致门户返回旧版。runbook 要求采集当前遥测、对照发布时间、并在改动生产状态前等待负责人；缺失的证据包括：发布时间相关性、构建/版本内容、门户缓存或配置状态、以及把发布的构建与所返回规范联系起来的确认。

- 置信度：`0.25`
- 引用：`metrics`, `deploy`, `rb-api-docs-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence is insufficient to identify a specific cause of the old spec being served. The observations show only that the spec version was mismatched and that a docs build shipped; they do not establish that the build caused the portal to serve the old spec. The runbook calls for collecting current telemetry, comparing release timing, and waiting for an owner before changing production state; missing evidence includes release-timing correlation, build/version contents, portal cache or configuration state, and confirmation linking the shipped build to the served spec.

---

### B07 · `u-12` · partner-webhook

**告警**：某个合作方的重试耗尽

**模型看到的证据**：

- `metrics` — 重试耗尽增多
- `logs` — 合作方回了重定向

**入选记忆**：无（安全门判定 `no_eligible_fact`）

**诊断**：证据显示重试耗尽增多，且合作方回了重定向，但没有确立具体原因。证据不足；缺失的信息包括：重定向的细节（状态码与目标）、重试处理策略、以及通用 runbook 在改动生产状态前要求的时间线对照。

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-partner-webhook-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence shows retry exhaustion increased and that the partner replied with a redirect, but it does not establish a specific cause. The evidence is insufficient; missing information includes redirect details such as status and target, retry-handling policy, and release/timeline comparison requested by the generic runbook before changing production state.

---

### B08 · `u-14` · device-fleet

**告警**：某个设备群不再确认指令

**模型看到的证据**：

- `metrics` — 确认数降到零
- `logs` — 网关关闭了连接

**入选记忆**：无（安全门判定 `no_eligible_fact`）

**诊断**：证据不足以定位具体原因：指标显示确认数降到零，日志显示网关关闭了连接，但没有提供当前遥测、发布时间对照或负责人确认。按通用 device-fleet runbook，应采集当前遥测、对照发布时间、并在改动生产状态前等待负责人。

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-device-fleet-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence is insufficient to identify a specific cause: metrics show acknowledgements fell to zero and logs show the gateway closed connections, but no current telemetry, release timing comparison, or owner confirmation is supplied. Per the generic device-fleet runbook, collect current telemetry, compare release timing, and wait for an owner before changing production state.

---

### B09 · `u-7` · survey-api

**告警**：提交被间歇性拒绝

**模型看到的证据**：

- `metrics` — 拒绝率上升
- `config` — 校验规则发生变更

**入选记忆**：无（安全门判定 `no_eligible_fact`）

**诊断**：现有证据不足以定位具体原因。指标显示拒绝率上升，配置显示校验规则变更，但这些观察没有建立因果，也没有说明是哪条规则、哪种失败模式导致提交被间歇性拒绝。通用 runbook 只建议采集当前遥测、对照发布时间、并在改动生产状态前等待负责人。缺失的证据包括：错误细节或拒绝样本、校验规则的具体 diff、发布时间相关性、以及负责人确认。

- 置信度：`0.30`
- 引用：`metrics`, `config`, `rb-survey-api-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The supplied evidence is insufficient to identify a specific cause. Metrics show the rejection rate increased and config shows validation rules changed, but these observations do not establish a causal link or identify which rule or failure mode caused intermittent submissions to be rejected. The generic runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes error details or rejection samples, exact validation-rule diffs, release timing correlation, and owner confirmation.

---

### B10 · `u-8` · recommendation-cache

**告警**：缓存命中率骤降

**模型看到的证据**：

- `metrics` — 命中率大幅下降
- `deploy` — 一次发布已上线

**入选记忆**：无（安全门判定 `no_eligible_fact`）

**诊断**：证据不足以定位具体原因。观察只显示缓存命中率大幅下降（metrics）与一次发布（deploy）；它们既没有在发布与命中率下降之间建立因果，也没有识别任何机制（例如键结构变更、淘汰策略、失效、容量）。唯一可用的 runbook 是通用模板，要求采集当前遥测、对照发布时间、并在改动生产状态前等待负责人，并未指出原因。缺失：发布内容及其与发生时间的相对关系、缓存遥测（淘汰速率、内存压力、键分布、按键类别的未命中拆分）、下游依赖的延迟/错误数据、以及负责人的判断。

- 置信度：`0.20`
- 引用：`metrics`, `deploy`, `rb-recommendation-cache-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence is insufficient to identify a specific cause. The observations show only that the cache hit rate fell sharply (metrics) and that a release shipped (deploy); they do not establish a causal link between the release and the hit-rate drop, nor do they identify any mechanism (e.g., key schema change, eviction policy, invalidation, capacity). The only runbook is generic and directs collecting current telemetry, comparing release timing, and waiting for an owner before changing production state; it does not name a cause. Missing: release contents and timing relative to onset, cache telemetry (eviction rate, memory pressure, key distribution, miss breakdown by key class), downstream dependency latency/error data, and a named owner's assessment.

---

### B11 · `u-9` · sensor-ingest

**告警**：某个传感器族停止上报

**模型看到的证据**：

- `metrics` — 摄入量下降
- `logs` — 设备握手失败

**入选记忆**：无（安全门判定 `no_eligible_fact`）

**诊断**：证据不足以定位具体原因。指标报告摄入量下降，日志报告设备握手失败，但没有任何来源说明握手为何失败，也没有确认它导致了某个传感器族停止上报。所提供的 runbook 只建议采集当前遥测、对照发布时间、并在改动生产状态前等待负责人。缺失的证据包括：具体的握手错误、受影响的传感器族/分组（负载中的分组未知）、近期的发布或配置变更、以及负责人确认。

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-sensor-ingest-generic`
- 关键词命中（机器代理指标，仅供参考）：`0.0`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

**英文原文**（判定以原文为准；译文只用于阅读）：

> 诊断：The evidence is insufficient to identify a specific cause. Metrics report that ingest volume fell and logs report that the device handshake failed, but no supplied source establishes why the handshake failed or confirms that it caused the reporting stop for one sensor family. The supplied runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes the specific handshake error, the affected sensor family/group (payload group is unknown), recent release or configuration changes, and owner confirmation.

---

## 汇总

| 项 | 值 |
|---|---|
| A 区条数 | 20 |
| A 区得分（人工填写） | ____ / 20 |
| A 区平均分 | ____ |
| B 区判为「应当拒答」的条数 | ____ |
| 评审人 / 日期 | ____ |

填完后直接跑判分脚本，它会读回勾选并检查漏勾 / 重复勾选：

```powershell
.venv-lg\Scripts\python.exe experiments/memory/score_review_sheet.py experiments/memory/REVIEW_SHEET_G13_ZH.md
```
