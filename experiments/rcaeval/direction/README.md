# RCAEval 下降延迟的方向核验

V2 在现规则本来要作答、且首位候选由下降的延迟百分位推到首位时，多查一次前两名服务同窗的错误指标和工作负载。首位候选的错误指标须有充分覆盖且升高，原回答才能保留。工作负载供阅读；V2 不会改推另一名服务。比较使用现规则、一模一样的补查但保留原回答的等预算控制，以及 V2。

[预注册协议](PROTOCOL.md)记录了时间窗、覆盖阈值和盲态选样。固定样本[清单](cohort.json)包括 31 案。唯一的不足层 RE3-OB/f2 只有 1 个未评分的合格样本，其余层各 2 个。现有 pilot、handoff 和 zero-baseline 已评分样本均排除。[发布版原始数据](https://huggingface.co/datasets/phamquiluan/RCAEval/tree/8b6c06a7a15bcecdbf70b611a13b789c5925dc17)

## 盲测结果

| 策略 | 正确 | 错报 | 弃权 | 回答覆盖 | 逻辑查询 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 现规则 | 26 | 3 | 2 | 29/31 | 31 |
| 等预算控制 | 26 | 3 | 2 | 29/31 | 31 |
| 方向核验 V2 | 26 | 3 | 2 | 29/31 | 31 |

29 个可回答案例中有 12 个由延迟百分位排到首位，12 个首位指标均升高。因此盲测触发 0 次补查，纠错、引错、错报转弃权和正确转弃权均为 0。两名候选的错误指标和工作负载覆盖分母均为 0，无法估计在触发案例上的信号可用性或V2 效果。三组在这批案例的原路径上输出一致。

预测在读取标签前封存，SHA-256 为 `e3a1df95a520ea821f6ed8fe322b46ac3162fa5d89a88ca279ab24fddd382052`。[逐案评分、信号覆盖和源文件校验值](RESULTS.json)

## 旧错例回放

现规则把 `ts-preserve-service` 排在第一位，其 P90 延迟从 0.900 降至 0.475。两名候选的同窗工作负载中位数分别维持在 0.133 和 0.067，每窗都有 360/360 个有效数据点，两者均没有同名错误指标。等预算控制查询 2 次后仍错报，V2 用相同的 2 次查询转为弃权。官方注入服务 `ts-auth-service` 在两名候选之外。[开发案实测](DEVELOPMENT.json)

## 复跑

从仓库根目录运行。准备和打开标签阶段需要 PyArrow，预测和评分阶段使用安装了项目依赖的 Python 环境。预测文件先封存并校验数据来源，独立的 `gold` 子命令随后打开标签。复跑请选一个新的临时目录。

```powershell
$direction = Join-Path $env:TEMP ('sd-rcaeval-direction-' + [guid]::NewGuid())
python -m experiments.rcaeval.direction.prepare lock $direction
python -m experiments.rcaeval.direction.prepare prepare $direction
.\.venv-lg\Scripts\python.exe -m experiments.rcaeval.direction.evaluate predict $direction
$seal = (Get-Content (Join-Path $direction 'predictions.sha256')).Trim()
python -m experiments.rcaeval.direction.prepare gold $direction --predictions-sha256 $seal
.\.venv-lg\Scripts\python.exe -m experiments.rcaeval.direction.evaluate score $direction --output (Join-Path $direction 'results.json')
```
