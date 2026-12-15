# 调用链值班交接单

从项目根目录运行。脚本使用 Python 标准库读取本轮成对 span 核查的 `RESULTS.json`。生成的 HTML 可在浏览器离线打开并打印成 A4 PDF，每个案例另起一页。

```powershell
python -m experiments.rcaeval.span_pair.handoff --output span-handoff.html
```

用 `--case` 按案例名称或 ID 导出单例。用 `--results` 指定其他一次核查的 JSON。

交班时先核对参考窗和观测窗，再读覆盖和计时。接口的已采集 span、状态码和两端配对数说明当前记录覆盖到哪里。耗时 P90 以毫秒展示。子调用重叠使用裁剪到父 span 内的直接子调用区间并集，剩余耗时先逐条扣除重叠再计算 P90。剩余耗时也可能包含采集遗漏的下游等待。讨论完现场证据后，可点击“展开回放对照”查看数据集案例和注入标签。

如果两窗缺少同一接口的可比调用边，先按告警接口补查同一批请求、状态和采样覆盖。只有覆盖可比时，才适合用子调用重叠和剩余耗时进一步定位耗时落在哪段。实验读数用于缩小排查范围。

[打开交接单](span-handoff.html) · [本轮核查结果](../experiments/rcaeval/span_pair/RESULTS.json)
