import {
  Callout,
  Card,
  CardBody,
  CardHeader,
  Code,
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
  useCanvasState,
  useHostTheme,
} from "cursor/canvas";
import type { CanvasHostTheme } from "cursor/canvas";

const MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";

type Status = "done" | "optin" | "exp" | "todo";

function statusMeta(status: Status, theme: CanvasHostTheme) {
  switch (status) {
    case "done":
      return { color: theme.category.green, label: "已落地" };
    case "optin":
      return { color: theme.category.cyan, label: "已落地 · 默认关闭" };
    case "exp":
      return { color: theme.category.yellow, label: "实验验证 · 未进默认路径" };
    default:
      return { color: theme.text.quaternary, label: "未做 · 预期作用" };
  }
}

/* ------------------------------------------------------------------ */
/* 场景                                                               */
/* ------------------------------------------------------------------ */

const SCENARIO = {
  title: "pgw-east 支付网关 502 率升高",
  detail:
    "14:00–14:20 期间，pgw-east 的 502 率从 0.1% 升到 3.4%，p95 延迟同时升到 850ms。" +
    "值班同学收到告警后从 webhook 推入系统，问系统「最可能是什么原因，能拿到哪份依据」。",
  payload: `POST /api/incidents
Idempotency-Key: alert-pgw-20261111-1408
{
  "title": "pgw-east 502 rate spike",
  "service": "payments-gw",
  "severity": "SEV2",
  "summary": "502 rate 3.4% and p95 850ms, 14:00-14:20"
}`,
};

/* ------------------------------------------------------------------ */
/* 阶段：一个人在某一刻看到什么、系统在做什么                          */
/* ------------------------------------------------------------------ */

type Stage = {
  key: string;
  n: string;
  title: string;
  when: string;
  narrative: string;
  modules: string[];
};

const STAGES: Stage[] = [
  {
    key: "s0",
    n: "0",
    title: "请求进入 API 边界",
    when: "T+0s · 人只做了一次 HTTP 调用",
    narrative:
      "这一层在业务逻辑之前。三件事按固定顺序发生：先按 IP 扣预算，再认人（拿到 tenant），再判断这次请求是不是重复投递。" +
      "任何一件不通过，请求都到不了下面任何一步 —— 也就是说，后面所有模块的安全性都建立在这一层。",
    modules: ["main", "ratelimit", "tenancy", "idempotency"],
  },
  {
    key: "s1",
    n: "1",
    title: "写 run 并入队，API 立即返回",
    when: "T+0.01s · HTTP 201 + run id，还没有任何诊断",
    narrative:
      "API 不执行调查。它只做三件事：插一条 run 行（用部分唯一索引保证同一事故只有一个活跃 run）、" +
      "插一条队列行（可被任意 worker 领取）、把事故状态改成 INVESTIGATING。" +
      "然后把 run id 返回给前端，前端开始读 SSE。",
    modules: ["db", "investigator", "queue"],
  },
  {
    key: "s2",
    n: "2",
    title: "worker 领取任务",
    when: "T+0.3s · 另一个进程，可能是另一台机器",
    narrative:
      "领取是一次 compare-and-swap：谁把 pending 改成 processing 成功，谁干活。" +
      "拿到之后写租约时间；如果这个进程挂了，租约过期后另一个 worker 能把这条 run 捞回来重跑。",
    modules: ["worker", "queue", "db_pool"],
  },
  {
    key: "s3",
    n: "3",
    title: "五步状态机 · 前两步：归一化与取证",
    when: "T+0.4s ~ T+2s · 第一次产生证据",
    narrative:
      "triage 把告警归一化成 severity + scope。telemetry 通过只读 connector 拿观测，" +
      "每条观测带 connector 名和 access=read-only 标记，然后立刻写成一条证据进哈希链。" +
      "默认离线用 demo-fixture；接真 Prometheus / Loki / GitHub 需要显式开关。",
    modules: ["investigator", "telemetry", "agentops", "telemetry_http", "telemetry_loki", "telemetry_github"],
  },
  {
    key: "s4",
    n: "4",
    title: "第三步：找手册、查记忆",
    when: "T+2s ~ T+3s",
    narrative:
      "retrieval 用 A0-RRF 在版本化知识库里找匹配的 runbook，命中就写一条证据。" +
      "同时记忆安全门对「这个服务有哪些历史经验」做一次判定：只有唯一、active、置信足够的一条才会被放行；" +
      "冲突未解就 abstain。放行的记忆默认**不会**进诊断上下文 —— 那需要额外开一个开关。",
    modules: ["retrieval", "memory", "memory_safety"],
  },
  {
    key: "s5",
    n: "5",
    title: "第四步：综合判断 + 引用门",
    when: "T+3s ~ T+5s · 这是唯一花钱的一步",
    narrative:
      "模型拿到事故、观测、runbook，产出一段诊断和一组引用 ID。引用不是它说算就算：" +
      "引用门拿一个带类型的来源目录去核对，未知 ID、过期版本、撤销来源一律拒绝，" +
      "被拒的引用不会进证据 metadata —— 前端看到的是「模型想引但没通过」。",
    modules: ["model_provider", "citation_gate", "claim_grounding"],
  },
  {
    key: "s6",
    n: "6",
    title: "第五步：转人工，不碰基础设施",
    when: "T+5s · 状态变 AWAITING_APPROVAL",
    narrative:
      "策略门生成一个风险动作并置为 PENDING。这是这个产品的核心约束：" +
      "**审批之前不存在任何副作用**。同时写一条 policy_decisions 轨迹（state / action / reward / outcome），" +
      "它是后面做离线策略评估的唯一数据来源。",
    modules: ["investigator", "decision_log", "db"],
  },
  {
    key: "s7",
    n: "7",
    title: "人看证据、做决定，然后执行",
    when: "T+3min · 人的时间尺度",
    narrative:
      "证据审查接口把每条证据的 provenance 单独投影出来：来自哪个 connector、只读还是写、" +
      "内容哈希是否匹配、和前一条的链是否接上。人点通过，这个决定被记录，" +
      "并回填到那条 policy_decision 的 outcome。" +
      "若开了 SIGNALDESK_ACTION_EXECUTION=simulate，批准还会触发一次**模拟执行**：" +
      "记录前后快照与回滚计划，但不碰基础设施。真实动作仍然没有发生。",
    modules: ["evidence_review", "action_executor", "main", "decision_log"],
  },
];

/* ------------------------------------------------------------------ */
/* 模块表                                                             */
/* ------------------------------------------------------------------ */

type Module = {
  file: string;
  name: string;
  status: Status;
  role: string;
  detail: string;
  gate?: string;
};

const MODULE_GROUPS: { stage: string; title: string; items: Module[] }[] = [
  {
    stage: "s0",
    title: "API 边界：谁在调用、调得多快、是不是重复",
    items: [
      {
        file: "app/main.py",
        name: "路由与守卫",
        status: "done",
        role: "把 HTTP 请求翻译成领域调用，并在进门处做三道判断",
        detail:
          "每个端点都声明一个 principal 依赖；含 {incident_id} 的端点必须调用 _guard_incident；写端点必须调用 _guard_write。路由遍历测试会遍历 FastAPI 的路由表逐条断言，新增端点漏加守卫会让构建失败。",
        gate: "G-27",
      },
      {
        file: "app/ratelimit.py",
        name: "三层限流",
        status: "optin",
        role: "让「一个来源打爆系统」和「有人暴力猜密钥」变贵",
        detail:
          "IP 层在路由之前（auth 关闭时也生效）；租户层在验明身份之后（所以伪造 token 换不到自己的桶）；失败层只计失败，且比另两层更严。桶存储有硬上限 + LRU，否则拿 header 刷桶就是内存攻击。",
        gate: "G-28",
      },
      {
        file: "app/tenancy.py",
        name: "租户与密钥",
        status: "optin",
        role: "回答「调用方是谁、能看谁的数据」",
        detail:
          "密钥只存 sha256 摘要，无法回显；吊销保留行以便审计；错误密钥、未知 ID、已吊销返回同一个错，不告诉攻击者哪把钥匙曾经存在。跨租户一律 404 —— 403 会确认 id 存在，本身就是泄露。",
        gate: "G-27",
      },
      {
        file: "app/idempotency.py",
        name: "幂等键",
        status: "done",
        role: "让「同一条告警送到两次」不会变成两个事故",
        detail:
          "同 key 同 body → 回放第一次的响应，一字不写；同 key 不同 body → 409（复用 key 给新内容是调用方 bug）；flight 中重复 → 409；租约过期 → 接管重跑。领取用单条 INSERT ... ON CONFLICT，由数据库裁决。",
        gate: "G-25",
      },
    ],
  },
  {
    stage: "s1",
    title: "写下来并排队：让一次请求在进程重启后仍然存在",
    items: [
      {
        file: "app/investigator.py",
        name: "调查引擎 · 五步 FSM",
        status: "done",
        role: "领域主流程：triage → telemetry → runbook → synthesis → policy_gate",
        detail:
          "显式状态机，不用框架。start() 只写 run + 入队，不执行 —— dispatch=queue 时由 worker 执行，dispatch=thread 时开一个线程执行（单进程 demo）。领域语义写在普通 Python 里，所以换数据库、换编排引擎都不改业务。",
        gate: "G-01, G-06, G-07",
      },
      {
        file: "app/queue.py",
        name: "持久队列",
        status: "done",
        role: "决定「这条 run 由谁执行」，并在执行者死掉后把活捞回来",
        detail:
          "领取是 CAS，输的那个去看下一条。租约过期后 recover_stale 重新入队，**并把 run 从 RUNNING 复位成 QUEUED** —— 否则卡住的 run 会触发单活运行守卫，让这个事故永远无法重查。失败有重试上限，超出即 dead-letter 并释放事故。",
        gate: "G-26",
      },
      {
        file: "app/db.py",
        name: "事件存储",
        status: "done",
        role: "唯一持久化层：事故、run、时间线、证据、动作、决策、队列、租户",
        detail:
          "所有 SQL 集中在这一个文件（约 30 处），业务层零 SQL。语句保持 SQLite 写法，方言层负责翻译。含两个关键约束：同一事故至多一个 QUEUED/RUNNING run（部分唯一索引）、证据只能追加。",
        gate: "G-06, G-07, G-09",
      },
      {
        file: "app/db_dialect.py",
        name: "SQL 方言",
        status: "done",
        role: "让同一份 SQL 在 SQLite 和 Postgres 上都对",
        detail:
          "? → %s、INSERT OR REPLACE → ON CONFLICT DO UPDATE（只匹配 OR REPLACE，普通 INSERT 仍会因主键冲突失败）、AUTOINCREMENT → BIGSERIAL、PRAGMA → information_schema、lastrowid → RETURNING id。翻译放在连接代理里，30 处调用点一个字都不用改。",
        gate: "G-06, G-07, G-09",
      },
      {
        file: "app/db_pool.py",
        name: "连接池",
        status: "done",
        role: "避免每条语句新开一次连接",
        detail:
          "只池化 Postgres（SQLite 是本地文件句柄，池化无收益且会丢 per-connection pragma）。用的时候抛异常就丢弃连接 —— 事务状态未知的连接是 bug 温床；connect() 失败要把名额还回去。实测 121.25s → 16.65s。",
        gate: "G-06, G-07, G-09",
      },
    ],
  },
  {
    stage: "s2",
    title: "另一个进程接手",
    items: [
      {
        file: "app/worker.py",
        name: "worker 入口",
        status: "done",
        role: "一个可以独立部署的进程：领活、执行、记录",
        detail:
          "--once 跑一条就退出（适合 cron 或容器 one-shot），默认循环。--recover 先捞历史遗留的过期租约再干活。它强制 dispatch=queue，因为它自己就是 worker，用 thread 会和自己抢活。",
        gate: "G-26",
      },
    ],
  },
  {
    stage: "s3",
    title: "取证：只读、带来源、可追溯",
    items: [
      {
        file: "app/telemetry.py",
        name: "只读 connector 契约",
        status: "done",
        role: "定义「拿观测」这一个操作，且不允许有写方法",
        detail:
          "组合多个 connector，给每条观测盖上 connector 名和 access=read-only。默认的 DemoTelemetry 也自称 connector=demo-fixture —— 早期它不写 provenance，导致默认路径上每条证据的 connector 都是 null。",
        gate: "G-08",
      },
      {
        file: "app/telemetry_http.py",
        name: "Prometheus 适配器",
        status: "optin",
        role: "从真 Prometheus 拉指标作为证据",
        detail:
          "需要显式 URL + enable，默认关闭且零网络请求。只做 GET /api/v1/query。真机的响应格式差异、鉴权、超时恢复都没有测过。",
        gate: "G-08",
      },
      {
        file: "app/telemetry_loki.py",
        name: "Loki 日志适配器",
        status: "optin",
        role: "把日志流聚成证据，避免证据爆炸",
        detail:
          "与 Prometheus 同构：只做 query_range，每个 stream 聚成一条证据。默认关闭。只有 MockTransport 验证，鉴权、租户、限流、非 200 恢复都没测。",
        gate: "G-18",
      },
      {
        file: "app/telemetry_github.py",
        name: "GitHub deploy diff",
        status: "optin",
        role: "把「这次告警前有没有发布」变成一条可验证的证据",
        detail:
          "只读 compare API，token 不会出现在证据内容里。默认关闭，需要显式 repo/base/head。这是第三类证据（变更）：指标说「坏了」，日志说「怎么坏的」，它说「谁改的」。",
        gate: "G-20",
      },
      {
        file: "app/agentops.py",
        name: "Agent 轨迹检测",
        status: "done",
        role: "把模型自己出问题（注入、循环、越权、成本）也当成一类事故",
        detail:
          "解析 OpenAI / Claude / Codex 风格的 trace，命中风险信号就开一条事故并写入证据链，最后同样停在审批门前。这是「AI 监控 AI」那条线的入口。",
        gate: "G-08",
      },
    ],
  },
  {
    stage: "s4",
    title: "知识与记忆：这次事故以前见过吗",
    items: [
      {
        file: "app/retrieval.py",
        name: "A0-RRF 检索",
        status: "done",
        role: "在版本化 runbook 里找到匹配的那一份",
        detail:
          "词法 + TF-IDF 语义 + RRF 融合。固定语料上 Recall@5 0.667→1.000、MRR 0.583→0.833，p50 约 0.25ms。真 embedding（FastEmbed）质量更好但 p50 113ms，所以只做 opt-in。",
        gate: "G-01, G-02",
      },
      {
        file: "app/memory.py",
        name: "长期记忆生命周期",
        status: "done",
        role: "管住「一条经验从候选到生效到作废」的状态迁移",
        detail:
          "candidate → verified → approved → active，另有 superseded 与 tombstone。删除不覆盖，只标墓碑。OOD 回放里删除残留 0、过期使用 0。",
        gate: "G-04",
      },
      {
        file: "app/memory_safety.py",
        name: "记忆安全门",
        status: "done",
        role: "决定「这条历史经验能不能作为诊断依据」",
        detail:
          "冲突未解、置信不足、墓碑记录一律 abstain，不猜。100 例离线回放里 25 个歧义冲突全部 abstain。它是确定性规则，不是模型 —— 所以这个判断可复现。",
        gate: "G-05",
      },
    ],
  },
  {
    stage: "s5",
    title: "诊断：模型说的话，谁来核实",
    items: [
      {
        file: "app/model_provider.py",
        name: "模型 provider",
        status: "done",
        role: "成本与不确定性的唯一来源，所以默认离线确定性",
        detail:
          "默认 DeterministicMockProvider（免费、可复现）；接真实模型走 OpenAI 兼容协议。abstain 系统提示词是 opt-in —— 它会改写每一条诊断，而「本该自信回答的事故」这一类 case 从没测过。",
        gate: "G-07",
      },
      {
        file: "app/citation_gate.py",
        name: "引用 / 版本门",
        status: "done",
        role: "拦住「模型引用了一个不存在或过期的来源」",
        detail:
          "确定性规则：拿带类型的来源目录核对，未知 ID、superseded、tombstone 一律拒绝，拒绝理由进库。它不判断「这句话是否被来源支持」—— 那是另一个东西（下面那个）。",
        gate: "G-03",
      },
      {
        file: "app/claim_grounding.py",
        name: "claim-to-span 判定",
        status: "exp",
        role: "判断「这句断言是否真的被引用的那几句支持」",
        detail:
          "对抗集上 1.0000，但独立留出集只有 0.6000、误接收 0.2844 —— 那个 1.0 是「规则读完这张夹具的失败模式后写的」，属于夹具覆盖度。所以它没有进默认路径，G-12 保持 blocked。",
        gate: "G-12, G-22",
      },
    ],
  },
  {
    stage: "s6",
    title: "停下来，等人",
    items: [
      {
        file: "app/evidence_review.py",
        name: "证据审查投影",
        status: "done",
        role: "把「这条证据凭什么可信」逐条摊开给人看",
        detail:
          "每条证据独立给出 connector / access / 内容哈希是否匹配 / 与前一条的链是否接上；坏元数据不抛异常，标出来。没有 provenance 时老实显示 fixture 而不是猜。它是只读投影，不改变任何状态。",
        gate: "G-03, G-05, G-19",
      },
      {
        file: "app/decision_log.py",
        name: "policy_decisions 轨迹",
        status: "done",
        role: "记录「当时有哪些可选动作、选了哪个、为什么」",
        detail:
          "state / candidate_actions / chosen_action / reward / outcome 五段闭环。它是后面做离线策略评估（DPO → 保守 RL）唯一的数据合同 —— 现在里面只有合成夹具，没有真实 operator 决策。",
        gate: "G-07",
      },
      {
        file: "app/multiagent.py",
        name: "并行 specialist",
        status: "exp",
        role: "把一次调查拆给多个专才模型并行做",
        detail:
          "20 个隐藏事故上根因命中都是 1.0，但 unsupported 引用没降（0.772→0.663/0.781），延迟接近翻倍。结论是「没有质量增益」，所以只留 feature flag，默认不启用。",
        gate: "G-10",
      },
      {
        file: "app/workflow_adapter.py",
        name: "工作流适配层",
        status: "optin",
        role: "把「长等待、可恢复」交给外部引擎，领域层不感知",
        detail:
          "默认进程内；Temporal 只做了冒烟（Activity 重试 2 次、重复 signal 安全）。缺多 worker、负载、版本迁移演练，所以 G-15 保持 blocked —— 冒烟通过不等于能上生产。",
        gate: "G-15",
      },
    ],
  },
  {
    stage: "s7",
    title: "闭环：批准之后真的做了什么",
    items: [
      {
        file: "app/action_executor.py",
        name: "动作执行层",
        status: "optin",
        role: "把「批准了」变成一条带前后快照与回滚计划的执行记录",
        detail:
          "四条规则：只执行白名单内的 kind（未知拒绝并列出可用项）、高风险需两个不同批准人、执行至多一次（重试回放）、每个动作必须能自述回滚。默认 off（只记意图），simulate 只写审计不碰基础设施。注意一个悬崖：auth 关闭时永远只有一个身份，所以高风险动作永远凑不到第二个批准——这是规则在生效。",
        gate: "G-31",
      },
      {
        file: "（未实现）真实执行器",
        name: "沙箱 + 金丝雀",
        status: "todo",
        role: "让执行真的改基础设施，且能观察爆炸半径",
        detail:
          "预期：sandbox → canary → 生产，写操作必须双重决定、可回滚、有审计。缺的不是代码而是前置：单动作凭据、沙箱环境、能观察影响的操作员。没有它，这个产品是一个「非常严谨的建议系统」。",
      },
      {
        file: "（未实现）postmortem 生成",
        name: "复盘稿自动生成",
        status: "todo",
        role: "把时间线 + 证据链变成一份可引用、可评审的复盘稿",
        detail:
          "预期：从已有时间线与哈希链生成草稿，每条结论必须挂到具体证据 ID，人工评分。没有它，前面所有证据的沉淀只服务这一次事故。",
      },
      {
        file: "（未实现）runbook DAG",
        name: "从线性文本到可执行流程",
        status: "todo",
        role: "让 runbook 从「读给人看的段落」变成「可校验的步骤图」",
        detail:
          "预期：节点 = 检查项，边 = 依赖，每个节点绑定所需证据类型。这样「手册里说要先确认再操作」这种话才能变成机器能拦的条件。",
      },
      {
        file: "（未实现）固定评测集",
        name: "incident eval set + 失败回放",
        status: "todo",
        role: "让「这版比上版更好」成为可验证的说法",
        detail:
          "预期：固定事故集 + 成对 bootstrap 置信区间 + 失败回放。现在所有实验都是小夹具，跨运行波动足以盖过改动（15 条样本的平衡准确率跨度 0.1667）。",
      },
    ],
  },
];

/* ------------------------------------------------------------------ */
/* 页面                                                               */
/* ------------------------------------------------------------------ */

export default function OneIncidentWalkthrough() {
  const theme = useHostTheme();
  const [focus, setFocus] = useCanvasState<Status | "all">("walk-focus", "all");

  const visible = (status: Status) => focus === "all" || focus === status;

  return (
    <Stack gap={28} style={{ padding: "22px 24px 44px", maxWidth: 1180, margin: "0 auto" }}>
      <Stack gap={10}>
        <Row gap={8} align="center">
          <span style={{ fontSize: 10, letterSpacing: "0.1em", color: theme.text.quaternary }}>
            SIGNALDESK · 一次完整流程
          </span>
          <Pill size="sm">2026-11-11 快照</Pill>
        </Row>
        <H1>{SCENARIO.title}</H1>
        <Text tone="secondary" style={{ maxWidth: 900 }}>
          {SCENARIO.detail}
        </Text>
        <Text size="small" tone="tertiary" style={{ maxWidth: 900 }}>
          下面这张图跟着这一条告警走完全程。每一站标出「人在这一刻看到什么」和「哪些模块在干活」，
          再往下是每个模块的作用：已落地的写它现在的职责，没做的写它被设计来解决什么。
        </Text>
      </Stack>

      <Row gap={8} wrap>
        {(["all", "done", "optin", "exp", "todo"] as (Status | "all")[]).map((item) => (
          <Pill key={item} active={focus === item} onClick={() => setFocus(item)}>
            {item === "all" ? "全部模块" : statusMeta(item as Status, theme).label}
          </Pill>
        ))}
      </Row>

      <Card>
        <CardHeader trailing={<Pill size="sm">{SCENARIO.payload.split("\n")[0]}</Pill>}>
          人只做了一次调用
        </CardHeader>
        <CardBody>
          <div
            style={{
              fontFamily: MONO,
              fontSize: 11,
              lineHeight: "17px",
              whiteSpace: "pre-wrap",
              background: theme.bg.editor,
              color: theme.text.secondary,
              padding: "10px 12px",
              borderRadius: theme.radius.sm,
            }}
          >
            {SCENARIO.payload}
          </div>
          <Text size="small" tone="tertiary" style={{ marginTop: 8 }}>
            注意这个请求里没有任何「调查」字段。调查是后端决定要做的事，由 run 承载，不是请求的属性。
          </Text>
        </CardBody>
      </Card>

      <Stack gap={14}>
        <H2>这条告警走过的八站</H2>
        <Row gap={24} wrap align="end">
          <Stat value="8" label="阶段" />
          <Stat value="5" label="FSM 步骤" />
          <Stat value="≈5s" label="机器耗时" tone="success" />
          <Stat value="无" label="审批前副作用" tone="success" />
          <Stat value="31" label="相关门禁条目" />
        </Row>

        {STAGES.map((stage) => (
          <div
            key={stage.key}
            style={{
              borderLeft: `2px solid ${theme.stroke.secondary}`,
              paddingLeft: 16,
              paddingTop: 2,
              paddingBottom: 2,
            }}
          >
            <Row gap={10} align="center" wrap>
              <span
                style={{
                  fontFamily: MONO,
                  fontSize: 11,
                  color: theme.category.cyan,
                  minWidth: 16,
                }}
              >
                {stage.n}
              </span>
              <Text weight="semibold">{stage.title}</Text>
              <Text size="small" tone="quaternary" style={{ fontFamily: MONO, fontSize: 10.5 }}>
                {stage.when}
              </Text>
            </Row>
            <Text size="small" tone="secondary" style={{ marginTop: 6, maxWidth: 940 }}>
              {stage.narrative}
            </Text>
            <Row gap={6} wrap style={{ marginTop: 8 }}>
              {stage.modules.map((file) => {
                const entry = MODULE_GROUPS.flatMap((group) => group.items).find(
                  (item) => item.file === `app/${file}.py`,
                );
                const meta = statusMeta(entry?.status ?? "todo", theme);
                return (
                  <span
                    key={file}
                    style={{
                      fontFamily: MONO,
                      fontSize: 10,
                      padding: "2px 6px",
                      borderRadius: 3,
                      color: entry ? theme.text.secondary : theme.text.quaternary,
                      background: theme.bg.editor,
                      borderLeft: `2px solid ${meta.color}`,
                    }}
                  >
                    {file}.py
                  </span>
                );
              })}
            </Row>
          </div>
        ))}
      </Stack>

      <Divider />

      <Stack gap={8}>
        <H2>每个模块到底在做什么</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 900 }}>
          按「在哪一站出场」分组。「作用」是它在系统里的职责，一句话；下面是它具体做了什么、以及我知道的边界。
        </Text>
      </Stack>

      {MODULE_GROUPS.map((group) => {
        const items = group.items.filter((item) => visible(item.status));
        if (items.length === 0) return null;
        const stage = STAGES.find((entry) => entry.key === group.stage);
        return (
          <Stack key={group.stage} gap={10}>
            <Row gap={10} align="center" wrap>
              <span style={{ fontFamily: MONO, fontSize: 11, color: theme.category.cyan }}>
                {stage?.n}
              </span>
              <H3>{group.title}</H3>
            </Row>
            {items.map((item) => {
              const meta = statusMeta(item.status, theme);
              return (
                <div
                  key={item.file + item.name}
                  style={{
                    borderLeft: `2px solid ${meta.color}`,
                    paddingLeft: 14,
                    paddingTop: 6,
                    paddingBottom: 6,
                  }}
                >
                  <Row gap={10} align="center" wrap>
                    <Text size="small" weight="semibold" style={{ fontFamily: MONO }}>
                      {item.file}
                    </Text>
                    <Text size="small" tone="tertiary">
                      {item.name}
                    </Text>
                    <span style={{ fontSize: 10, color: meta.color }}>{meta.label}</span>
                    {item.gate ? (
                      <span
                        style={{
                          fontFamily: MONO,
                          fontSize: 9.5,
                          color: theme.text.quaternary,
                        }}
                      >
                        {item.gate}
                      </span>
                    ) : null}
                  </Row>
                  <Text style={{ marginTop: 4 }}>{item.role}</Text>
                  <Text size="small" tone="secondary" style={{ marginTop: 4, maxWidth: 960 }}>
                    {item.detail}
                  </Text>
                </div>
              );
            })}
          </Stack>
        );
      })}

      <Divider />

      <Stack gap={10}>
        <H2>这一趟里，什么没有发生</H2>
        <Table
          headers={["没有发生的事", "靠什么保证", "如果失效会怎样"]}
          rows={[
            [
              <Text key="a0" size="small" weight="semibold">没有第二个事故</Text>,
              <Text key="a1" size="small" tone="secondary">幂等键 + 数据库唯一约束</Text>,
              <Text key="a2" size="small" tone="tertiary">
                同一条告警在值班面板上出现两次，人以为是两起故障
              </Text>,
            ],
            [
              <Text key="b0" size="small" weight="semibold">没有第二个 worker 抢同一条 run</Text>,
              <Text key="b1" size="small" tone="secondary">领取是 CAS</Text>,
              <Text key="b2" size="small" tone="tertiary">
                两条证据链交叉追加到同一个事故，哈希链再也解释不清
              </Text>,
            ],
            [
              <Text key="c0" size="small" weight="semibold">没有读别人的数据</Text>,
              <Text key="c1" size="small" tone="secondary">资源边界一次授权，跨租户 404</Text>,
              <Text key="c2" size="small" tone="tertiary">
                一个租户看到另一个租户的事故摘要与证据原文
              </Text>,
            ],
            [
              <Text key="d0" size="small" weight="semibold">没有改任何基础设施</Text>,
              <Text key="d1" size="small" tone="secondary">
                审批门之前无副作用；执行器是模拟的，且只认白名单
              </Text>,
              <Text key="d2" size="small" tone="tertiary">
                模型自己重启了一个生产服务，而没人批准过
              </Text>,
            ],
            [
              <Text key="g0" size="small" weight="semibold">没有一个人批准高风险动作</Text>,
              <Text key="g1" size="small" tone="secondary">
                审批按 (action, approver) 存行，同一凭证两次算一次
              </Text>,
              <Text key="g2" size="small" tone="tertiary">
                双人规则退化成一个人点两下，规则看起来存在但拦不住任何人
              </Text>,
            ],
            [
              <Text key="h0" size="small" weight="semibold">没有执行两次</Text>,
              <Text key="h1" size="small" tone="secondary">
                执行行以 action_id 为主键，跑之前先插入
              </Text>,
              <Text key="h2" size="small" tone="tertiary">
                重试变成第二次副作用，而审计里只看到一条「已执行」
              </Text>,
            ],
            [
              <Text key="e0" size="small" weight="semibold">没有引用一个不存在的来源</Text>,
              <Text key="e1" size="small" tone="secondary">引用门拿类型化目录核对</Text>,
              <Text key="e2" size="small" tone="tertiary">
                诊断挂着一份查不到的 runbook，读者无法核实，也无法反驳
              </Text>,
            ],
            [
              <Text key="f0" size="small" weight="semibold">没有悄悄用上过期经验</Text>,
              <Text key="f1" size="small" tone="secondary">记忆安全门 abstain + 墓碑</Text>,
              <Text key="f2" size="small" tone="tertiary">
                一条已作废的运维建议被当成现行事实，而且看起来有出处
              </Text>,
            ],
          ]}
        />
      </Stack>

      <Callout tone="warning" title="这一趟最容易被忽略的一处">
        第 5 步的引用门只检查「这个 ID 存在且状态有效」，**不检查「这句话是否被那几句支持」**。
        后者是 claim-to-span 判定的职责，而它还没通过（独立留出集 0.60，误接收 0.2844）。
        所以现在这张证据卡片能告诉你「这段诊断引用的东西真实存在」，但不能告诉你「这段诊断说得对」。
        这两件事在界面上长得几乎一样，但可信度差一个门禁。
      </Callout>

      <Callout tone="warning" title="第 7 步也有一个类似的错觉">
        批准之后出现一条 `EXECUTED` 记录，带着 before/after 和回滚计划，看上去像「系统真的动了生产」。
        **它没有。** 执行器是 `SimulatedExecutor`，`detail` 字段写着 "no infrastructure was contacted"。
        这一层关掉的是**结构性**缺口（批准能产生结果、结果可追溯、可撤销），不是**能力**缺口（真的会修故障）。
        把这两者混淆，是这一整类系统最容易犯的错。
      </Callout>

      <Stack gap={8}>
        <H3>读这张图的正确方式</H3>
        <Text size="small" tone="secondary" style={{ maxWidth: 940 }}>
          绿色的模块有门禁证据，可以当作「已经这样工作」；青色的是同一份代码但默认关闭，
          能工作但没人保证在你这个部署里被打开；黄色的是实验过、结论是「先别用」。
          灰色的是设计意图 —— 它们描述的是系统打算怎么解决这个问题，不是现在解决了。
        </Text>
      </Stack>
    </Stack>
  );
}

