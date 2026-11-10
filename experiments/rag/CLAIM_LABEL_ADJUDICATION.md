# 标签裁定后的数字变化（G-22 / G-23）

由 `experiments/rag/claim_label_adjudication.py` 生成。**不调用任何模型**：所有数字都来自已经落盘的判定，只更换标签后重算。

## 为什么这次改标签不是「调参」

冻结留出集是**两态**的：每条只能是 `supported` 或 `unsupported`。这意味着 verifier 输出 `partial` 时，**永远算错**——「谨慎地转人工」和「判错了」在旧口径下是同一个结果。0.8750 和 time_window 的 0.50 都是在这个规则下测出来的。

项目所有者对「窄时间窗」的裁定引入了 `partial` 作为**期望标签**（第一次出现）。这是一个测量口径的改变，不是为了让分数好看：被改的 9 条全部是「在宽窗口上测了数值，却把它当成窄窗口的已知」。

## 裁定

### `time_window` · 结论 `partial`

- 规则：来源在某段时间窗 W 上测得一个数值，断言把这个数值收窄到 W 的子窗口 W' 时，判 partial：在 W 上的测量不构成在 W' 上的证据。
- 理由：在 03:00-03:40 上测得 0.8% 不等于在 03:10-03:20 也是 0.8%。原标签允许子窗口继承整体数值，等于让系统把一个它没测过的窗口当成已知。两个独立家族在 100 条样本上同时反对这一组，一致指向同一个语义错误。
- 代价：time_window 这一类的 supported 会大幅减少，这条路径会更多路由到人工复核。
- 裁定人：项目所有者（Chensq）（2026-11-10）

## 被改的案例（9 条）

| case_id | 类别 | 原标签 | 新标签 |
|---|---|---|---|
| `tw-01` | time_window | `supported` | `partial` |
| `tw-03` | time_window | `supported` | `partial` |
| `tw-05` | time_window | `supported` | `partial` |
| `tw-07` | time_window | `supported` | `partial` |
| `tw-09` | time_window | `supported` | `partial` |
| `tw-11` | time_window | `supported` | `partial` |
| `tw-13` | time_window | `supported` | `partial` |
| `tw-17` | time_window | `supported` | `partial` |
| `tw-19` | time_window | `supported` | `partial` |

## 各臂在新旧标签下的表现

| 臂 | 口径 | 状态准确率 | 不支持误接收 | supported recall | 判 partial 比例 |
|---|---|---:|---:|---:|---:|
| `lexical` | frozen | 0.2150 | 0.6606 | 0.4725 | 0.3750 |
| `lexical` | adjudicated **（新口径）** | 0.1700 | 0.6864 | 0.4146 | 0.3750 |
| `rules` | frozen | 0.5250 | 0.2844 | 0.4396 | 0.1650 |
| `rules` | adjudicated **（新口径）** | 0.5250 | 0.2627 | 0.4878 | 0.1650 |
| `hardened` | frozen | 0.6000 | 0.2844 | 0.6264 | 0.1700 |
| `hardened` | adjudicated **（新口径）** | 0.5550 | 0.3390 | 0.5854 | 0.1700 |
| `llm` | frozen | 0.8750 | 0.0092 | 0.8352 | 0.1200 |
| `llm` | adjudicated **（新口径）** | 0.9200 | 0.0085 | 0.9268 | 0.1200 |
| `cross_family` | frozen | 0.9100 | 0.0175 | 0.8605 | 0.0800 |
| `cross_family` | adjudicated **（新口径）** | 0.9400 | 0.0167 | 0.9250 | 0.0800 |

## 怎么读这张表

- **准确率上升不代表能力提升**：有 9 条从「不可能对」变成「可以对」，分母和类别都没变。真正的变化是**测量口径**允许 `partial` 存在。
- **不支持误接收几乎不变**：这个指标只看 `predicted == supported` 而 `expected != supported`，改标签只会让那 9 条从「误接收的分子之外」变成「负例之一」。它是安全指标，也是唯一一个**没有**因为改口径而变宽松的指标。
- **判 partial 比例**才是这个改动真正影响的量：旧口径下它是纯粹的损失，新口径下它是一种答案。
- **确定性门反而变差**：`hardened` 0.6000 → 0.5550，不支持误接收 0.2844 → 0.3390。它无法输出 `partial`，而那 9 条现在是 partial，只能算错。一个「改口径只让某个数字变好看」的改动会同时让确定性门变好，这次没有。

## 仍然成立的限制

- 这些数字仍然只来自**同族**出题、同族判题的留出集；跨族复核只覆盖 100 条样本。
- 只裁定了一个规则（窄时间窗）。另外三个规则问题（lexical_trap 的等价措辞、cross_source 的跨来源拼接、mixed_language 的术语翻译）**尚未裁定**，那些案例仍按冻结标签计分。
- 标签一旦可以由裁决改动，这个留出集就不再是「先于评分固定」的独立证据；它的独立性现在依赖**裁定是否记名、可追溯、且不针对被判方**。本文件与`claim_label_overrides.py` 提供的就是这条追溯链。

## 复现

```powershell
.venv-lg\Scripts\python.exe experiments\rag\claim_label_adjudication.py
.venv-lg\Scripts\python.exe -m pytest -q tests\test_claim_label_overrides.py
```
