"""Claude CLI wrapper for question generation.

Uses the local `claude` CLI (-p/--print mode) so question generation can run
through the Claude Code CLI rather than the Anthropic SDK directly.

Context discipline (subscription tokens are finite):
- `--no-session-persistence` ensures every call is a clean isolated context.
- Schemas are minified before injection.
- `MAX_PROMPT_CHARS` guards against accidental context blowup.
- `call_json_batch` amortizes system-prompt overhead across many small items.
"""
from __future__ import annotations

import json
import json_repair
import os
import re
import subprocess
from typing import Any

from .logsetup import get_logger
from .schema_check import validate_required

log = get_logger(__name__)

CLAUDE_BIN = os.path.expanduser("~/.local/bin/claude")

MAX_PROMPT_CHARS = 20000


_JSON_SYSTEM_PREFIX = (
    "CRITICAL OUTPUT FORMAT: Your response must be a single raw JSON object. "
    "Do NOT include any text, explanation, markdown, or code fences before or after it. "
    "Output ONLY the JSON object — nothing else.\n\n"
)


def _token_estimate(text: str) -> int:
    """Rough token estimate (chars/4) — good enough for logging."""
    return len(text) // 4


_BLANK_RUN = re.compile(r"\n{3,}")


def _tidy(text: str) -> str:
    """Strip trailing whitespace per-line and collapse 3+ blank lines to 2."""
    if not text:
        return text
    lines = [line.rstrip() for line in text.split("\n")]
    return _BLANK_RUN.sub("\n\n", "\n".join(lines)).strip()


def _run_claude(
    system: str,
    user_text: str,
    model: str,
    json_mode: bool = False,
    prepend_system_prefix: bool = True,
) -> str:
    """Run claude CLI in print mode and return the response text."""
    system = _tidy(system)
    user_text = _tidy(user_text)

    if json_mode and prepend_system_prefix:
        effective_system = _JSON_SYSTEM_PREFIX + system
    else:
        effective_system = system

    total_chars = len(effective_system) + len(user_text)
    if total_chars > MAX_PROMPT_CHARS:
        raise ValueError(
            f"Prompt too large: {total_chars} chars exceeds MAX_PROMPT_CHARS={MAX_PROMPT_CHARS}. "
            f"Trim the system prompt or batch differently."
        )

    output_fmt = "json" if json_mode else "text"
    cmd = [
        CLAUDE_BIN,
        "-p",
        "--output-format", output_fmt,
        "--model", model,
        "--system-prompt", effective_system,
        "--tools", "",
        "--no-session-persistence",
    ]

    # Strip ANTHROPIC_API_KEY so the CLI authenticates via OAuth (subscription)
    # rather than the API key. Without this it inherits the key from load_dotenv()
    # and bills API credits instead of the subscription.
    env = os.environ.copy()
    env.pop("ANTHROPIC_API_KEY", None)

    log.debug(
        "claude-cli: model=%s json_mode=%s sys_tok~%s user_tok~%s",
        model, json_mode, _token_estimate(effective_system), _token_estimate(user_text),
    )
    result = subprocess.run(
        cmd,
        input=user_text,
        capture_output=True,
        text=True,
        timeout=300,
        env=env,
    )
    log.debug(
        "claude-cli: exit=%s stdout_len=%s stderr_len=%s",
        result.returncode, len(result.stdout), len(result.stderr),
    )
    if result.stderr:
        log.debug("claude-cli stderr: %s", result.stderr[:300])

    if result.returncode != 0:
        raise RuntimeError(
            f"claude CLI failed (exit {result.returncode}): {result.stderr[:500]}"
        )

    if not json_mode:
        return result.stdout

    try:
        envelope = json.loads(result.stdout)
        if envelope.get("is_error"):
            raise RuntimeError(f"claude CLI error: {envelope.get('result', result.stdout[:300])}")
        return envelope.get("result", "") or result.stdout
    except json.JSONDecodeError:
        return result.stdout


def _extract_json(text: str) -> Any:
    """Pull a JSON object/array out of the CLI's text response, with repair fallback."""
    start_obj = text.find("{")
    start_arr = text.find("[")
    starts = [s for s in (start_obj, start_arr) if s != -1]
    if not starts:
        raise ValueError(f"No JSON delimiters in response: {text[:500]}")
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]"))
    if end <= start:
        raise ValueError(f"Unbalanced JSON in response: {text[:500]}")
    raw = text[start : end + 1]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        repaired = json_repair.repair_json(raw, return_objects=True)
        if repaired:
            return repaired
        raise


def call_json(
    *,
    system: str,
    user_text: str,
    schema: dict,
    model: str,
    max_tokens: int = 16000,
) -> Any:
    """Call Claude CLI with structured JSON output. Schema is minified to save tokens."""
    schema_json = json.dumps(schema, separators=(",", ":"))
    augmented_user = (
        user_text
        + "\n\nYou must respond with valid JSON matching this schema exactly:\n"
        + schema_json
        + "\n\nCRITICAL: Return ONLY the raw JSON object. "
        "Do NOT use markdown code blocks. "
        "Do NOT add explanations before or after the JSON."
    )

    text = _run_claude(system, augmented_user, model, json_mode=True)
    return validate_required(_extract_json(text), schema, where="claude-cli call_json")


def call_json_batch(
    *,
    system: str,
    items: list[dict],
    item_schema: dict,
    model: str,
    batch_size: int = 20,
    item_label: str = "items",
) -> list[Any]:
    """Run a batched structured-output call.

    Sends ONE CLI invocation per batch of items, returning a flat list of results
    in input order. The system prompt is sent once per batch instead of once per
    item, which is a big win when each item's user payload is small.

    The model is asked to respond with `{"results": [<item_schema>, ...]}`.
    """
    if not items:
        return []

    wrap_schema = {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": item_schema,
            }
        },
        "required": ["results"],
    }
    schema_json = json.dumps(wrap_schema, separators=(",", ":"))

    out: list[Any] = []
    for chunk_start in range(0, len(items), batch_size):
        chunk = items[chunk_start : chunk_start + batch_size]
        user_text = (
            f"Process the following {len(chunk)} {item_label}. "
            f"Return ONE JSON object {{\"results\": [...]}} with results in input order, "
            f"one entry per input item.\n\n"
            f"Input items (JSON array):\n"
            + json.dumps(chunk, separators=(",", ":"))
            + "\n\nResponse schema:\n"
            + schema_json
            + "\n\nCRITICAL: Return ONLY the raw JSON object."
        )
        text = _run_claude(system, user_text, model, json_mode=True)
        parsed = _extract_json(text)
        results = parsed.get("results") if isinstance(parsed, dict) else None
        if not isinstance(results, list):
            raise ValueError(
                f"Batch response missing 'results' array: {str(parsed)[:300]}"
            )
        if len(results) != len(chunk):
            print(
                f"  [WARN] batch returned {len(results)} results for {len(chunk)} inputs"
            )
        out.extend(results)
    return out


def call_text(
    *,
    system: str,
    user_text: str,
    model: str,
) -> str:
    """Call Claude CLI with free-text output."""
    return _run_claude(system, user_text, model, json_mode=False)
