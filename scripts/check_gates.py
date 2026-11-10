"""Validate the gate ledger in ``GATES.md``.

The ledger is the only promotion credential for this repository: a module may
sit on the default path only when it cites at least one ``passed`` gate whose
evidence file still exists and whose reproduction command points at a real
file.  This checker makes that rule executable so a ledger drift fails the test
suite instead of failing a later review.

Run directly::

    python scripts/check_gates.py

Exit code 0 means the ledger is consistent.  Every problem is printed with the
gate or module it belongs to.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

GATES_FILE = "GATES.md"
GATE_TABLE_HEADING = "## 门禁表"
MAPPING_HEADING = "## 默认路径映射"
NON_DEFAULT_HEADING = "## 不在默认路径"
GATE_HEADERS = ["ID", "能力", "通过条件", "状态", "证据", "复现"]
MAPPING_HEADERS = ["模块", "依赖门禁"]
VALID_STATUSES = {"passed", "blocked", "open"}
GATE_ID = re.compile(r"^G-\d{2}$")
PATH_TOKEN = re.compile(r"[\w./\\-]+\.(?:py|md|json|tsx|js)")


@dataclass
class Gate:
    id: str
    capability: str
    condition: str
    status: str
    evidence: list[str]
    repro: str


@dataclass
class Report:
    gates: list[Gate] = field(default_factory=list)
    mapping: list[tuple[str, list[str]]] = field(default_factory=list)
    non_default: list[tuple[str, list[str]]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _section(text: str, heading: str) -> list[str]:
    """Return the body lines of a ``## heading`` block."""

    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip().startswith(heading):
            start = index + 1
            break
    if start is None:
        return []
    body: list[str] = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        body.append(line)
    return body


def _table_rows(lines: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(set(cell) <= set("-: ") and cell for cell in cells):
            continue
        rows.append(cells)
    return rows


def _paths(value: str) -> list[str]:
    return PATH_TOKEN.findall(value)


def _repro_paths(command: str) -> list[str]:
    """Extract file paths that the reproduction command expects to exist."""

    return [token for token in PATH_TOKEN.findall(command) if "/" in token or "\\" in token]


def parse(root: Path) -> Report:
    report = Report()
    path = root / GATES_FILE
    if not path.exists():
        report.problems.append(f"{GATES_FILE} 缺失：账本是晋升的唯一凭证，不能没有")
        return report

    text = path.read_text(encoding="utf-8")

    gate_rows = _table_rows(_section(text, GATE_TABLE_HEADING))
    if not gate_rows:
        report.problems.append(f"{GATES_FILE} 的`{GATE_TABLE_HEADING}`里没有读到表格行")
        return report

    header, body = gate_rows[0], gate_rows[1:]
    if header[: len(GATE_HEADERS)] != GATE_HEADERS:
        report.problems.append(
            f"门禁表表头应为 {GATE_HEADERS}，实际为 {header[: len(GATE_HEADERS)]}"
        )

    seen: set[str] = set()
    for row in body:
        cells = row + [""] * (len(GATE_HEADERS) - len(row))
        gate_id, capability, condition, status, evidence, repro = cells[:6]
        if not gate_id:
            report.problems.append(f"门禁表有一行缺少 ID：{row}")
            continue
        if not GATE_ID.match(gate_id):
            report.problems.append(f"{gate_id}: ID 必须形如 G-01")
        if gate_id in seen:
            report.problems.append(f"{gate_id}: ID 重复")
        seen.add(gate_id)
        if status not in VALID_STATUSES:
            report.problems.append(
                f"{gate_id}: 状态 {status!r} 非法，只能是 {sorted(VALID_STATUSES)}"
            )
        if not capability or not condition:
            report.problems.append(f"{gate_id}: 能力和通过条件都不能为空")
        evidence_paths = _paths(evidence)
        if status == "passed" and not evidence_paths:
            report.problems.append(f"{gate_id}: passed 门禁必须给出证据文件")
        if status == "passed":
            for relative in evidence_paths:
                if not (root / relative).exists():
                    report.problems.append(f"{gate_id}: 证据文件不存在 {relative}")
            if not repro.strip():
                report.problems.append(f"{gate_id}: passed 门禁必须给出复现命令")
        for relative in _repro_paths(repro):
            if status == "open":
                continue
            if not (root / relative).exists():
                report.problems.append(
                    f"{gate_id}: 复现命令引用的 {relative} 不存在，账本已漂移"
                )
        report.gates.append(
            Gate(gate_id, capability, condition, status, evidence_paths, repro)
        )

    by_id = {gate.id: gate for gate in report.gates}

    mapping_rows = _table_rows(_section(text, MAPPING_HEADING))
    for row in mapping_rows[1:]:
        cells = row + [""] * (len(MAPPING_HEADERS) - len(row))
        module, gates = cells[0], cells[1]
        if not module:
            continue
        if not (root / module).exists():
            report.problems.append(f"映射表里的模块不存在：{module}")
        referenced = [token for token in re.findall(r"G-\d{2}", gates)]
        if not referenced:
            report.problems.append(f"{module}: 默认路径模块必须指向至少一条门禁")
        for gate_id in referenced:
            gate = by_id.get(gate_id)
            if gate is None:
                report.problems.append(f"{module}: 引用了不存在的门禁 {gate_id}")
            elif gate.status != "passed":
                report.problems.append(
                    f"{module}: 引用的 {gate_id} 状态是 {gate.status}，"
                    "默认路径只能用 passed 门禁"
                )
        report.mapping.append((module, referenced))

    for row in _table_rows(_section(text, NON_DEFAULT_HEADING))[1:]:
        if not row or not row[0]:
            continue
        report.non_default.append((row[0], re.findall(r"G-\d{2}", row[1] if len(row) > 1 else "")))

    if not report.mapping:
        report.problems.append(f"{GATES_FILE} 的`{MAPPING_HEADING}`段落为空，无法校验默认路径")

    report.problems.extend(_undeclared_modules(root, report))

    return report


def _undeclared_modules(root: Path, report: Report) -> list[str]:
    """Every ``app/*.py`` module must be declared on one of the two tables.

    This is the guard against quietly growing a new default-path behaviour: a
    new module that is neither mapped to a gate nor listed as a non-default
    capability fails the check.
    """

    package = root / "app"
    if not package.is_dir():
        return []

    declared = {Path(module).name for module, _ in report.mapping}
    for capability, _ in report.non_default:
        for token in PATH_TOKEN.findall(capability):
            declared.add(Path(token).name)

    problems: list[str] = []
    for path in sorted(package.glob("*.py")):
        if path.name == "__init__.py":
            continue
        if path.name not in declared:
            problems.append(
                f"app/{path.name} 既不在默认路径映射里、也不在非默认能力表里；"
                "新增行为必须先声明它依赖哪条门禁"
            )
    return problems


def main(root: Path | None = None) -> int:
    root = Path(root or Path(__file__).resolve().parent.parent)
    report = parse(root)
    if report.ok:
        passed = sum(1 for gate in report.gates if gate.status == "passed")
        blocked = sum(1 for gate in report.gates if gate.status == "blocked")
        opened = sum(1 for gate in report.gates if gate.status == "open")
        print(
            f"gates ok: {len(report.gates)} 条 "
            f"(passed={passed}, blocked={blocked}, open={opened}), "
            f"默认路径模块 {len(report.mapping)} 个"
        )
        return 0
    print(f"gates FAILED: {len(report.problems)} 个问题")
    for problem in report.problems:
        print(f" - {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
