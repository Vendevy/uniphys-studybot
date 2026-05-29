"""Audit every `feynman_ref` in uniphys_topic_tree.json against the parsed
Feynman Lectures TOC, using the Claude CLI (subscription) to flag mismatches.

Writes a JSON diff (no automatic edits). Review the diff and patch the JSON
yourself, then re-run `python -m studybot.load_tree` to reload.

Usage:
    python -m scripts.audit_feynman_refs
    python -m scripts.audit_feynman_refs --batch-size 25 --model claude-haiku-4-5-20251001

The audit runs in batches (default 20 topics per CLI call) so the chapter-TOC
context is sent ONCE per batch rather than once per topic.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from studybot import feynman_toc, llm_claude_cli  # noqa: E402

TREE_PATH = REPO_ROOT / "uniphys_topic_tree.json"
OUT_PATH = REPO_ROOT / "feynman_audit.json"


def _collect_leaves(tree: dict) -> list[dict]:
    leaves: list[dict] = []

    def walk(node, module=None):
        if isinstance(node, dict):
            if "leaves" in node:
                for leaf in node["leaves"]:
                    leaves.append({
                        "id": leaf.get("id"),
                        "title": leaf.get("title"),
                        "module": leaf.get("module") or module,
                        "current_ref": leaf.get("feynman_ref"),
                    })
            for v in node.values():
                walk(v, module)
        elif isinstance(node, list):
            for v in node:
                walk(v, module)

    walk(tree)
    return leaves


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=20)
    ap.add_argument("--model", default="claude-haiku-4-5-20251001")
    ap.add_argument("--out", default=str(OUT_PATH))
    args = ap.parse_args()

    tree = json.loads(TREE_PATH.read_text())
    leaves = _collect_leaves(tree)
    print(f"Auditing {len(leaves)} leaves in batches of {args.batch_size}…")

    chapters = feynman_toc.all_chapters()
    chapter_lines = [f"{c['vol']} ch {c['ch']}: {c['title']}" for c in chapters]
    chapter_block = "\n".join(chapter_lines)

    system = (
        "You are auditing Feynman Lectures chapter references for a university physics "
        "topic tree. For each input topic, decide whether `current_ref` covers the topic. "
        "Use the chapter list below as the only source of truth.\n\n"
        "Reply with one entry per input topic with status one of:\n"
        "  - 'ok'      → ref is reasonable for the topic\n"
        "  - 'wrong'   → ref points to the wrong chapter; suggest a better one\n"
        "  - 'missing' → ref is null/empty but Feynman does cover this topic\n"
        "  - 'absent'  → Feynman doesn't cover this topic at all (leave ref null)\n\n"
        "Format for `suggested_ref` (when applicable): 'Vol N, Ch M' or 'Vol N, Ch M-K' "
        "(use Arabic numerals).\n\n"
        "Feynman Lectures chapters:\n" + chapter_block
    )

    item_schema = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "status": {"type": "string", "enum": ["ok", "wrong", "missing", "absent"]},
            "suggested_ref": {"type": ["string", "null"]},
            "reason": {"type": "string"},
        },
        "required": ["id", "status", "reason"],
    }

    results = llm_claude_cli.call_json_batch(
        system=system,
        items=leaves,
        item_schema=item_schema,
        model=args.model,
        batch_size=args.batch_size,
        item_label="topics",
    )

    # Surface only changes
    changed = [r for r in results if r.get("status") in ("wrong", "missing")]
    Path(args.out).write_text(json.dumps({"all": results, "changed": changed}, indent=2))
    print(f"\nWrote {len(results)} audit entries to {args.out}")
    print(f"  {sum(1 for r in results if r['status']=='ok')} ok")
    print(f"  {len(changed)} need attention")
    return 0


if __name__ == "__main__":
    sys.exit(main())
