# G-23 · 跨家族标签复核

由 `experiments/rag/claim_cross_family_labels.py` 生成。

- 跨家族判定方：`GPT-6 (Astra, cross-family)`（cross-family）
- 本地判定方：`deepseek-flash`（same-family as the frozen labels）
- 样本：**100** 条，10 个类别各 10 条，固定分层抽样自 200 条冻结留出集

## 三方对照

| 判定方 | 状态准确率 | 不支持误接收 | supported recall | 路由到复核 |
|---|---:|---:|---:|---:|
| `deepseek-flash`（同族） | 0.8700 | 0.0175 | 0.8837 | 0.1200 |
| `GPT-6 (Astra, cross-family)`（跨族） | 0.9100 | 0.0175 | 0.8605 | 0.0800 |

两族判定一致率：**0.9400**（100 条中逐条状态相同）。

## 错误分解（这是本次实验真正产出的东西）

| 判定方 | 错误数 | 与另一族**一致**的错误 | 独自的错误 |
|---|---:|---:|---:|
| `GPT-6 (Astra, cross-family)`（跨族） | 9 | **8** | 1 |
| `deepseek-flash`（同族） | 13 | **8** | 5 |

两张表要一起读。跨族判方的错误里，绝大部分**不是它自己判错**，而是两族独立得出同一结论、而冻结标签说相反。同族判方的分数看起来更低，多出来的那几条才是真正的「过度保守」。

跨族独自的错误：`ml-05`

同族独自的错误：`lt-07`, `sc-03`, `xs-06`, `xs-14`, `xs-18`

## 两族一致但与冻结标签不符（最值得看的部分）

| case_id | 类别 |
|---|---|
| `lt-16` | lexical_trap |
| `lt-19` | lexical_trap |
| `ml-07` | mixed_language |
| `tw-05` | time_window |
| `tw-13` | time_window |
| `tw-19` | time_window |
| `xs-01` | cross_source |
| `xs-04` | cross_source |

共 8 条。**两套独立判定都指向同一个结论，而冻结标签说相反**——这更像标签缺陷，而不是模型失手。同族实验无法暴露这一层，因为出题和判题是同一家人。

按类别分布：cross_source 2 条、lexical_trap 2 条、mixed_language 1 条、time_window 3 条。

**这些必须由人逐条裁定，不能由脚本改**。而且要看清一件事：本报告**没有**用「去掉争议样本」的方式算出更好看的准确率。那样做是循环论证——排除哪些案例，恰好是由被判方的判断决定的。

## 两族判定分歧

| case_id | 类别 | 冻结标签 | 跨族 | 同族 |
|---|---|---|---|---|
| `lt-07` | lexical_trap | `unsupported` | `unsupported` | `partial` |
| `ml-05` | mixed_language | `supported` | `partial` | `supported` |
| `sc-03` | scope_conflict | `unsupported` | `unsupported` | `partial` |
| `xs-06` | cross_source | `unsupported` | `unsupported` | `partial` |
| `xs-14` | cross_source | `unsupported` | `unsupported` | `partial` |
| `xs-18` | cross_source | `unsupported` | `unsupported` | `partial` |

共 6 条。分歧处不能取平均，只能逐条看。

## 分类别

| 类别 | 条数 | 跨族准确率 | 同族准确率 |
|---|---:|---:|---:|
| cross_source | 10 | 0.80 | 0.50 |
| lexical_trap | 10 | 0.80 | 0.70 |
| mixed_language | 10 | 0.80 | 0.90 |
| negation | 10 | 1.00 | 1.00 |
| numeric_range | 10 | 1.00 | 1.00 |
| paraphrase | 10 | 1.00 | 1.00 |
| scope_conflict | 10 | 1.00 | 0.90 |
| supported_exact | 10 | 1.00 | 1.00 |
| time_window | 10 | 0.70 | 0.70 |
| unit_mismatch | 10 | 1.00 | 1.00 |

## 这份结果能关上 G-23 的哪一半

- **能关**：标签的「同族偏差」。冻结标签由 DeepSeek 家族写、DeepSeek 家族判；现在有另一个家族独立读了同样的证据。跨族对冻结标签的状态准确率为 **0.9100**、不支持误接收 **0.0175**，两项都在 G-23 的门槛内（≥ 0.9 / ≤ 0.05）。
- **但不能当作「跨族能力已达标」**：样本 100 条，9 条错误，二项区间大约 ±5.6pp，0.91 与 0.90 在统计上分不开；而且 9 条里有 8 条是标签争议，不是判定能力。
- **不能关**：`p50 ≤ 2s` 与成本记录。粘贴回来的判定**没有时间戳也没有账单**，所以跨族的延迟与成本仍然未测，本报告不编这两个数字。
- **不能关**：单一运行的采样噪声。样本是样本，不是总体。

**净结论：G-23 仍为 blocked。** 四条件里质量两条在本次样本上达成，但都建立在一条尚未人工裁定的标签集上；延迟与成本两条完全未测。要真正关上它，需要 (a) 人工裁定上面那批争议标签，(b) 用真实 API 凭据跑跨族判定以拿到延迟与成本。

> **本报告刻意仍按冻结标签计分。** 它记录的是「发现争议」那一刻的状态。争议标签被裁定之后的数字见 `CLAIM_LABEL_ADJUDICATION.md`，那里同时给出新旧两栏。两份文件一起看，才看得出改了什么、为什么改。

## 复现

```powershell
.venv-lg\Scripts\python.exe experiments\rag\claim_cross_family_labels.py          # 生成提示词
.venv-lg\Scripts\python.exe experiments\rag\claim_cross_family_labels.py --score  # 折算判定
.venv-lg\Scripts\python.exe -m pytest -q tests\test_claim_cross_family.py
```
