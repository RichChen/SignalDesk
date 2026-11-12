import {
  Callout,
  Card,
  CardBody,
  CardHeader,
  Divider,
  Grid,
  H1,
  H2,
  H3,
  Pill,
  Row,
  Stack,
  Stat,
  Table,
  Text,
  useHostTheme,
} from "cursor/canvas";
import type { CanvasHostTheme } from "cursor/canvas";

const MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";

/* ------------------------------------------------------------------ */
/* 交接点                                                             */
/* ------------------------------------------------------------------ */

type Checkpoint = {
  label: string;
  at: string;
  tests: number;
  gates: number;
  commits: number;
  note: string;
};

const CHECKPOINTS: Checkpoint[] = [
  {
    label: "Codex 交接",
    at: "11-10 15:58",
    tests: 208,
    gates: 24,
    commits: 88,
    note: "Codex 侧 73 → 88 提交；引入门禁账本、connector、claim 加固、G-13 抽检流程，并写下 HANDOFF.md",
  },
  {
    label: "Cursor 会话 7d39ef76",
    at: "11-10 11:23 → 15:58",
    tests: 208,
    gates: 24,
    commits: 89,
    note: "同一时段的另一个 Cursor 会话；产出 HANDOFF.md 与 G-13 的人工判定记录",
  },
  {
    label: "本会话 9049fe08",
    at: "11-10 16:43 → 11-11 16:07",
    tests: 511,
    gates: 33,
    commits: 117,
    note: "接手后全部工作：修指标、关门禁、存储与部署、闭环最后一段、复盘与账本守卫",
  },
];

/* ------------------------------------------------------------------ */
/* 阶段一：7d39ef76 做了什么                                            */
/* ------------------------------------------------------------------ */

type Phase1Item = {
  area: string;
  commits: string;
  what: string;
  verdict: string;
};

const PHASE1: Phase1Item[] = [
  {
    area: "门禁账本",
    commits: "6 个",
    what: "把散在散文里的结论折算成 GATES.md 的 24 条门禁，写 check_gates.py 校验「默认路径模块必须引用 passed 门禁」，并接进 CI（先跑账本再跑测试）",
    verdict: "这是它最有价值的产出。它把「能不能上」变成可执行检查，而不是一段说明",
  },
  {
    area: "第三类证据",
    commits: "3 个",
    what: "Loki 日志与 GitHub deploy diff 两个只读 connector，沿用 Prometheus 的 one-operation 边界；逐条证据给出 connector / access / 内容哈希 / 链链接",
    verdict: "结构对了，但全部只到 MockTransport，真机鉴权与响应格式没测",
  },
  {
    area: "claim 判定加固",
    commits: "2 个",
    what: "给 claim-to-span 判定加单位换算、区间、作用域、极性、时间窗规则，对抗夹具上从 0.25 做到 1.00",
    verdict: "**然后自己推翻了它**：独立留出集只有 0.60、误接收 0.284，那 1.00 是夹具覆盖度",
  },
  {
    area: "G-13 抽检流程",
    commits: "4 个",
    what: "从保存的运行结果生成盲评单 + 答案键 + 判分脚本；中文阅读版；每条保留英文原文",
    verdict: "流程立得住。「中文不影响机器指标」这个判断也对",
  },
  {
    area: "外部 judge",
    commits: "5 个",
    what: "引入外部模型辅助复核，把 20 条压到冲突的几条；最后两族在 31 条上标签完全一致",
    verdict: "三跑里两次是 payload 缺输入（见下），但它**没有**拿 0.95 当通过",
  },
  {
    area: "交接文档",
    commits: "1 个",
    what: "HANDOFF.md：现状、四个已定决定、被实验否掉的八条路线、接手建议顺序",
    verdict: "交接做得比多数人好——它明确写了「哪些不要重新引入」",
  },
];

/* ------------------------------------------------------------------ */
/* 阶段二：本会话做了什么                                               */
/* ------------------------------------------------------------------ */

type Phase2Item = {
  gate: string;
  title: string;
  why: string;
  evidence: string;
};

const PHASE2: Phase2Item[] = [
  {
    gate: "—",
    title: "修根因命中指标",
    why: "旧口径把「拒答时复述根因词」记成命中，也看不出根因词本来就写在观察里",
    evidence: "同一份 248 次调用重算，held-out known 1.0000 → 0.9500；旧数字并列保留",
  },
  {
    gate: "G-13",
    title: "关门禁：人工抽检 20/20",
    why: "四项条件只剩人工复核；顺带做出 0.35 阈值是宽平台左边缘的敏感度分析",
    evidence: "A 区 0.9750、B 区 0 条应当拒答、held-out known 40/40",
  },
  {
    gate: "G-24",
    title: "跨族复核 claim 标签",
    why: "同族出题同族判，0.875 是同族上限；换家族独立读同样的证据",
    evidence: "跨族 0.9100；**9 条错误里 8 条是两族一致而标签相反** → 指向标签缺陷",
  },
  {
    gate: "G-22/23",
    title: "裁定 19 条标签 + 量化选择效应",
    why: "两族一致反对的部分必须由人裁规则，不能逐条改",
    evidence: "同族 0.8750 → 0.9600；**但未受检的 100 条冻结口径只有 0.8800**",
  },
  {
    gate: "G-13",
    title: "记忆接进诊断上下文（opt-in）",
    why: "门禁已放行但代码没接，产品吃不到已验证的能力",
    evidence: "默认关闭；证据行进哈希链，引用可归属",
  },
  {
    gate: "G-25/26",
    title: "幂等键 + 持久队列 + worker 恢复",
    why: "重复投递会开第二条事故；线程重启即丢；卡住的 run 会让事故永久无法重查",
    evidence: "真 PG 上 8 并发抢同一 key 副作用恰好 1 次；三进程演练恢复并跑完",
  },
  {
    gate: "G-27/28",
    title: "鉴权 + 租户隔离 + 三层限流",
    why: "原来任何调用方都能读所有租户数据；没有限流时密钥可被暴力尝试",
    evidence: "跨租户 404 而非 403；路由遍历测试防新增端点漏加守卫",
  },
  {
    gate: "G-29/30",
    title: "双进程演练 + 容器化",
    why: "各组件单独测过但从未装在一起跑；装配错误藏在那一层",
    evidence: "容器内完整链路通过；过程中抓到两个只在容器里出现的 bug",
  },
  {
    gate: "G-31/32",
    title: "动作执行 + 审批过期 + reward 回灌",
    why: "审批只记录意图，闭环在策略层断开；reward 写死 1.0",
    evidence: "白名单 + 双人 + 至多一次 + 必有回滚；reward 按公开公式并附依据",
  },
  {
    gate: "G-33",
    title: "复盘稿从证据链生成",
    why: "证据沉淀只服务那一次事故，没有第二个用途",
    evidence: "不调模型；每条引用本链 id；自检失败拒绝返回",
  },
  {
    gate: "—",
    title: "账本守卫",
    why: "我在这一轮五次误覆盖变更记录条目",
    evidence: "比对工作树与 HEAD，条目只增不减；守卫自身被验证会红",
  },
];

/* ------------------------------------------------------------------ */
/* 反复出现的错误形状                                                   */
/* ------------------------------------------------------------------ */

type FailurePattern = {
  shape: string;
  where: string;
  cost: string;
  guard: string;
  guardKind: "test" | "review" | "none";
};

const PATTERNS: FailurePattern[] = [
  {
    shape: "喂给判方的上下文不完整",
    where: "7d39ef76 三次：漏观察 → 0.5750；漏手册 → 0.5000；补齐 → 0.9500",
    cost: "同一类缺陷三次，每次都先报数字再自我推翻",
    guard: "测试锁死两个字段必须存在，缺一个就红",
    guardKind: "test",
  },
  {
    shape: "测量口径变更被当成能力提升",
    where: "对抗夹具 1.00（实为夹具覆盖度）；标签改完后 0.9600（含选择效应）",
    cost: "数字变好看，但衡量的是口径不是能力",
    guard: "并列报告新旧两栏；另做未受检子集的无偏对照",
    guardKind: "test",
  },
  {
    shape: "测试/工具自身的静默失效",
    where: "判分器只认 ASCII x（用 × 填的整份单子被判未勾选）；账本守卫因 gbk 解码自我 skip",
    cost: "看起来有覆盖，实际什么都没验",
    guard: "显式编码；异常一律报错而不是跳过",
    guardKind: "test",
  },
  {
    shape: "产物被当输入（自我覆盖）",
    where: "export() 覆盖了已填好的抽检单；演练产物被 git add 提交",
    cost: "人的工作被一次「只读」操作清空",
    guard: "临时路径不写正式产物；gitignore 递归匹配 + 卫生测试",
    guardKind: "test",
  },
  {
    shape: "编辑操作吞掉相邻内容",
    where: "本会话五次：用条目开头当锚点，把开头吃掉并粘连两条",
    cost: "每次都要人工发现并修复；diff 里看起来仍是正常列表",
    guard: "条目只增不减 + 不得重复 + 必须以日期开头",
    guardKind: "test",
  },
];

/* ------------------------------------------------------------------ */
/* 页面                                                               */
/* ------------------------------------------------------------------ */

function cardStyle(theme: CanvasHostTheme) {
  return { borderLeft: `2px solid ${theme.stroke.secondary}`, paddingLeft: 14 };
}

export default function HandoffHistory() {
  const theme = useHostTheme();

  return (
    <Stack gap={26} style={{ padding: "22px 24px 44px", maxWidth: 1180, margin: "0 auto" }}>
      <Stack gap={10}>
        <Row gap={8} align="center">
          <span style={{ fontSize: 10, letterSpacing: "0.1em", color: theme.text.quaternary }}>
            SIGNALDESK · 交接史
          </span>
          <Pill size="sm">2026-11-11 16:07</Pill>
        </Row>
        <H1>从 Codex 到 Cursor，一次交接的完整账</H1>
        <Text tone="secondary" style={{ maxWidth: 920 }}>
          这条链路有三段：Codex 桌面端建项目 → Cursor 会话 7d39ef76 接手并写下交接文档 →
          本会话 9049fe08 接手并继续。下面按段记账，包括做得好的、做错的、以及反复出现的错误形状。
        </Text>
      </Stack>

      <Row gap={28} wrap align="end">
        <Stat value="208 → 511" label="测试" tone="success" />
        <Stat value="24 → 33" label="门禁条目" />
        <Stat value="13 → 23" label="passed" tone="success" />
        <Stat value="88 → 117" label="提交" />
      </Row>

      <Stack gap={12}>
        <H2>三个交接点</H2>
        <Table
          headers={["节点", "时间", "测试", "门禁", "提交"]}
          rows={CHECKPOINTS.map((point) => [
            <Text key={`${point.label}-a`} size="small" weight="semibold">
              {point.label}
            </Text>,
            <Text key={`${point.label}-b`} size="small" tone="tertiary" style={{ fontFamily: MONO, fontSize: 10.5 }}>
              {point.at}
            </Text>,
            <Text key={`${point.label}-c`} size="small" tone="secondary">
              {point.tests}
            </Text>,
            <Text key={`${point.label}-d`} size="small" tone="secondary">
              {point.gates}
            </Text>,
            <Text key={`${point.label}-e`} size="small" tone="secondary">
              {point.commits}
            </Text>,
          ])}
        />
        <Text size="small" tone="tertiary">
          注：Cursor 会话 7d39ef76 与 Codex 的交接在时间上重叠（Codex 侧最后一轮在 11-10 15:58
          提交交接文档），所以第二个节点的门禁与测试数与第一个相同——它们指的是同一个仓库状态。
        </Text>
      </Stack>

      <Divider />

      <Stack gap={10}>
        <H2>第一段 · Cursor 会话 7d39ef76 做了什么</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 920 }}>
          它接手的是一个「实验做完了但结论不好看」的项目。它没有继续堆功能，而是先把判定权变成可执行检查。
        </Text>
      </Stack>

      <Stack gap={12}>
        {PHASE1.map((item) => (
          <div key={item.area} style={cardStyle(theme)}>
            <Row gap={10} align="center" wrap>
              <Text weight="semibold">{item.area}</Text>
              <Text size="small" tone="quaternary" style={{ fontFamily: MONO, fontSize: 10.5 }}>
                {item.commits}
              </Text>
            </Row>
            <Text size="small" tone="secondary" style={{ marginTop: 4, maxWidth: 960 }}>
              {item.what}
            </Text>
            <Text size="small" tone="tertiary" style={{ marginTop: 4, maxWidth: 960 }}>
              评价：{item.verdict}
            </Text>
          </div>
        ))}
      </Stack>

      <Callout tone="warning" title="它最值得学的一处判断">
        引入外部 judge 之后，两个模型家族在 31 条上标签**完全一致**，分数 0.95。它没有把这当成通过，而是写下：
        「两个 judge 共享同一输入与同一问题，一致只说明这道题在给定输入下无歧义」。
        换成更急的实现，0.95 + 跨族一致很容易被写成「已验证」。
      </Callout>

      <Divider />

      <Stack gap={10}>
        <H2>第二段 · 本会话做了什么</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 920 }}>
          按「先让已有结论变真，再推新能力」的顺序：修指标 → 关门禁 → 存储与部署 → 闭环 → 复盘。
          每一项都有门禁条目和可复跑的证据。
        </Text>
      </Stack>

      <Stack gap={10}>
        {PHASE2.map((item) => (
          <div key={item.title} style={cardStyle(theme)}>
            <Row gap={10} align="center" wrap>
              {item.gate !== "—" ? (
                <span style={{ fontFamily: MONO, fontSize: 10, color: theme.category.cyan }}>
                  {item.gate}
                </span>
              ) : null}
              <Text weight="semibold">{item.title}</Text>
            </Row>
            <Text size="small" tone="secondary" style={{ marginTop: 4, maxWidth: 960 }}>
              因为：{item.why}
            </Text>
            <Text size="small" tone="tertiary" style={{ marginTop: 4, maxWidth: 960, fontFamily: MONO, fontSize: 10.5 }}>
              {item.evidence}
            </Text>
          </div>
        ))}
      </Stack>

      <Divider />

      <Stack gap={10}>
        <H2>反复出现的错误形状</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 920 }}>
          这一节比上面两节有用。五个形状里，只有第一个来自前任，四个来自我自己。共同点：
          **每一次都不是「想错了」，而是「没人拦」**。
        </Text>
      </Stack>

      <Table
        headers={["形状", "发生在哪", "代价", "现在靠什么拦"]}
        rows={PATTERNS.map((pattern) => [
          <Stack key={`${pattern.shape}-a`} gap={2}>
            <Text size="small" weight="semibold">
              {pattern.shape}
            </Text>
            <Pill size="sm">{pattern.guardKind === "test" ? "已被测试拦" : "只靠 review"}</Pill>
          </Stack>,
          <Text key={`${pattern.shape}-b`} size="small" tone="secondary">
            {pattern.where}
          </Text>,
          <Text key={`${pattern.shape}-c`} size="small" tone="tertiary">
            {pattern.cost}
          </Text>,
          <Text key={`${pattern.shape}-d`} size="small" tone="secondary">
            {pattern.guard}
          </Text>,
        ])}
      />

      <Callout tone="warning" title="最该记住的一条">
        五个形状里没有一个是「模型能力不够」。它们全是**测量与流程**问题：喂漏输入、口径漂移、
        工具静默失效、产物被覆盖、编辑吞掉相邻内容。
        这也解释了为什么这个项目把判定权放在门禁账本而不是某个更强的评审模型手上——
        一个只能读报告的评审看不出这五类问题，一个能重跑测试的检查可以。
      </Callout>

      <Divider />

      <Stack gap={10}>
        <H2>这段工作里，什么是真的新东西</H2>
        <Grid columns={2} gap={16}>
          <Card>
            <CardHeader trailing={<Pill size="sm">结构</Pill>}>三条原本没有的约束</CardHeader>
            <CardBody>
              <Stack gap={6}>
                <Text size="small" tone="secondary">
                  1. 同一事故至多一个活跃 run —— 部分唯一索引，数据库仲裁而非进程锁
                </Text>
                <Text size="small" tone="secondary">
                  2. 批准是有窗口的陈述 —— 4 小时，TTL ≤ 0 一律不计数（fail-closed）
                </Text>
                <Text size="small" tone="secondary">
                  3. 执行必须能自述回滚 —— 写不出 undo 的动作不许跑
                </Text>
              </Stack>
            </CardBody>
          </Card>
          <Card>
            <CardHeader trailing={<Pill size="sm">实测</Pill>}>三个被推翻的判断</CardHeader>
            <CardBody>
              <Stack gap={6}>
                <Text size="small" tone="secondary">
                  1. 「记忆把根因命中拉到 1.00」——是计数 bug，撤回
                </Text>
                <Text size="small" tone="secondary">
                  2. 「去掉进程锁会更快」——实测 16.65s → 44.61s，撤回
                </Text>
                <Text size="small" tone="secondary">
                  3. 「加一条 prompt 规则能修语义等价」——落在噪声内，判定无效并回退
                </Text>
              </Stack>
            </CardBody>
          </Card>
        </Grid>
      </Stack>

      <Stack gap={8}>
        <H3>还没做到的，按严重程度</H3>
        <Text size="small" tone="secondary" style={{ maxWidth: 960 }}>
          <Text weight="semibold" as="span">1. 无真实执行器。</Text>
          批准能产生执行记录与回滚计划，但不碰任何基础设施；缺失的前置是沙箱与金丝雀，不是代码。
        </Text>
        <Text size="small" tone="secondary" style={{ maxWidth: 960 }}>
          <Text weight="semibold" as="span">2. 无 entailment 校验。</Text>
          引用门只验证「ID 存在且有效」，claim 是否被那几句支持仍未解决（独立留出集 0.60）；
          复盘稿同样只保证 id 可解析。
        </Text>
        <Text size="small" tone="secondary" style={{ maxWidth: 960 }}>
          <Text weight="semibold" as="span">3. 租户隔离是约定而非约束。</Text>
          依赖「每个端点都过卡点」加路由遍历测试，没有 RLS。
        </Text>
        <Text size="small" tone="secondary" style={{ maxWidth: 960 }}>
          <Text weight="semibold" as="span">4. reward 里没有真实恢复结果。</Text>
          没人在事后记录事故是否恢复，所以策略层学到的是「有没有人点批准」。
        </Text>
        <Text size="small" tone="secondary" style={{ maxWidth: 960 }}>
          <Text weight="semibold" as="span">5. 限流是进程内的。</Text>
          N 个 worker 时有效上限约为 N 倍，不是全局配额。
        </Text>
      </Stack>

      <Stack gap={8}>
        <H3>一句话总结</H3>
        <Text size="small" tone="secondary" style={{ maxWidth: 960 }}>
          Codex 建了一个能跑的产品形状，7d39ef76 把「能不能上」变成了可执行的门禁，
          本会话把门禁后面的路走完并交出可部署形态。
          三段共通的纪律只有一条：**任何数字必须先能复现，才能被引用**。
        </Text>
      </Stack>
    </Stack>
  );
}
