# SignalDesk 发布与恢复

## V2 求职版 · 2026-12-10

当前交付为 `signaldesk-v2.zip`。解压后在包含 `README.md` 的目录执行以下 PowerShell 命令。已有项目虚拟环境的机器可以直接用该环境执行最后一行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m scripts.handoff_demo --discovery
```

依赖安装完成后，两条演示都可离线运行。打开终端打印的调查链接，先看指标候选，再点击 **Check linked services**。编号 `507c8a23482285a8` 的案例应新增结账服务，显示 163 条参考窗请求和 142 条告警窗请求。编号 `19f2adaa5f6bed93` 的案例应显示已查过、没有新增候选。复制交接卡并刷新同一调查，仍可读到补查结果。按 Ctrl+C 结束本地进程。

只读浏览可以直接打开包内的[离线交接页](../docs/candidate-discovery.html)。[简历成果卡](../docs/showcase-card.md)提供三分钟讲法。[逐案对照](../experiments/rcaeval/candidate_discovery/RESULTS.md)记录了开发错例和独立留出样本。

压缩包内的 `V2-MANIFEST.json` 记录各文件的 SHA-256 和 Git 基础提交。工作区的最终内容以清单为准。包内附有 V1 源码快照和 V2 演示所需的小型记录。复跑完整数据实验时，按实验说明准备固定版本的原始数据。

**收口决定**　V2 用于本地求职演示。补查结果在当前服务进程内复用。后续若取得由值班人独立裁定的调查轨迹、可核验的处置结果，并能在独立事故上按相同查询预算对照现有策略，再重启 RL 评估。

## V1 源码快照

2026 年 12 月 2 日冻结的 [signaldesk-v1.zip](signaldesk-v1.zip) 包含应用、前端、演示脚本、测试、实验结果和项目文档，共 378 个文件。压缩包内的 `V1-MANIFEST.json` 另列每个文件的 SHA-256。此版本包含冻结时工作区里的改动，Git 基线提交为 `bfaed4e0a524721d6d74024211c495d474b991f1`。

压缩包的 SHA-256 为 `513841914e3250facb7109f4148d86faa5826062242d8d8677f8d51d9fe9eb32`。在 PowerShell 中可以用 `Get-FileHash .\releases\signaldesk-v1.zip` 核对下载的文件。

## 重现演示

将快照解压到空目录，进入包含 `pyproject.toml` 的目录。使用 Python 3.11 或更高版本，在激活的虚拟环境内运行：

```powershell
python -m pip install -r requirements.txt
python -m scripts.handoff_demo
```

终端打印 Sock Shop 和 Train Ticket 两条交接链接。前者保留两个候选并停止处置，后者进入人工审批。每次启动都会新建临时数据库。首次安装需要可用的依赖包，演示本身可以离线运行。

## 冻结验收

在空目录中解压并逐项验证文件哈希后，使用恢复出的应用运行了两起事故。Sock Shop 为 `ABSTAINED`，交接中保留 1.03 倍的分差；Train Ticket 为 `AWAITING_APPROVAL`，产生一条待审动作。审批冒烟和前端静态检查也通过。

冻结前的开发环境为 597 项通过、22 项跳过；独立解压环境为 595 项通过、24 项跳过。独立验收使用临时 Git 仓库运行包含 `git check-ignore` 的仓库检查。安装了开发测试依赖后可运行 `python -m pytest`；仅体验演示无需初始化 Git。演示指南在压缩包内的 `docs/demo-runbook.md`。
