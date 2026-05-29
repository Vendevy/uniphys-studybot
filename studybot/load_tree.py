"""Load a topic tree from a JSON file into the database (for uniphys)."""
from __future__ import annotations

import json
from pathlib import Path

from .db import connect, upsert_subject


def _build_leaf_content(leaf: dict) -> str:
    parts = [leaf["title"]]
    if leaf.get("halliday_ch"):
        parts.append(f"HRK ch. {leaf['halliday_ch']}")
    if leaf.get("feynman_ref"):
        parts.append(f"Feynman {leaf['feynman_ref']}")
    if leaf.get("textbook_ref"):
        parts.append(f"Ref: {leaf['textbook_ref']}")
    if leaf.get("mode_default"):
        parts.append(f"Mode: {leaf['mode_default']}")
    return " | ".join(parts)


def load_tree(subject_name: str, board: str, tree_path: Path) -> int:
    tree_path = Path(tree_path)
    if not tree_path.exists():
        raise FileNotFoundError(tree_path)

    print(f"Loading topic tree from: {tree_path.name}")
    with open(tree_path) as f:
        tree = json.load(f)

    modules = tree.get("modules", [])
    if not modules:
        raise ValueError("No modules found in topic tree JSON")

    with connect() as conn:
        subject_id = upsert_subject(conn, subject_name, board, None)
        conn.execute("UPDATE subjects SET spec_file_id = ? WHERE id = ?", ("json-tree", subject_id))
        conn.execute("DELETE FROM topics WHERE subject_id = ?", (subject_id,))

        code_to_id: dict[str, int] = {}
        leaf_count = 0

        for module in modules:
            module_code = module["code"]
            module_title = module["title"]
            optional = module.get("optional", False)
            module_title_full = f"{module_code} — {module_title}"
            if optional and "(optional)" not in module_title:
                module_title_full += " (optional)"

            cur = conn.execute(
                "INSERT INTO topics(subject_id, code, title, depth, content) VALUES(?,?,?,?,?)",
                (subject_id, module_code, module_title_full, 0, ""),
            )
            module_id = cur.lastrowid
            code_to_id[module_code] = module_id

            for tg in module.get("topic_groups", []):
                tg_title = tg["title"]
                tg_code = f"{module_code}/{tg_title.lower().replace(' ', '-')}"

                cur = conn.execute(
                    "INSERT INTO topics(subject_id, code, title, parent_id, depth, content) VALUES(?,?,?,?,?,?)",
                    (subject_id, tg_code, tg_title, module_id, 1, ""),
                )
                tg_id = cur.lastrowid
                code_to_id[tg_code] = tg_id

                for leaf in tg.get("leaves", []):
                    leaf_id = leaf["id"]
                    leaf_title = leaf["title"]
                    leaf_content = _build_leaf_content(leaf)

                    cur = conn.execute(
                        "INSERT INTO topics(subject_id, code, title, parent_id, depth, content) VALUES(?,?,?,?,?,?)",
                        (subject_id, leaf_id, leaf_title, tg_id, 2, leaf_content),
                    )
                    db_id = cur.lastrowid
                    code_to_id[leaf_id] = db_id

                    conn.execute(
                        "INSERT OR IGNORE INTO mastery(topic_id) VALUES(?)",
                        (db_id,),
                    )
                    leaf_count += 1

        conn.commit()

    print(f"Done. {len(modules)} modules, {leaf_count} leaf topics ready for study.")
    return subject_id
