# 标签裁定后的数字变化（G-22 / G-23）

由 `experiments/rag/claim_label_adjudication.py` 生成。**不调用任何模型**：所有数字都来自已经落盘的判定，只更换标签后重算。

## 为什么这次改标签不是「调参」

冻结留出集是**两态**的：每条只能是 `supported` 或 `unsupported`。这意味着 verifier 输出 `partial` 时，**永远算错**——「谨慎地转人工」和「判错了」在旧口径下是同一个结果。0.8750 和 time_window 的 0.50 都是在这个规则下测出来的。

项目所有者对「窄时间窗」的裁定引入了 `partial` 作为**期望标签**（第一次出现）。这是一个测量口径的改变，不是为了让分数好看：被改的 9 条全部是「在宽窗口上测了数值，却把它当成窄窗口的已知」。

## 裁定

### `time_window_quantity_subset` · 结论 `partial`

- 规则：来源在某段时间窗 W 上测得一个数值，断言把这个数值收窄到 W 的子窗口 W' 时，判 partial：在 W 上的测量不构成在 W' 上的证据。
- 理由：在 03:00-03:40 上测得 0.8% 不等于在 03:10-03:20 也是 0.8%。原标签允许子窗口继承整体数值，等于让系统把一个它没测过的窗口当成已知。两个独立家族在 100 条样本上同时反对这一组，一致指向同一个语义错误。
- 代价：time_window 这一类的 supported 会大幅减少，这条路径会更多路由到人工复核。
- 裁定人：项目所有者（Chensq）（2026-11-10）

### `semantic_equivalence` · 结论 `supported`

- 规则：措辞不同但描述同一机制的断言判 supported。
- 理由：「cache 600 秒」与「600 秒后失效」是同一件事，只是换了动词。按字面抓措辞会让 lexical_trap 整个类别变成措辞考试，而不是证据考试。
- 代价：这一条放宽；但它只适用于机制等价，不适用于数量、范围、极性的差异，那些仍判 unsupported。
- 裁定人：项目所有者（Chensq）（2026-11-10）

### `compound_ungrounded_clause` · 结论 `partial`

- 规则：复合断言里一半有依据、另一半在被引来源中**完全找不到支撑值**时，判 partial。若另一半与来源**矛盾**，仍判 unsupported。
- 理由：三态标签的意义就是区分「半对」与「全错」。旧的两态口径把两者压成 unsupported，于是「谨慎」和「判错」不可区分。
- 代价：复合并断言不再进 unsupported 负例，unsupported 类别变小；误接收指标不受影响，因为它只看 predicted == supported。
- 裁定人：项目所有者（Chensq）（2026-11-10）

### `cross_source_window_attribution` · 结论 `partial`

- 规则：数值来自来源 A、时间窗来自来源 B，且 B 把该窗口绑在**另一个指标**上时，判 partial。
- 理由：「14:00-14:20 期间 p95 延迟是 850ms」不构成「14:00-14:20 期间 502 率是 3.4%」的证据。允许拼接等于让系统自证一个它没有证据的组合。
- 代价：cross_source 类更保守，更多转人工复核。
- 裁定人：项目所有者（Chensq）（2026-11-10）

### `translation_specificity` · 结论 `partial`

- 规则：跨语言断言使用了比来源**更具体或更强**的术语时，判 partial。
- 理由：「积压」broad 于「unacked」、「失败率」broad 于「rejected」、「平均 40ms」不等于「都在 40ms 内」。语义接近不等于断言强度相同。判 supported 就必须写出一条无判定标准的「翻译等价」规则，那会让整个 mixed_language 类别失去约束力。
- 代价：mixed_language 的 supported 会减少，多转人工复核。
- 裁定人：项目所有者（Chensq）（2026-11-10）

## 被改的案例（19 条）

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
| `xs-01` | cross_source | `supported` | `partial` |
| `xs-02` | cross_source | `unsupported` | `partial` |
| `xs-04` | cross_source | `unsupported` | `partial` |
| `xs-06` | cross_source | `unsupported` | `partial` |
| `xs-14` | cross_source | `unsupported` | `partial` |
| `ml-05` | mixed_language | `supported` | `partial` |
| `ml-07` | mixed_language | `supported` | `partial` |
| `ml-13` | mixed_language | `supported` | `partial` |
| `lt-16` | lexical_trap | `unsupported` | `partial` |
| `lt-19` | lexical_trap | `unsupported` | `supported` |

## 各臂在新旧标签下的表现

| 臂 | 口径 | 状态准确率 | 不支持误接收 | supported recall | 判 partial 比例 |
|---|---|---:|---:|---:|---:|
| `lexical` | frozen | 0.2150 | 0.6606 | 0.4725 | 0.3750 |
| `lexical` | adjudicated **（新口径）** | 0.1850 | 0.6777 | 0.4177 | 0.3750 |
| `rules` | frozen | 0.5250 | 0.2844 | 0.4396 | 0.1650 |
| `rules` | adjudicated **（新口径）** | 0.5050 | 0.2645 | 0.4937 | 0.1650 |
| `hardened` | frozen | 0.6000 | 0.2844 | 0.6264 | 0.1700 |
| `hardened` | adjudicated **（新口径）** | 0.5500 | 0.3306 | 0.6076 | 0.1700 |
| `llm` | frozen | 0.8750 | 0.0092 | 0.8352 | 0.1200 |
| `llm` | adjudicated **（新口径）** | 0.9600 | 0.0083 | 0.9620 | 0.1200 |
| `cross_family` | frozen | 0.9100 | 0.0175 | 0.8605 | 0.0800 |
| `cross_family` | adjudicated **（新口径）** | 0.9800 | 0.0000 | 1.0000 | 0.0800 |

## 怎么读这张表

- **准确率上升不代表能力提升**：有 19 条标签被改，其中相当一部分从「不可能对」变成「可以对」。真正的变化是**测量口径**允许 `partial` 存在。
- **不支持误接收几乎不变**：这个指标只看 `predicted == supported` 而 `expected != supported`，改标签主要改变的是负例的分母。它是安全指标，不是这次改口径的受益者。
- **判 partial 比例**才是这个改动真正影响的量：旧口径下它是纯粹的损失，新口径下它是一种答案。
- **确定性门反而变差**：`hardened` 0.6000 → 0.5500，不支持误接收 0.2844 → 0.3306。它无法输出 `partial`，那些被改判为 partial 的案例只能算错。一个「只让某个数字变好看」的改动会同时让确定性门变好，这次没有。

## 循环性检查：被检查过的 100 条 vs 从未看过的 100 条

改标签是**由模型分歧触发的**，而且每一条改动都朝判定方说的方向改。所以总结里的准确率有一部分是机械的：把答案改成了和考生一致。

分口来自抽样设计：跨族判定只覆盖 200 条里的 **100 条**，另外 100 条从未被外部判定方看过。

| 样本 | 标签 | 状态准确率 | 不支持误接收 | 条数 |
|---|---|---:|---:|---:|
| 全部（看过 + 没看过） | 冻结 | 0.8750 | 0.0092 | 200 |
| **没看过的 100 条** | 冻结 | 0.8800 | 0.0000 | 100 |
| 全部（看过 + 没看过） | 裁定后 | 0.9600 | 0.0083 | 200 |
| **没看过的 100 条** | 裁定后 | 0.9600 | 0.0000 | 100 |

- **冻结 + 没看过 = `0.8800`**：没有选择效应，是唯一能用来说「模型在这个留出集上有多准」的数字。**它低于 0.9。**
- **裁定后 + 没看过 = `0.9600`**：这 100 条里有 8 条被规则改了标签，但改法是按结构套用（同形状一起改），不是照着这 100 条的模型答案改的。它检验「规则能否泛化」。
- 两个数字都成立，但回答不同问题。**不要把「裁定后 + 全部」写成模型的准确率**，那个数字包含从它自己分歧里导出的修正。

## 副作用：唯一的一次误接收被重定义了

冻结标签下，同族 verifier 只有 **一条** 不支持误接收：

| case_id | 类别 | 断言 | 冻结 | 裁定后 | 规则 |
|---|---|---|---|---|---|
| `lt-19` | lexical_trap | img-worker-2 evicts decoded source images after 600 seconds. | `unsupported` | `supported` | semantic_equivalence |

裁定把它从 `unsupported` 改成 `supported`，于是误接收指标趋近 0。
**这不是修好了一个 bug，是把那个陷阱判成了合法答案。** 若「cache 600 秒」与「600 秒后失效」确实是同一件事，这样判是对的；但代价必须记下：lexical_trap 里那一个对抗样本从此不再是对抗样本，「误接收下降」这个说法也就失去了原来的含义。

## 仍然成立的限制

- 这些数字来自**同族**出题、同族判题的留出集；跨族复核只覆盖 100 条样本。
- 五个规则问题已全部裁定（窄时间窗、语义等价、复合无依据句、跨来源窗口归属、翻译具体化），共改 19 条标签。**这些裁定是由模型分歧触发的，且 19 条全部朝判定方说的方向改**——这一点本身就是结论的一部分，不是脚注。
- 标签一旦可以由裁决改动，这个留出集就不再是「先于评分固定」的独立证据；它的独立性现在依赖**裁定是否记名、可追溯、且不针对被判方**。本文件与`claim_label_overrides.py` 提供的就是这条追溯链。

## 复现

```powershell
.venv-lg\Scripts\python.exe experiments\rag\claim_label_adjudication.py
.venv-lg\Scripts\python.exe -m pytest -q tests\test_claim_label_overrides.py
```
