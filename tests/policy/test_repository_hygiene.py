"""Documentation and CI hygiene required by the shared definition of done."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_required_docs_exist():
    for relative in (
        "README.md",
        "README.de.md",
        "SECURITY.md",
        "LICENSE",
        "docs/architecture.md",
        "docs/threat-model.md",
        "docs/test-report.md",
        "docs/demo.md",
        "docs/adr/0001-network-segmentation-and-target-allowlist.md",
        "docs/adr/0002-sqlite-incident-history.md",
        "docs/runbooks/outage-drill.md",
        "docs/runbooks/backup-restore.md",
        "docs/runbooks/collector-down.md",
        ".github/workflows/ci.yml",
        ".env.example",
    ):
        assert (REPO_ROOT / relative).is_file(), relative


def test_ci_workflow_has_no_continue_on_error():
    workflow = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "continue-on-error" not in text
    assert "permissions:" in text
    jobs = workflow["jobs"]
    assert {"python", "shell", "compose", "drill"} <= set(jobs)


def test_gitignore_excludes_env_and_databases():
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".env", "*.db", "__pycache__/"):
        assert pattern in ignored


def test_readme_follows_template_sections():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for heading in (
        "Problem and audience",
        "Demo",
        "Features and scope",
        "Architecture and trade-offs",
        "Stack and versions",
        "Quick start",
        "Tests and CI",
        "Security and privacy",
        "Known limitations",
        "License",
    ):
        assert heading in readme, heading
