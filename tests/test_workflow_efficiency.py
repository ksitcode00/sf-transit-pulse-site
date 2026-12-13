"""Regression checks for GitHub Actions checkout efficiency, action versions, and safe data publishing."""

from __future__ import annotations

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = ROOT / ".github" / "workflows"


def load_workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS_DIR / name).read_text(encoding="utf-8"))


def all_steps(workflow: dict) -> list[dict]:
    steps: list[dict] = []
    for job in (workflow.get("jobs") or {}).values():
        steps.extend(job.get("steps") or [])
    return steps


def test_no_workflow_performs_full_history_checkout() -> None:
    for path in sorted(WORKFLOWS_DIR.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for step in all_steps(workflow):
            uses = str(step.get("uses") or "")
            if uses.startswith("actions/checkout@"):
                fetch_depth = (step.get("with") or {}).get("fetch-depth")
                assert fetch_depth != 0, f"{path.name} must not use fetch-depth: 0"


def test_workflows_do_not_pin_deprecated_action_majors() -> None:
    deprecated = ("actions/checkout@v4", "actions/setup-python@v5", "actions/upload-artifact@v4")
    for path in sorted(WORKFLOWS_DIR.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for step in all_steps(workflow):
            uses = str(step.get("uses") or "")
            assert uses not in deprecated, f"{path.name} still pins deprecated {uses}"


def test_ci_checks_live_data_module() -> None:
    workflow = load_workflow("ci.yml")
    runs = "\n".join(str(step.get("run") or "") for step in all_steps(workflow))
    assert "node --check site/live-data.js" in runs


def test_batch_data_workflows_use_shared_safe_publisher() -> None:
    for name in (
        "build-tableau-history.yml",
        "build-traffic-safety.yml",
        "build-incident-environment.yml",
        "build-tableau-construction.yml",
    ):
        workflow = load_workflow(name)
        runs = "\n".join(str(step.get("run") or "") for step in all_steps(workflow))
        assert "bash scripts/push_data_commit.sh" in runs, f"{name} must publish via scripts/push_data_commit.sh"
        assert "push_refresh_snapshot.sh" not in runs, f"{name} must not call live-only push_refresh_snapshot.sh"
