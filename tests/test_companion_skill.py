"""Guards for the companion skill under skills/arangodb-tool-usage/.

The checks cover tool names only. The skill is hand-authored prose and is
deliberately not coupled to any metadata derived from the code.
"""

import re
from pathlib import Path


import mcp_arangodb_async.handlers  # noqa: F401  (populates TOOL_REGISTRY)
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

SKILL_DIR = Path(__file__).resolve().parent.parent / "skills" / "arangodb-tool-usage"
SKILL_MD = SKILL_DIR / "SKILL.md"

REMOVED_TOOLS = {
    "arango_search_tools",
    "arango_list_tools_by_category",
    "arango_switch_workflow",
    "arango_list_workflows",
    "arango_advance_workflow_stage",
    "arango_unload_tools",
    "arango_load_tools",
    "arango_get_tool_usage_stats",
}

TOKEN = re.compile(r"arango_[a-z_]+")


def _skill_files():
    return sorted(p for p in SKILL_DIR.rglob("*") if p.is_file())


def test_companion_skill_tool_names_exist():
    files = _skill_files()
    assert SKILL_MD in files
    seen = set()
    for path in files:
        seen.update(TOKEN.findall(path.read_text(encoding="utf-8")))
    removed = sorted(seen & REMOVED_TOOLS)
    assert not removed, f"skill names removed tools: {removed}"
    unknown = sorted(seen - set(TOOL_REGISTRY))
    assert not unknown, f"skill names tools missing from TOOL_REGISTRY: {unknown}"


def test_companion_skill_frontmatter():
    text = SKILL_MD.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "SKILL.md must start with YAML frontmatter"
    fields = dict(
        line.split(":", 1) for line in match.group(1).splitlines() if ":" in line
    )
    assert fields.get("name", "").strip() == "arangodb-tool-usage"
    assert fields.get("description", "").strip()
