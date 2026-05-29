"""Lightweight validation of LLM JSON output against a JSON-schema's required keys.

This is deliberately NOT a full JSON-schema validator (we avoid the dependency).
It checks the parsed value is the right top-level type and that an object carries
the keys the schema marks `required` and non-null — so malformed or `json_repair`-ed
output fails loudly here instead of silently producing empty fields downstream
(e.g. a lesson with no equations, or a question with an empty markscheme).
"""
from __future__ import annotations

from typing import Any


class SchemaValidationError(ValueError):
    """Raised when LLM output does not satisfy the schema's required shape."""


def validate_required(obj: Any, schema: dict, *, where: str = "LLM output") -> Any:
    """Return obj unchanged if it satisfies schema's top-level type + required keys.

    Raises SchemaValidationError otherwise. Permissive by design: a schema with no
    `required` list only has its top-level type checked.
    """
    expected = schema.get("type") if isinstance(schema, dict) else None
    if expected == "object" and not isinstance(obj, dict):
        raise SchemaValidationError(
            f"{where}: expected JSON object, got {type(obj).__name__}"
        )
    if expected == "array" and not isinstance(obj, list):
        raise SchemaValidationError(
            f"{where}: expected JSON array, got {type(obj).__name__}"
        )
    if isinstance(obj, dict):
        required = schema.get("required", []) if isinstance(schema, dict) else []
        missing = [k for k in required if k not in obj or obj[k] is None]
        if missing:
            raise SchemaValidationError(
                f"{where}: missing required keys: {', '.join(missing)}"
            )
    return obj
