import {
  Button,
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
  useCanvasAction,
  useCanvasState,
  useHostTheme,
} from "cursor/canvas";
import type { CanvasHostTheme } from "cursor/canvas";

const SUCCESSOR_AGENT = "9049fe08-77f0-477b-96da-93a7014dc743";
const HANDOFF_PATH = "D:\\crq\\src\\new-project\\HANDOFF.md";

const MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";

type Status = "done" | "optin" | "exp" | "todo";

function statusMeta(status: Status, theme: CanvasHostTheme) {
  switch (status) {
    case "done":
      return { color: theme.category.green, label: "已落地" };
    case "optin":
      return { color: theme.category.cyan, label: "可选开关" };
    case "exp":
      return { color: theme.category.yellow, label: "实验验证" };
    default:
      return { color: theme.text.quaternary, label: "未开始" };
  }
}

/* ------------------------------------------------------------------ */
/* 请求生命周期图                                                       */
/* ------------------------------------------------------------------ */

type FlowNode = {
  id: string;
  title: string;
  sub: string;
  x: number;
  y: number;
  w: number;
  h: number;
  status: Status;
};

const COL_W = 250;
const COL_X = [16, 304, 592, 880];
const DIAGRAM_W = 1146;
const DIAGRAM_H = 962;
const FSM_STEPS = [
  { n: "1", name: "triage", tag: "归一化告警" },
  { n: "2", name: "telemetry", tag: "只读观测" },
  { n: "3", name: "runbook", tag: "A0-RRF 检索" },
  { n: "4", name: "synthesis", tag: "诊断 + 引用门" },
  { n: "5", name: "policy_gate", tag: "转人工审批" },
];

const NODES: FlowNode[] = [
  // 输入
  { id: "A1", title: "告警 / Webhook", sub: "POST /api/incidents，归一化 severity 与 scope", x: COL_X[0], y: 52, w: COL_W, h: 72, status: "done" },
  { id: "A2", title: "Agent trace", sub: "POST /api/traces/ingest，模型输出与工具调用", x: COL_X[0], y: 134, w: COL_W, h: 72, status: "done" },
  { id: "A3", title: "Runbook / Postmortem", sub: "app/retrieval.py，版本化运维知识库", x: COL_X[0], y: 216, w: COL_W, h: 72, status: "done" },
  { id: "A4", title: "长期记忆 B0", sub: "candidate → verified → approved → active", x: COL_X[0], y: 298, w: COL_W, h: 72, status: "done" },
  { id: "A5", title: "Prometheus 指标", sub: "opt-in JSON adapter，只读 GET，默认关闭", x: COL_X[0], y: 380, w: COL_W, h: 72, status: "optin" },
  { id: "A6", title: "Loki 日志（只读）", sub: "query_range，每 stream 聚一条证据，默认关闭", x: COL_X[0], y: 462, w: COL_W, h: 72, status: "optin" },
  { id: "A7", title: "GitHub deploy diff（只读）", sub: "compare API，token 不进证据，默认关闭", x: COL_X[0], y: 546, w: COL_W, h: 72, status: "optin" },

  // 调查
  { id: "B0", title: "归一化 + AgentOps 检测", sub: "app/agentops.py：注入 / 循环 / 越权 / 成本", x: COL_X[1], y: 52, w: COL_W, h: 64, status: "done" },
  { id: "B1", title: "InvestigationEngine · 显式 FSM", sub: "app/investigator.py", x: COL_X[1], y: 134, w: COL_W, h: 314, status: "done" },
  { id: "B2", title: "并行 specialist + typed verifier", sub: "app/multiagent.py，feature flag 后才可开", x: COL_X[1], y: 458, w: COL_W, h: 76, status: "exp" },
  { id: "B3", title: "模型 provider", sub: "mock（默认）/ DeepSeek Flash / OpenAI 兼容", x: COL_X[1], y: 544, w: COL_W, h: 72, status: "done" },
  { id: "B4", title: "存储：SQLite / Postgres", sub: "app/db_dialect.py 方言翻译；app/db_pool.py 仅池化 PG", x: COL_X[1], y: 626, w: COL_W, h: 72, status: "done" },
  { id: "B5", title: "持久队列 + 独立 worker", sub: "app/queue.py 租约/重试/恢复；app/worker.py 跨进程执行", x: COL_X[1], y: 708, w: COL_W, h: 72, status: "done" },
  { id: "B6", title: "Temporal 工作流", sub: "适配层已存在；长等待与崩溃恢复未生产化", x: COL_X[1], y: 790, w: COL_W, h: 72, status: "optin" },
  { id: "B7", title: "API 边界：鉴权 / 限流 / 幂等", sub: "app/tenancy.py · ratelimit.py · idempotency.py，默认关闭", x: COL_X[1], y: 872, w: COL_W, h: 72, status: "optin" },

  // 证据与决策
  { id: "C1", title: "证据哈希链", sub: "SHA-256(prev_hash + payload)，顺序追加", x: COL_X[2], y: 52, w: COL_W, h: 72, status: "done" },
  { id: "C2", title: "引用 / 版本门", sub: "app/citation_gate.py：未知、过期、撤销即拒绝", x: COL_X[2], y: 134, w: COL_W, h: 72, status: "done" },
  { id: "C3", title: "记忆安全门", sub: "app/memory_safety.py：冲突 / 低置信 → abstain", x: COL_X[2], y: 216, w: COL_W, h: 72, status: "done" },
  { id: "C4", title: "统一证据审查 API", sub: "逐条 provenance + 内容哈希 / 链链接校验", x: COL_X[2], y: 298, w: COL_W, h: 72, status: "done" },
  { id: "C5", title: "claim-to-span 加固门", sub: "对抗集 1.0，独立留出集 0.60；未接默认路径", x: COL_X[2], y: 380, w: COL_W, h: 72, status: "exp" },
  { id: "C6", title: "审批门", sub: "approve / reject，一个不可变人工决策", x: COL_X[2], y: 462, w: COL_W, h: 72, status: "done" },
  { id: "C7", title: "审批后动作执行（simulate）", sub: "app/action_executor.py：白名单 + 双人 + 至多一次 + 回滚记录", x: COL_X[2], y: 544, w: COL_W, h: 72, status: "optin" },
  { id: "C8", title: "Postmortem 自动生成", sub: "待补：时间线 + 证据链 → 可引用复盘稿", x: COL_X[2], y: 626, w: COL_W, h: 72, status: "todo" },
  { id: "C9", title: "评测集与可回放失败", sub: "待补：固定 incident eval set + 失败回放", x: COL_X[2], y: 708, w: COL_W, h: 72, status: "todo" },
  { id: "C10", title: "模型 verifier（opt-in）", sub: "留出集误接收 0.284 → 0.009，未进默认路径", x: COL_X[2], y: 790, w: COL_W, h: 72, status: "exp" },

  // 输出与闭环
  { id: "D1", title: "Dashboard + SSE", sub: "无依赖前端：时间线 / 证据 / 记忆审查", x: COL_X[3], y: 52, w: COL_W, h: 72, status: "done" },
  { id: "D2", title: "policy_decisions 轨迹", sub: "state / action / reward / outcome，终态闭环", x: COL_X[3], y: 134, w: COL_W, h: 72, status: "done" },
  { id: "D3", title: "离线策略评估", sub: "DPO → IQL / CQL，需要真实轨迹与倾向分", x: COL_X[3], y: 216, w: COL_W, h: 72, status: "todo" },
  { id: "D4", title: "GRPO 故障注入模拟器", sub: "待补：拓扑 × 故障类型 × 隐藏评分", x: COL_X[3], y: 298, w: COL_W, h: 72, status: "todo" },
  { id: "D5", title: "图增强记忆 C0", sub: "待补：SQLite adjacency 先做 1–2 hop", x: COL_X[3], y: 380, w: COL_W, h: 72, status: "todo" },
];

type Side = "left" | "right" | "top" | "bottom";

type FlowEdge = {
  from: string;
  to: string;
  fromSide?: Side;
  toSide?: Side;
  fromAt?: number;
  toAt?: number;
  dashed?: boolean;
  label?: string;
};

const EDGES: FlowEdge[] = [
  { from: "A1", to: "B0", toAt: 0.32 },
  { from: "A2", to: "B0", toAt: 0.72 },
  { from: "A3", to: "B1", toAt: 0.26 },
  { from: "A4", to: "B1", toAt: 0.42 },
  { from: "A5", to: "B1", toAt: 0.58 },
  { from: "A6", to: "B1", toAt: 0.72 },
  { from: "A7", to: "B1", toAt: 0.86 },
  { from: "B0", to: "B1", fromSide: "bottom", toSide: "top" },
  { from: "B1", to: "C1", fromAt: 0.2 },
  { from: "B2", to: "C5" },
  { from: "C1", to: "C2", fromSide: "bottom", toSide: "top" },
  { from: "C2", to: "C3", fromSide: "bottom", toSide: "top" },
  { from: "C3", to: "C4", fromSide: "bottom", toSide: "top" },
  { from: "C4", to: "C6", fromSide: "bottom", toSide: "top" },
  { from: "C5", to: "C2", fromSide: "left", toSide: "left", dashed: true },
  { from: "C10", to: "C2", fromSide: "bottom", toSide: "bottom", dashed: true },
  { from: "C6", to: "C7", fromSide: "bottom", toSide: "top" },
  { from: "C1", to: "D1" },
  { from: "C6", to: "D2", fromAt: 0.35, toAt: 0.6, dashed: true },
  { from: "D2", to: "D3", fromSide: "bottom", toSide: "top", dashed: true },
  { from: "D3", to: "D4", fromSide: "bottom", toSide: "top", dashed: true },
  { from: "B4", to: "B5", fromSide: "bottom", toSide: "top", dashed: true },
];

function anchorOf(node: FlowNode, side: Side, at: number, off: number) {
  const x = node.x;
  const y = node.y;
  const w = node.w;
  const h = node.h;
  if (side === "left") return { x: x - off, y: y + h * at };
  if (side === "right") return { x: x + w + off, y: y + h * at };
  if (side === "top") return { x: x + w * at, y: y - off };
  return { x: x + w * at, y: y + h + off };
}

function edgePath(sx: number, sy: number, tx: number, ty: number) {
  const dx = tx - sx;
  const dy = ty - sy;
  if (Math.abs(dx) < 1) return `M ${sx} ${sy} L ${sx} ${ty}`;
  if (Math.abs(dy) > Math.abs(dx) * 1.6) {
    const c = Math.max(16, Math.abs(dy) * 0.42);
    const dir = dy >= 0 ? 1 : -1;
    return `M ${sx} ${sy} C ${sx} ${sy + c * dir}, ${tx} ${ty - c * dir}, ${tx} ${ty}`;
  }
  const c = Math.max(18, Math.abs(dx) * 0.45);
  return `M ${sx} ${sy} C ${sx + c} ${sy}, ${tx - c} ${ty}, ${tx} ${ty}`;
}

function DiagramNode({
  node,
  theme,
  dim,
}: {
  node: FlowNode;
  theme: CanvasHostTheme;
  dim: boolean;
}) {
  const meta = statusMeta(node.status, theme);
  const isTodo = node.status === "todo";
  return (
    <div
      style={{
        position: "absolute",
        left: node.x,
        top: node.y,
        width: node.w,
        height: node.h,
        boxSizing: "border-box",
        padding: "8px 10px 6px 13px",
        display: "flex",
        flexDirection: "column",
        gap: 3,
        overflow: "hidden",
        background: isTodo ? "transparent" : theme.bg.editor,
        border: `1px ${isTodo ? "dashed" : "solid"} ${
          isTodo ? theme.stroke.tertiary : theme.stroke.secondary
        }`,
        borderRadius: theme.radius.sm,
        opacity: dim ? 0.3 : 1,
      }}
    >
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 8,
          bottom: 8,
          width: 2,
          borderRadius: 2,
          background: meta.color,
        }}
      />
      <span
        style={{
          fontSize: 12.5,
          lineHeight: "16px",
          fontWeight: 590,
          color: isTodo ? theme.text.tertiary : theme.text.primary,
        }}
      >
        {node.title}
      </span>
      <span style={{ fontSize: 10.2, lineHeight: "13.5px", color: theme.text.tertiary }}>
        {node.sub}
      </span>
      <span
        style={{
          marginTop: "auto",
          fontSize: 8.5,
          lineHeight: "10px",
          letterSpacing: "0.06em",
          color: meta.color,
        }}
      >
        {meta.label}
      </span>
    </div>
  );
}

function FsmGroup({ node, theme, dim }: { node: FlowNode; theme: CanvasHostTheme; dim: boolean }) {
  const meta = statusMeta(node.status, theme);
  return (
    <div
      style={{
        position: "absolute",
        left: node.x,
        top: node.y,
        width: node.w,
        height: node.h,
        boxSizing: "border-box",
        padding: "10px 10px 8px 12px",
        background: theme.fill.quaternary,
        border: `1px solid ${theme.stroke.primary}`,
        borderRadius: theme.radius.md,
        opacity: dim ? 0.3 : 1,
      }}
    >
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 10,
          bottom: 10,
          width: 2,
          borderRadius: 2,
          background: meta.color,
        }}
      />
      <Row gap={6} align="center">
        <span style={{ fontSize: 11.5, fontWeight: 590, color: theme.text.primary }}>
          InvestigationEngine
        </span>
        <span style={{ fontSize: 9, letterSpacing: "0.06em", color: theme.text.quaternary }}>
          EXPLICIT FSM
        </span>
      </Row>
      <div style={{ marginTop: 10 }}>
        {FSM_STEPS.map((step) => (
          <div
            key={step.n}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 7,
              height: 40,
            }}
          >
            <span
              style={{
                width: 16,
                height: 16,
                flex: "0 0 auto",
                borderRadius: 8,
                border: `1px solid ${theme.stroke.secondary}`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: 9,
                color: theme.text.tertiary,
              }}
            >
              {step.n}
            </span>
            <span style={{ fontFamily: MONO, fontSize: 10, color: theme.text.primary, width: 66 }}>
              {step.name}
            </span>
            <span style={{ fontSize: 10, color: theme.text.tertiary }}>{step.tag}</span>
          </div>
        ))}
      </div>
      <div style={{ marginTop: 8, borderTop: `1px solid ${theme.stroke.tertiary}`, paddingTop: 7 }}>
        <div style={{ fontFamily: MONO, fontSize: 9, color: theme.text.tertiary }}>
          QUEUED → RUNNING → AWAITING_APPROVAL
        </div>
        <div style={{ fontSize: 9.5, color: theme.text.quaternary, marginTop: 4 }}>
          每个 step 写一条 timeline 事件，前端用 SSE 追
        </div>
        <div style={{ fontSize: 9.5, color: theme.text.quaternary, marginTop: 2 }}>
          失败时 run 落 FAILED，并记录 error 事件
        </div>
      </div>
    </div>
  );
}

function LifecycleDiagram({
  theme,
  focus,
}: {
  theme: CanvasHostTheme;
  focus: "all" | "done" | "todo";
}) {
  const byId = new Map(NODES.map((n) => [n.id, n]));
  const lanes = ["输入", "调查", "证据与决策", "输出与闭环"];

  const isDim = (status: Status) => {
    if (focus === "all") return false;
    if (focus === "done") return status === "todo";
    return status !== "todo";
  };

  return (
    <div style={{ overflowX: "auto" }}>
      <div style={{ position: "relative", width: DIAGRAM_W, height: DIAGRAM_H }}>
        <svg
          width={DIAGRAM_W}
          height={DIAGRAM_H}
          style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
        >
          <defs>
            <marker
              id="sd-arrow"
              viewBox="0 0 8 8"
              refX="7"
              refY="4"
              markerWidth="7"
              markerHeight="7"
              orient="auto"
            >
              <path d="M 0 0 L 8 4 L 0 8 z" fill={theme.stroke.primary} />
            </marker>
            <marker
              id="sd-arrow-faint"
              viewBox="0 0 8 8"
              refX="7"
              refY="4"
              markerWidth="7"
              markerHeight="7"
              orient="auto"
            >
              <path d="M 0 0 L 8 4 L 0 8 z" fill={theme.text.quaternary} />
            </marker>
          </defs>

          {lanes.map((lane, i) => (
            <line
              key={lane}
              x1={COL_X[i]}
              y1={36}
              x2={COL_X[i] + COL_W}
              y2={36}
              stroke={theme.stroke.tertiary}
              strokeWidth={1}
            />
          ))}

          {EDGES.map((edge, i) => {
            const from = byId.get(edge.from);
            const to = byId.get(edge.to);
            if (!from || !to) return null;
            const fromSide: Side = edge.fromSide ?? "right";
            const toSide: Side = edge.toSide ?? "left";
            const stacked = fromSide === "bottom" && toSide === "top";
            const off = stacked ? 0 : 5;
            const s = anchorOf(from, fromSide, edge.fromAt ?? 0.5, off);
            const t = anchorOf(to, toSide, edge.toAt ?? 0.5, off);
            const dim =
              focus === "all"
                ? false
                : focus === "done"
                ? from.status === "todo" || to.status === "todo"
                : from.status !== "todo" && to.status !== "todo";
            const stroke = edge.dashed ? theme.text.quaternary : theme.stroke.primary;
            return (
              <g key={`${edge.from}-${edge.to}-${i}`} opacity={dim ? 0.14 : 1}>
                <path
                  d={edgePath(s.x, s.y, t.x, t.y)}
                  fill="none"
                  stroke={stroke}
                  strokeWidth={1}
                  strokeDasharray={edge.dashed ? "4 4" : undefined}
                  markerEnd={
                    stacked
                      ? undefined
                      : `url(#${edge.dashed ? "sd-arrow-faint" : "sd-arrow"})`
                  }
                />
              </g>
            );
          })}
        </svg>

        {lanes.map((lane, i) => (
          <div
            key={`label-${lane}`}
            style={{
              position: "absolute",
              left: COL_X[i],
              top: 14,
              fontSize: 9.5,
              letterSpacing: "0.09em",
              color: theme.text.quaternary,
            }}
          >
            {lane}
          </div>
        ))}

        {NODES.map((node) =>
          node.id === "B1" ? (
            <FsmGroup key={node.id} node={node} theme={theme} dim={isDim(node.status)} />
          ) : (
            <DiagramNode key={node.id} node={node} theme={theme} dim={isDim(node.status)} />
          )
        )}

        <div style={{ position: "absolute", left: 16, top: 648, width: 250 }}>
          <div style={{ fontSize: 9.5, letterSpacing: "0.09em", color: theme.text.quaternary }}>
            读图
          </div>
          <div
            style={{
              marginTop: 8,
              fontSize: 10,
              lineHeight: "16px",
              color: theme.text.tertiary,
            }}
          >
            一列是一层：输入 → 调查 → 证据 → 输出。
            <br />
            实线是现在真的在跑的调用，虚线是计划或未接入。
            <br />
            灰色 = 未开始，黄色 = 只有实验结果，青色 = 默认关闭的可选开关。
            <br />
            每个节点都能对上 GATES.md 里的一条门禁：没通过门禁的能力不会进默认路径。
          </div>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* 数据                                                                */
/* ------------------------------------------------------------------ */

type Mod = { name: string; role: string; status: Status };

const MODULE_GROUPS: { title: string; note: string; mods: Mod[] }[] = [
  {
    title: "入口与存储",
    note: "HTTP 传输、种子数据、落库",
    mods: [
      { name: "main.py", role: "19 个 API + 静态托管 + SSE", status: "done" },
      { name: "db.py", role: "8 张表、证据链、审批写入", status: "done" },
      { name: "demo.py", role: "notification-api 种子事故", status: "done" },
      { name: "config.py", role: "从 .env 读 opt-in 开关", status: "done" },
    ],
  },
  {
    title: "调查与编排",
    note: "控制平面与决策轨迹",
    mods: [
      { name: "investigator.py", role: "5 步 FSM 主链路", status: "done" },
      { name: "multiagent.py", role: "4 类 specialist + verifier", status: "exp" },
      { name: "workflow_adapter.py", role: "Temporal 适配 / 自动回退", status: "optin" },
      { name: "decision_log.py", role: "state / action / reward 落库", status: "done" },
    ],
  },
  {
    title: "检索",
    note: "先保守、可解释，再谈语义",
    mods: [
      { name: "retrieval.py", role: "A0-RRF + TF-IDF fallback + FastEmbed", status: "done" },
      { name: "citation_gate.py", role: "类型 / 版本 / 撤销校验", status: "done" },
      { name: "claim_grounding.py", role: "claim-to-span 规则门（离线）", status: "exp" },
    ],
  },
  {
    title: "记忆",
    note: "只让被批准的结论影响未来调查",
    mods: [
      { name: "memory.py", role: "B0 生命周期 + 冲突解析", status: "done" },
      { name: "memory_safety.py", role: "歧义与低置信一律 abstain", status: "done" },
      { name: "safety_replay", role: "100 例离线回放", status: "done" },
    ],
  },
  {
    title: "证据与治理",
    note: "可审计优先于聪明",
    mods: [
      { name: "evidence_review.py", role: "只读审查投影，不调模型", status: "done" },
      { name: "agentops.py", role: "注入 / 工具循环 / 越权 / 成本检测", status: "done" },
      { name: "telemetry.py", role: "只读 connector 协议 + demo adapter", status: "done" },
      { name: "telemetry_http.py", role: "Prometheus JSON，默认关闭", status: "optin" },
      { name: "model_provider.py", role: "mock / OpenAI 兼容 / DeepSeek", status: "done" },
    ],
  },
  {
    title: "前端与研究资产",
    note: "无构建步骤，随时可离线演示",
    mods: [
      { name: "frontend/*", role: "Dashboard：事故、时间线、证据、记忆审查", status: "done" },
      { name: "experiments/", role: "47 个可复跑脚本，34 份结果报告", status: "done" },
      { name: "research/", role: "论文全文 + 选型与复核报告", status: "done" },
      { name: "docs/", role: "11 篇架构决策与边界说明", status: "done" },
    ],
  },
];

const EVIDENCE_ROWS: { area: string; what: string; result: string; verdict: string }[] = [
  { area: "检索基线", what: "A0-RRF：词法 + TF-IDF 语义 + RRF 融合", result: "Recall@5 0.667 → 1.000；MRR 0.583 → 0.833；p50 ≈ 0.25 ms", verdict: "保留为默认检索" },
  { area: "真实 embedding", what: "FastEmbed BGE-small，384 维", result: "Recall@5 1.000；MRR 0.817；p50 113 ms", verdict: "仅 opt-in，用延迟换质量" },
  { area: "版本 / 噪声门", what: "70 文档 / 80 查询，含过期与 OOD 陷阱", result: "过滤后 stale / OOD 误召回 0；不过滤时误召回 1.0", verdict: "元数据门必须常开" },
  { area: "Claim 精确门", what: "100 条 claim：支持 / 部分 / 不支持 / 过期 / 未知", result: "不支持误接收 0；过期与未知拒绝 1.0", verdict: "只做离线门" },
  { area: "Claim 泛化与对抗", what: "200 + 240 条，含否定、数值、区间、双语", result: "规则版对抗集 0.25；加固门 1.00、误接收 0", verdict: "只是夹具覆盖度（见下一行）" },
  { area: "独立留出集", what: "规则冻结后新写 200 条 / 10 个新领域", result: "加固门 0.60 准确率、0.2844 不支持误接收；释义 0.05", verdict: "1.00 被否证，G-12/G-22 不放行" },
  { area: "标签裁定（19/200）", what: "跨族判定暴露 8 条争议 → 5 条规则由人裁定", result: "同族 0.875→0.960、跨族 0.910→0.980、确定性门 0.600→0.550；未看过的 100 条冻结口径仅 0.880", verdict: "全部朝判定方方向改，选择效应已量化" },
  { area: "对抗集补回（规则 A 之后）", what: "15 条独立对抗集：12 机制陷阱 + 3 真等价对照；同一 prompt 连跑 3 次", result: "陷阱 0.917 三次完全一致；对照 0.333/0.667/0.333 只翻 lx-13 → 平衡跨度 0.167", verdict: "机制层面稳定可分辨；规则 A 的模式约 1/3 才认，不可声称具备" },
  { area: "模型 verifier", what: "同一留出集 200 次 DeepSeek Flash 调用", result: "准确率 0.60 → 0.875；误接收 0.284 → 0.009；p50 1.17s；$0.0213", verdict: "opt-in，同族数据 + 0.875 < 0.9 仍 blocked" },
  { area: "记忆生命周期 B0", what: "1000 facts / 100 次更新 / 只删不覆盖", result: "事实命中 0 → 1；删除残留 0；OOD 误召回 0", verdict: "保留为权威层" },
  { area: "记忆安全门", what: "100 例离线回放：冲突 / 低置信 / tombstone", result: "决策准确率 1.0；25 个歧义冲突全部 abstain", verdict: "已接 API 与 Dashboard" },
  { area: "记忆被模型消费", what: "DeepSeek Flash，8 已知 + 2 未知事故", result: "已知根因 0 → 1；但 stale / deleted 使用 0.10；未知 abstain 0.5", verdict: "只在审查模式使用" },
  { area: "记忆 + 校准复测", what: "82 案例 × 4 臂，328 次真实调用；指标改为「断言」口径", result: "asserted 0.975（keyword 1.00）、clean 子集 0.969、非已知拒答 0.909、stale 0", verdict: "held-out known 已 40/40，人工 1/20" },
  { area: "人工抽检（20/20）", what: "项目所有者填紧凑版，A 20 条 + B 11 条", result: "A 区 1.0000 勾选；裁定 k-warehouse-sync 为 partial 后均分 0.9750；B 区 0 条应当拒答", verdict: "G-13 四项条件达成 → passed" },
  { area: "多智能体", what: "单 / 并行 specialist / 并行 + verifier，20 隐藏事故", result: "覆盖 0.667 → 1.0；unsupported 引用 0.772 → 0.663 / 0.781", verdict: "仅 feature flag，无质量增益" },
  { area: "编排对照", what: "显式 FSM vs LangGraph 1.2.20，同一 SQLite checkpoint", result: "两者恢复 1.0、重复副作用 0、trace 完整 1.0", verdict: "无赢家，FSM 当控制平面" },
  { area: "持久化", what: "stdlib journal 6 种崩溃 + Temporal 1.4.1 smoke", result: "崩溃后全部 COMPLETED、副作用 1 次；Activity 重试 2 次", verdict: "默认留在进程内" },
  { area: "有界 RSI", what: "28 条 trace，proposal → replay → promotion", result: "安全提案晋升、危险捷径回滚、改工具 schema 被拒", verdict: "只做控制面实验" },
  { area: "RL 数据合同", what: "500 轨迹 + 200 条审批终态闭环", result: "状态 / 动作 / 奖励哈希落库；重复闭环幂等", verdict: "只记录，不训练" },
  { area: "Connector 端到端", what: "Prometheus / Loki / GitHub Mock → evidence → review", result: "各 1 次请求；GitHub 7 条证据含 1 条 deploy；哈希链有效；token 未泄露", verdict: "边界可用，真机与鉴权未测" },
  { area: "CI 强制", what: "GitHub Actions + 本地等价脚本", result: "check_gates 先于 pytest；8 项结构测试锁住顺序与无 secrets", verdict: "本地已跑通，未在真实远端验证" },
];

const EVIDENCE_TONES: ("success" | "warning" | "info" | undefined)[] = [
  "success", "info", "success", "success", "warning", "warning", "warning",
  "success", "success", "warning", "warning", "warning", "warning", "info",
  "success", "success", "success", "info", "info",
];

const CHOICE_ROWS: string[][] = [
  ["自研显式 FSM", "保留为控制平面", "五步状态少、证据与哈希不变量最好维护；同契约对照下没有输给 LangGraph"],
  ["Temporal", "只做可选持久化层", "Activity 重试、signal 去重可行；缺跨进程、负载与迁移证据"],
  ["LangGraph", "保留为适配器，不当默认", "能表达 checkpoint / interrupt，但同一门禁下没有可测收益"],
  ["typed output（Pydantic）", "诊断 / 引用 / 工具参数的边界", "先把 schema 固定，避免模型输出漂移；与持久化分开"],
  ["A0-RRF", "默认检索", "固定语料上 recall 与 MRR 提升，p50 仍只有 0.25 ms"],
  ["B0 受控记忆", "权威层，写入受门控", "生命周期、删除、OOD 语义可验证；语义回忆只做候选生成"],
  ["并行 multi-agent", "仅 feature flag", "夹具上提升，真实模型隐藏集没有质量增益、延迟翻倍"],
  ["RSI / 在线 RL", "只做离线、可回滚提案", "有界回路能拒绝危险提案；没有真实轨迹就等于拟合夹具"],
  ["AutoGen / 多框架叠加", "不引入", "AutoGen 有归档与迁移风险；框架只做适配层，契约留在普通 Python"],
];

const ROADMAP: {
  horizon: string;
  note: string;
  items: { title: string; why: string; gate: string }[];
}[] = [
  {
    horizon: "下一步 · 0–1 周",
    note: "剩下的都不依赖未决问题；每一项都能独立验证",
    items: [
      {
        title: "postmortem 自动生成",
        why: "证据链与时间线已经齐了，但沉淀只服务那一次事故；复盘仍靠人写",
        gate: "从时间线 + 哈希链生成草稿，每条结论挂到具体 evidence id，人工评分",
      },
      {
        title: "审批过期 + 执行结果回灌 reward",
        why: "现在「批准了」能被执行，但策略层不知道执行结果；且一个今天批准的动作用永远有效",
        gate: "审批带 TTL；执行结果作为 outcome 写回 policy_decisions，含失败与回滚",
      },
      {
        title: "反向代理 + TLS",
        why: "容器化已就位，但没有任何东西终止 TLS，X-Forwarded-For 默认也不可信",
        gate: "代理覆盖 X-Forwarded-For 后再开 SIGNALDESK_TRUST_FORWARDED_FOR，并验限流键正确",
      },
      {
        title: "真实 operator 决策轨迹",
        why: "policy_decisions 目前只有合成夹具，没有倾向分",
        gate: "≥200 条人工复核决策，含拒绝与超时",
      },
    ],
  },
  {
    horizon: "已落地 · 2026-11-11",
    note: "存储与部署前置全部打通；每一项都有真库/真进程证据",
    items: [
      {
        title: "存储方言 + 连接池（G-06/07/09）",
        why: "原本每条语句新开连接，Postgres 并发测试要 121 秒",
        gate: "同一领域流程在两引擎结果一致；池化后 16.65 秒（7.3×）",
      },
      {
        title: "幂等键 + 单活运行（G-25）",
        why: "重复投递会开第二条事故、第二条证据链、第二个审批",
        gate: "真 Postgres 上 8 个并发连接抢同一 key，副作用恰好 1 次",
      },
      {
        title: "持久队列 + worker 恢复（G-26）",
        why: "线程重启即丢；卡在 RUNNING 的 run 会让事故永久无法重查",
        gate: "三进程演练：杀死 worker，另一进程 --recover 接手跑完",
      },
      {
        title: "鉴权 + 租户隔离（G-27）",
        why: "原来任何调用方都能读所有租户数据",
        gate: "跨租户 404 而非 403；路由遍历测试防新增端点漏加守卫",
      },
      {
        title: "三层限流（G-28）",
        why: "没有限流时密钥可被暴力尝试",
        gate: "429 + Retry-After；health 永不被限；存储有硬上限防内存 DoS",
      },
      {
        title: "双进程装配演练（G-29）",
        why: "各组件单独测过，从未装在一起跑",
        gate: "API 返回时证据 0 条 + QUEUED；独立 worker 执行完并校验哈希链",
      },
      {
        title: "容器化（G-30）",
        why: "两个只在容器里出现的 bug：DSN 被 Path 归一化导致数据库一分为二；PG 的 CREATE TABLE 并发不安全",
        gate: "compose 起 postgres+api+worker；6 进程并发初始化不崩；SIGTERM 0.7s 退出；容器内自动 recovered 1 stale run",
      },
      {
        title: "审批后动作执行（G-31）",
        why: "审批只记录意图，闭环在策略层断开",
        gate: "白名单 + 双人 + 至多一次 + 必有回滚计划；simulate 只写审计，不碰基础设施",
      },
    ],
  },
  {
    horizon: "之后 · 2–6 周",
    note: "从可部署走向可运营",
    items: [
      {
        title: "真实执行器（sandbox → canary）",
        why: "现在的执行器是模拟的，风险不在代码而在爆炸半径：需要沙箱、单动作凭据、可观察的回滚",
        gate: "先用只读动作打真实 API，再进 canary；没有沙箱不写生产",
      },
      {
        title: "Temporal 生产化",
        why: "现有适配层只有 start / pause / resume / signal",
        gate: "Activity 实现 + 24h 审批等待 + 版本迁移演练",
      },
      {
        title: "多 worker 并行（依赖锁问题定论）",
        why: "进程锁去留未决：微基准里去掉反而更慢（16.65→44.61s）",
        gate: "用含模型等待的真实负载测清楚，再决定是否移除",
      },
      {
        title: "行级安全把租户隔离变成数据库约束",
        why: "现在隔离依赖「每个端点都过卡点」，是约定 + 测试，不是约束",
        gate: "Postgres RLS，漏掉 WHERE 也读不到别人的行",
      },
      {
        title: "runbook DAG + postmortem 生成",
        why: "runbook 仍是线性文本，复盘靠人写",
        gate: "从时间线与证据链生成可引用复盘稿，人工评分",
      },
      {
        title: "multi-agent 真实复现",
        why: "目前只有确定性夹具和两组小规模 DeepSeek 隐藏集",
        gate: "hidden 质量 ≥ 5pp 且成本 ≤ 2× 才进 shadow",
      },
    ],
  },
  {
    horizon: "长期 · 需要前置证据",
    note: "没有数据就不训练，没有沙箱就不写",
    items: [
      {
        title: "审批后真实动作 + 策略引擎",
        why: "现在只记录意图，不碰基础设施",
        gate: "sandbox → canary，先只读再写，双重决定不可执行",
      },
      {
        title: "DPO → 保守离线 RL",
        why: "需要成对偏好轨迹、倾向分与长期结果",
        gate: "schema / 引用 / 拒答 / KL 回归全绿",
      },
      {
        title: "GRPO 故障注入模拟器",
        why: "环境（拓扑 × 故障类型 × 隐藏评分）还不存在",
        gate: "留出故障生成器与拓扑，防脚本化奖励作弊",
      },
      {
        title: "图增强记忆 C0",
        why: "跨事故多跳需要时间边与部署 → 指标 → 根因链",
        gate: "SQLite adjacency 上 1–2 hop 有增益，再评估图库",
      },
      {
        title: "评测集与可回放失败",
        why: "现有报告都基于小夹具，缺固定评测集与人工标注",
        gate: "固定 incident eval set + 失败回放 + 成对 bootstrap CI",
      },
    ],
  },
];

type PlanState = "closed" | "blocked-data" | "blocked-infra" | "not-started";

const PLAN_STATE_META: Record<PlanState, { label: string; tone: "success" | "warning" | "info" | "neutral" }> = {
  closed: { label: "已闭环", tone: "success" },
  "blocked-data": { label: "结论=先别上线，等真实数据", tone: "warning" },
  "blocked-infra": { label: "机制已验证，等基建", tone: "info" },
  "not-started": { label: "未开始", tone: "neutral" },
};

const PLAN_LEDGER: {
  item: string;
  planned: string;
  state: PlanState;
  evidence: string;
}[] = [
  {
    item: "1 · RAG 证据门",
    planned: "claim-to-span 判定器 + 版本/类型检查",
    state: "blocked-data",
    evidence: "对抗集 1.00 被独立留出集否证（0.60 / 误接收 0.284）；G-12 保持 blocked",
  },
  {
    item: "2 · 记忆语义实验",
    planned: "1000 facts × paraphrase / 冲突 / 删除 / OOD",
    state: "blocked-data",
    evidence: "82 案例：asserted 0.975、keyword 1.000、clean 0.969、abstain 0.909、stale 0；人工复核 1/20 判 partial",
  },
  {
    item: "3 · RL 数据合同",
    planned: "state / action / reward + 离线 bandit 对照",
    state: "blocked-data",
    evidence: "500 轨迹 + 200 条审批闭环；UCB 打不过启发式，缺真实倾向分",
  },
  {
    item: "9 · 模型 verifier 证据门",
    planned: "留出集上让模型判定 claim 是否被引用支持",
    state: "blocked-data",
    evidence: "误接收 0.284 → 0.009、准确率 0.875、$0.0213 / 200 条；同族数据、单次、<0.9",
  },
  {
    item: "4 · 多智能体 hidden 评测",
    planned: "single / specialists / +verifier，20 个隐藏事故",
    state: "closed",
    evidence: "根因命中都 1.0，unsupported 引用未降，延迟接近翻倍 → 仅留 flag",
  },
  {
    item: "5 · FSM vs LangGraph 同条件",
    planned: "同一状态、同一 SQLite checkpoint、6 个故障点",
    state: "closed",
    evidence: "恢复 1.0、重复副作用 0，两者打平 → FSM 继续当控制平面",
  },
  {
    item: "6 · Temporal 冒烟",
    planned: "固定版本 server + Activity 重试 + 审批 signal",
    state: "blocked-infra",
    evidence: "重试 2 次、重复 signal 安全；缺多 worker / 负载 / 迁移证据",
  },
  {
    item: "7 · 有界 RSI",
    planned: "真实轨迹上的 proposal → replay → promotion",
    state: "blocked-data",
    evidence: "28 条合成轨迹上能晋升/回滚/拒改 schema；真实轨迹与人工审核还没有",
  },
  {
    item: "8 · GRPO 故障注入模拟器",
    planned: "拓扑 × 故障类型 × 隐藏评分",
    state: "not-started",
    evidence: "刻意放在最后：等观测与证据数据合同稳定",
  },
];

const SESSION_BEATS = [
  { date: "11-07", text: "立项，写出第一版 SignalDesk（可跑的产品形状 demo）" },
  { date: "11-08", text: "调研选型 + 第一轮有界实验 + 接入真实 DeepSeek Flash" },
  { date: "11-09", text: "产品化：记忆安全门、证据审查、只读 connector、端到端回放" },
  { date: "11-10", text: "建门禁账本并接进 CI；补 Loki/GitHub connector、逐条 provenance、claim 加固" },
  { date: "11-10", text: "真实模型实跑：独立留出集否证 1.0；模型 verifier 误接收降到 0.009；记忆收益首次被证明" },
];

/* ------------------------------------------------------------------ */
/* 页面                                                                */
/* ------------------------------------------------------------------ */

export default function SignalDeskProjectMap() {
  const theme = useHostTheme();
  const dispatch = useCanvasAction();
  const [focus, setFocus] = useCanvasState<"all" | "done" | "todo">("flow-focus", "all");

  return (
    <Stack gap={26} style={{ padding: "22px 24px 40px", maxWidth: 1240, margin: "0 auto" }}>
      <Stack gap={10}>
        <Row gap={8} align="center">
          <span
            style={{
              fontSize: 10,
              letterSpacing: "0.1em",
              color: theme.text.quaternary,
            }}
          >
            SIGNALDESK · 项目现状与路线
          </span>
          <Pill size="sm">2026-11-10 快照</Pill>
        </Row>
        <H1>证据优先的事故响应 Copilot，做到哪儿了</H1>
        <Text tone="secondary" style={{ maxWidth: 900 }}>
          一次调查 = 4 类只读输入 → 5 步状态机 → 哈希链证据 → 引用 / 记忆 / 审查三道门 →
          人工审批 → 轨迹回流。任何写操作都停在审批门之前，审批目前只记录意图、不碰真实基础设施。
        </Text>
        <Text size="small" tone="tertiary" style={{ maxWidth: 900 }}>
          整个项目由 Codex 桌面端会话 01a1b70e 在 11-07 至 11-09 完成：先调研（research/）→
          再有界实验（experiments/）→ 最后产品化（app/ + frontend/）并写进 docs/。下面是仓库当前状态。
        </Text>
        <Card>
          <CardHeader trailing={<Pill size="sm">已交接</Pill>}>项目交接</CardHeader>
          <CardBody>
            <Stack gap={10}>
              <Text size="small" tone="secondary">
                2026-11-10 起，后续改动交由会话 `9049fe08` 负责。交接文档写明：当前状态、
                四个已定决定、被实验否掉的八条路线、以及接手后的建议顺序。
              </Text>
              <Row gap={8} wrap>
                <Button
                  variant="primary"
                  onClick={() => dispatch({ type: "openAgent", agentId: SUCCESSOR_AGENT })}
                >
                  切换到接手会话
                </Button>
                <Button
                  variant="secondary"
                  onClick={() => dispatch({ type: "openFile", path: HANDOFF_PATH })}
                >
                  打开 HANDOFF.md
                </Button>
              </Row>
              <Text size="small" tone="quaternary">
                交给下一个会话的第一件事：让它在那个会话里 @HANDOFF.md，它会读到全部上下文。
              </Text>
            </Stack>
          </CardBody>
        </Card>
      </Stack>

      <Row gap={32} align="end" wrap>
        <Stat value="465" label="测试通过" tone="success" />
        <Stat value="31" label="门禁（21 passed / 9 blocked / 1 open）" />
        <Stat value="22" label="HTTP API 端点" />
        <Stat value="113" label="Git 提交" />
      </Row>

      <Stack gap={10}>
        <H3>这 4 天发生了什么</H3>
        <Grid columns={4} gap={16}>
          {SESSION_BEATS.map((beat, index) => (
            <div key={`${beat.date}-${index}`} style={{ borderTop: `1px solid ${theme.stroke.secondary}`, paddingTop: 8 }}>
              <div style={{ fontFamily: MONO, fontSize: 10.5, color: theme.text.quaternary }}>
                {beat.date}
              </div>
              <div style={{ fontSize: 11, lineHeight: "16px", color: theme.text.secondary, marginTop: 4 }}>
                {beat.text}
              </div>
            </div>
          ))}
        </Grid>
      </Stack>

      <Stack gap={12}>
        <Row justify="space-between" align="end" wrap gap={12}>
          <Stack gap={4}>
            <H2>系统是怎么跑起来的</H2>
            <Text size="small" tone="tertiary">
              实线 = 现在能跑通；虚线 = 计划中或未接入；左侧色条 = 状态
            </Text>
          </Stack>
          <Row gap={6} align="center">
            <Pill active={focus === "all"} onClick={() => setFocus("all")}>
              全部
            </Pill>
            <Pill active={focus === "done"} onClick={() => setFocus("done")}>
              只看已落地
            </Pill>
            <Pill active={focus === "todo"} onClick={() => setFocus("todo")}>
              只看待做
            </Pill>
          </Row>
        </Row>

        <Row gap={16} wrap align="center">
          {(["done", "optin", "exp", "todo"] as Status[]).map((s) => {
            const meta = statusMeta(s, theme);
            return (
              <Row key={s} gap={6} align="center">
                <span
                  style={{
                    width: 8,
                    height: 8,
                    background: s === "todo" ? "transparent" : meta.color,
                    border: s === "todo" ? `1px dashed ${meta.color}` : undefined,
                    borderRadius: 1,
                  }}
                />
                <span style={{ fontSize: 10.5, color: theme.text.tertiary }}>{meta.label}</span>
              </Row>
            );
          })}
        </Row>

        <Card>
          <CardHeader trailing={<Pill size="sm">输入 6 · 调查 7 · 证据 9 · 输出 5</Pill>}>
            请求生命周期
          </CardHeader>
          <CardBody style={{ padding: 12 }}>
            <LifecycleDiagram theme={theme} focus={focus} />
          </CardBody>
        </Card>

        <Text size="small" tone="tertiary">
          关键不变量：证据只能追加、不能改；模型只能“提出”引用，不能把过期来源变成当前；
          审批之前不存在任何副作用；所有决策都留一条可回放的轨迹。
        </Text>
      </Stack>

      <Divider />

      <Stack gap={12}>
        <H2>模块分工</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 860 }}>
          领域契约（状态、证据、记忆、审批）都写在普通 Python 里，框架只当适配层，
          因此换数据库、换编排引擎、换模型都不会改产品语义。
        </Text>
        <Grid columns={2} gap={26}>
          {MODULE_GROUPS.map((group) => (
            <div key={group.title}>
              <H3>{group.title}</H3>
              <Text size="small" tone="tertiary">
                {group.note}
              </Text>
              <Stack gap={6} style={{ marginTop: 10 }}>
                {group.mods.map((mod) => {
                  const meta = statusMeta(mod.status, theme);
                  return (
                    <Row key={mod.name} gap={7} align="center">
                      <span
                        style={{
                          width: 6,
                          height: 6,
                          flex: "0 0 auto",
                          borderRadius: 3,
                          background: mod.status === "todo" ? "transparent" : meta.color,
                          border:
                            mod.status === "todo" ? `1px solid ${meta.color}` : undefined,
                        }}
                      />
                      <span style={{ flex: "0 0 auto", maxWidth: 200 }}>
                        <Code>{mod.name}</Code>
                      </span>
                      <span style={{ fontSize: 11, color: theme.text.tertiary }}>{mod.role}</span>
                    </Row>
                  );
                })}
              </Stack>
            </div>
          ))}
        </Grid>
      </Stack>

      <Divider />

      <Stack gap={12}>
        <H2>已经做完的部分（都有可复现证据）</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 900 }}>
          所有数字都来自 experiments/ 下的脚本，可用 `python experiments/...` 重跑；
          标“实验验证”的只证明机制成立，不代表生产质量。
        </Text>
        <Table
          headers={["方向", "做了什么", "可复现结果", "结论"]}
          rows={EVIDENCE_ROWS.map((row) => [
            <Text key={`${row.area}-a`} size="small" weight="semibold">
              {row.area}
            </Text>,
            <Text key={`${row.area}-b`} size="small" tone="secondary">
              {row.what}
            </Text>,
            <Text key={`${row.area}-c`} size="small" style={{ fontFamily: MONO, fontSize: 10.5 }}>
              {row.result}
            </Text>,
            <Text key={`${row.area}-d`} size="small" tone="tertiary">
              {row.verdict}
            </Text>,
          ])}
          rowTone={EVIDENCE_TONES}
          striped
        />
      </Stack>

      <Divider />

      <Stack gap={12}>
        <H2>原计划的 8 项实验，落地了几项</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 900 }}>
          11-08 定的“七个工作日序列”到 11-09 结束时：2 项真正闭环（多智能体、FSM 对照）、
          1 项机制验证完在等基建（Temporal）、4 项跑完但结论是“先别上线，等真实数据”、
          1 项刻意未开始（GRPO 模拟器）。11-10 补跑的真实模型实验没有改变这个结构，
          只是把“等数据”的四项里两项从猜测变成了带数字的否证。
        </Text>
        <Table
          headers={["# · 项目", "原计划", "现在到哪一步", "决定 / 阻塞点"]}
          rows={PLAN_LEDGER.map((row) => [
            <Text key={`${row.item}-a`} size="small" weight="semibold">
              {row.item}
            </Text>,
            <Text key={`${row.item}-b`} size="small" tone="secondary">
              {row.planned}
            </Text>,
            <Pill key={`${row.item}-c`} size="sm">
              {PLAN_STATE_META[row.state].label}
            </Pill>,
            <Text key={`${row.item}-d`} size="small" tone="tertiary">
              {row.evidence}
            </Text>,
          ])}
          rowTone={PLAN_LEDGER.map((row) => PLAN_STATE_META[row.state].tone)}
          striped
        />
        <Row gap={24} wrap align="end" style={{ marginTop: 4 }}>
          <Stat value="31" label="GATES.md 门禁条目" />
          <Stat value="21" label="passed：可进默认路径" tone="success" />
          <Stat value="9" label="blocked：有实验但没过线" tone="warning" />
          <Stat value="1" label="open：还没做" />
          <Text size="small" tone="tertiary" style={{ maxWidth: 520 }}>
            `scripts/check_gates.py` 由 `tests/test_gates.py` 执行，并由 CI 在 `pytest` 之前单独跑一步：
            默认路径模块引用非 passed 门禁、证据文件消失、或 app/ 下出现未声明模块，合并会被挡住。
            它已经六次挡住我新增模块（`db_dialect` / `db_pool` / `queue` / `ratelimit` / `tenancy` / `action_executor`）。
          </Text>
        </Row>
        <Callout tone="info" title="所以计划是哪一种？两层确定性">
          <Stack gap={4}>
            <Text size="small">
              <Text weight="semibold" as="span">固定的是顺序和门禁</Text>
              ：近期的 connector、provenance、Postgres、队列是纯实现，先做就是先做。
            </Text>
            <Text size="small">
              <Text weight="semibold" as="span">浮动的是结论和范围</Text>
              ：每项都带通过条件。claim 判定、记忆消费、多智能体、RSI 现在都停在“跑完了，但没通过”，
              它们不会因为写更多代码就自动上线，只会因为拿到真实数据和人工标注才可能上线。
            </Text>
            <Text size="small">
              这个判断已经过一次验证：connector + 多租户 + 鉴权确实先落地了，之后才回头处理需要数据的实验。
              顺序是「先造出真实轨迹，再拿它做实验」，不是反过来。
            </Text>
          </Stack>
        </Callout>
      </Stack>

      <Divider />

      <Stack gap={12}>
        <H2>还没做的部分：后面的计划</H2>
        <Text size="small" tone="tertiary" style={{ maxWidth: 900 }}>
          每一项都带“为什么现在还不能做”和“怎么算做完”。虚线框里是尚未存在的能力，
          也是这张图里所有灰色节点的来源。
        </Text>
        <Grid columns={3} gap={20}>
          {ROADMAP.map((group) => (
            <Stack
              key={group.horizon}
              gap={8}
              style={{ opacity: focus === "done" ? 0.35 : 1 }}
            >
              <div>
                <H3>{group.horizon}</H3>
                <Text size="small" tone="tertiary">
                  {group.note}
                </Text>
              </div>
              {group.items.map((item) => (
                <div
                  key={item.title}
                  style={{
                    border: `1px dashed ${theme.stroke.tertiary}`,
                    borderRadius: theme.radius.sm,
                    padding: "9px 10px",
                    background:
                      focus === "todo" ? theme.fill.quaternary : "transparent",
                  }}
                >
                  <div style={{ fontSize: 11.5, fontWeight: 590, color: theme.text.secondary }}>
                    {item.title}
                  </div>
                  <div style={{ fontSize: 10.5, lineHeight: "15px", color: theme.text.tertiary, marginTop: 3 }}>
                    {item.why}
                  </div>
                  <div style={{ fontSize: 10, lineHeight: "14px", color: theme.text.quaternary, marginTop: 5 }}>
                    验收门 · {item.gate}
                  </div>
                </div>
              ))}
            </Stack>
          ))}
        </Grid>
        <Callout tone="neutral" title="明确不做">
          <Text size="small">
            在线改模型权重、让 agent 自行修改权限或工具 schema、无人工审批的写操作、
            把某个框架当成唯一控制平面、一次叠加多个编排框架。这些不是“以后再说”，而是设计上的禁止项。
          </Text>
        </Callout>
      </Stack>

      <Divider />

      <Stack gap={12}>
        <H2>选型：保留了什么，否掉了什么</H2>
        <Table
          headers={["系统 / 方案", "结论", "依据（本次实验，不是宣传语）"]}
          rows={CHOICE_ROWS.map((row, i) => [
            <Text key={`c${i}-0`} size="small" weight="semibold">
              {row[0]}
            </Text>,
            <Text key={`c${i}-1`} size="small" tone="secondary">
              {row[1]}
            </Text>,
            <Text key={`c${i}-2`} size="small" tone="tertiary">
              {row[2]}
            </Text>,
          ])}
          columnAlign={["left", "left", "left"]}
        />
      </Stack>

      <Stack gap={10}>
        <H2>现在还不能声称什么</H2>
        <Callout tone="warning" title="刻意保持的边界（2026-11-11）">
          <Stack gap={4}>
            <Text size="small">· telemetry 默认是 fixture；Prometheus / Loki / GitHub 都需显式 URL + enable 才会请求，真机未校准。</Text>
            <Text size="small">· 执行器是**模拟的**：审批能产生执行记录与回滚计划，但不碰任何真实基础设施。真实执行器需要沙箱与金丝雀，不存在于本仓库。</Text>
            <Text size="small">· 鉴权与限流默认关闭。开 auth 后跨租户 404 已测，但隔离靠「每个端点都过卡点」这一约定 + 路由遍历测试，**不是**数据库约束（未做 RLS）。</Text>
            <Text size="small">· 限流存储是进程内的，N 个 worker 时有效上限约为 N 倍，不是全局配额。</Text>
            <Text size="small">· 没有终止 TLS；没有反向代理；X-Forwarded-For 默认不可信，开了必须由代理覆盖。</Text>
            <Text size="small">· 多 worker 并行的进程锁问题**未决**：微基准里去掉锁反而更慢（16.65→44.61s），那个基准测的是争用不是吞吐。</Text>
            <Text size="small">· 默认检索是词法 + TF-IDF fallback；语义检索要手动注入 provider。</Text>
            <Text size="small">· claim 判定、模型 verifier、RSI、RL 都还没进默认路径。引用门只验证「ID 存在且有效」，不验证「这句话被那几句支持」。</Text>
            <Text size="small">· 记忆默认不进诊断上下文；开了也只有低风险路径能执行——双人规则在单身份部署下永远无法满足。</Text>
            <Text size="small">· 所有真实模型数字都来自合成、英文、单一 model family 的小样本；15 条样本的跨运行波动足以盖过改动。</Text>
          </Stack>
        </Callout>
      </Stack>

      <Text size="small" tone="quaternary">
        来源：本仓库 GATES.md · app/ · experiments/SUMMARY.md · docs/ci.md · docs/memory-calibration.md，
        以及 Codex 会话 01a1b70e（2026-11-07 → 2026-11-09）。门禁、测试与 Git 状态于 2026-11-10 在本机复核；
        真实模型数字来自 152 + 200 次 DeepSeek Flash 调用，共约 $0.03。
      </Text>
    </Stack>
  );
}
