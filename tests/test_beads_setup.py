"""The repo's Beads issues live on their own DoltHub board, and every session pulls them."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_beads_config_points_at_the_toolkit_board():
    config = (ROOT / ".beads" / "config.yaml").read_text()
    assert 'remote: "https://doltremoteapi.dolthub.com/chowderr/no-code-architects-toolkit"' in config
    assert 'issue-prefix: "toolkit"' in config


def test_session_start_pulls_the_issues():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    commands = [h["command"] for group in settings["hooks"]["SessionStart"] for h in group["hooks"]]
    assert any("scripts/setup-beads.mjs" in c and "--hook" in c for c in commands)
    script = (ROOT / "scripts" / "setup-beads.mjs").read_text()
    assert "chowderr/no-code-architects-toolkit" in script
    assert '"bootstrap"' in script  # never `bd init`, which commits to git


def test_pr_standards_accepts_toolkit_ids():
    workflow = (ROOT / ".github" / "workflows" / "pr-standards.yml").read_text()
    assert 'prefixes: "toolkit"' in workflow
