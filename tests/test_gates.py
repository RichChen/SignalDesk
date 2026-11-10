import importlib.util
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("check_gates", ROOT / "scripts" / "check_gates.py")
check_gates = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules["check_gates"] = check_gates
SPEC.loader.exec_module(check_gates)


def test_ledger_is_consistent():
    report = check_gates.parse(ROOT)
    assert report.problems == []


def test_ledger_has_a_default_path_mapping():
    report = check_gates.parse(ROOT)
    modules = {module for module, _ in report.mapping}
    assert "app/investigator.py" in modules
    assert "app/citation_gate.py" in modules


def test_blocked_gate_cannot_justify_a_default_path_module(tmp_path: Path):
    """A blocked gate on the default path must be rejected, not silently ignored."""

    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "app").mkdir()
    (workspace / "app" / "investigator.py").write_text("", encoding="utf-8")
    (workspace / "evidence.md").write_text("evidence", encoding="utf-8")
    (workspace / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "check_gates.py", workspace / "scripts" / "check_gates.py")
    (workspace / "GATES.md").write_text(
        "\n".join(
            [
                "# 门禁",
                "",
                "## 门禁表",
                "",
                "| ID | 能力 | 通过条件 | 状态 | 证据 | 复现 |",
                "|---|---|---|---|---|---|",
                "| G-01 | 例子 | 条件 | blocked | evidence.md | `python -m pytest -q` |",
                "",
                "## 默认路径映射",
                "",
                "| 模块 | 依赖门禁 |",
                "|---|---|",
                "| app/investigator.py | G-01 |",
            ]
        ),
        encoding="utf-8",
    )

    report = check_gates.parse(workspace)

    assert any("G-01" in problem and "blocked" in problem for problem in report.problems)


def test_missing_evidence_file_is_reported(tmp_path: Path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "GATES.md").write_text(
        "\n".join(
            [
                "# 门禁",
                "",
                "## 门禁表",
                "",
                "| ID | 能力 | 通过条件 | 状态 | 证据 | 复现 |",
                "|---|---|---|---|---|---|",
                "| G-01 | 例子 | 条件 | passed | gone.md | `python -m pytest -q` |",
                "",
                "## 默认路径映射",
                "",
                "| 模块 | 依赖门禁 |",
                "|---|---|",
                "| GATES.md | G-01 |",
            ]
        ),
        encoding="utf-8",
    )

    report = check_gates.parse(workspace)

    assert any("gone.md" in problem for problem in report.problems)


def test_undeclared_app_module_is_reported(tmp_path: Path):
    """A new app module must be declared against a gate, not silently added."""

    workspace = tmp_path / "repo"
    (workspace / "app").mkdir(parents=True)
    (workspace / "app" / "declared.py").write_text("", encoding="utf-8")
    (workspace / "app" / "sneaky.py").write_text("", encoding="utf-8")
    (workspace / "evidence.md").write_text("evidence", encoding="utf-8")
    (workspace / "GATES.md").write_text(
        "\n".join(
            [
                "# 门禁",
                "",
                "## 门禁表",
                "",
                "| ID | 能力 | 通过条件 | 状态 | 证据 | 复现 |",
                "|---|---|---|---|---|---|",
                "| G-01 | 例子 | 条件 | passed | evidence.md | `python -m pytest -q` |",
                "",
                "## 默认路径映射",
                "",
                "| 模块 | 依赖门禁 |",
                "|---|---|",
                "| app/declared.py | G-01 |",
            ]
        ),
        encoding="utf-8",
    )

    report = check_gates.parse(workspace)

    assert any("sneaky.py" in problem for problem in report.problems)
    assert not any("declared.py" in problem for problem in report.problems)
