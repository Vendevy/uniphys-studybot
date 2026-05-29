"""Deterministic symbolic answer checking via SymPy.

Used in two places:
  * the Derivation Trainer, to check an individual algebraic step, and
  * answer grading, to verify a student's final expression against the
    markscheme's canonical answer independently of the LLM.

Design principle: **never crash, never block grading.** If either side can't be
parsed, `equivalent()` returns None and the caller falls back to the LLM's
reasoning grade. Input may be plain ASCII math (`1/2 m v^2`, `v=u+a*t`) or light
LaTeX (`\\frac{1}{2}mv^2`, `v_0`); exotic LaTeX simply yields None.
"""
from __future__ import annotations

import random
import re
from typing import Optional

try:
    import sympy
    from sympy.parsing.sympy_parser import (
        convert_xor,
        implicit_multiplication_application,
        parse_expr as _sympy_parse,
        standard_transformations,
    )

    _TRANSFORMS = standard_transformations + (
        convert_xor,                          # ^ means exponent
        implicit_multiplication_application,  # "2m", "a t", "mv" -> products
    )
    SYMPY_AVAILABLE = True
except Exception:  # pragma: no cover - sympy is a declared dependency
    SYMPY_AVAILABLE = False


# Greek / common LaTeX command names mapped to plain identifiers SymPy accepts.
_GREEK = [
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota",
    "kappa", "lambda", "mu", "nu", "xi", "pi", "rho", "sigma", "tau", "phi", "chi",
    "psi", "omega", "Gamma", "Delta", "Theta", "Lambda", "Sigma", "Phi", "Psi", "Omega",
]

# Names that are legitimate in a math expression and must not trip the prose guard.
_MATH_WORDS = {g.lower() for g in _GREEK} | {
    "sqrt", "exp", "ln", "log", "sin", "cos", "tan", "cot", "sec", "csc",
    "sinh", "cosh", "tanh", "abs", "min", "max", "inf",
}


def _looks_like_prose(raw: str) -> bool:
    """Heuristic: does this read as a sentence rather than a formula?

    Implicit-multiplication parsing would happily turn "the speed increases" into a
    product of single-letter symbols, so we screen it out first (→ None → LLM grade).
    Subscripts are stripped so e.g. `F_net = m a_net` is NOT flagged.
    """
    stripped = re.sub(r"_\{[^}]*\}", "", raw)
    stripped = re.sub(r"_[A-Za-z0-9]+", "", stripped)
    words = re.findall(r"[A-Za-z]{3,}", stripped)
    longish = [w for w in words if w.lower() not in _MATH_WORDS]
    return len(longish) >= 2


def _clean(s: str) -> str:
    """Best-effort normalisation of light LaTeX / unicode into SymPy-parseable ASCII."""
    s = s.strip()
    # Strip inline/display math delimiters and alignment cruft.
    s = s.replace("$$", " ").replace("$", " ").replace("\\\\", " ")
    s = s.replace("\\left", "").replace("\\right", "")
    s = re.sub(r"\\(,|;|:|!|quad|qquad)", " ", s)      # LaTeX spacing
    s = s.replace("\\cdot", "*").replace("\\times", "*").replace("\\ast", "*")
    s = s.replace("\\div", "/")
    s = s.replace("\\pm", "+")                            # ± -> + (one branch is enough)
    s = s.replace("−", "-").replace("·", "*").replace("×", "*")
    # \frac{A}{B} -> ((A)/(B)); repeat to peel simple nesting.
    for _ in range(6):
        new = re.sub(r"\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"((\1)/(\2))", s)
        if new == s:
            break
        s = new
    # \sqrt{A} -> sqrt((A)); \sqrt[n]{A} -> ((A)**(1/(n)))
    s = re.sub(r"\\sqrt\s*\[([^\]]*)\]\s*\{([^{}]*)\}", r"((\2)**(1/(\1)))", s)
    s = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"sqrt((\1))", s)
    # Subscripts: v_{0} -> v_0, v_0 stays; keep them part of the identifier.
    s = re.sub(r"_\{([A-Za-z0-9]+)\}", r"_\1", s)
    # Greek commands -> bare names (\theta -> theta). Pad with spaces so a command
    # abutting the next token (e.g. "\pi\sqrt") doesn't fuse into one symbol.
    for g in _GREEK:
        s = s.replace("\\" + g, " " + g + " ")
    # Common functions: drop the backslash (\sin -> sin), keeping boundaries.
    s = re.sub(r"\\(sin|cos|tan|cot|sec|csc|exp|ln|log|sinh|cosh|tanh)\b", r" \1 ", s)
    # Reattach subscripts that the padding above split off (e.g. "epsilon _0" -> "epsilon_0").
    s = re.sub(r"\s+_", "_", s)
    # Any remaining grouping braces become parentheses.
    s = s.replace("{", "(").replace("}", ")")
    # Drop any leftover backslash commands we don't understand.
    s = re.sub(r"\\[A-Za-z]+", " ", s)
    return s.strip()


def parse_expr(s: str) -> Optional["sympy.Expr"]:
    """Parse a single expression (no '='). Returns a SymPy expression, or None."""
    if not SYMPY_AVAILABLE or not s or not s.strip():
        return None
    if _looks_like_prose(s):
        return None
    cleaned = _clean(s)
    if not cleaned or "=" in cleaned:
        return None
    try:
        return _sympy_parse(cleaned, transformations=_TRANSFORMS, evaluate=True)
    except Exception:
        return None


def _to_normal_form(s: str):
    """Return (expr, is_equation): for 'a=b' returns (a-b, True); else (expr, False)."""
    if s is None:
        return None, False
    if _looks_like_prose(s):
        return None, False
    cleaned = _clean(s)
    if not cleaned:
        return None, False
    # Treat a single '=' as an equation; ignore ==, <=, >=, != which shouldn't appear.
    eq_parts = re.split(r"(?<![<>=!])=(?![=])", cleaned)
    try:
        if len(eq_parts) == 2:
            lhs = _sympy_parse(eq_parts[0], transformations=_TRANSFORMS, evaluate=True)
            rhs = _sympy_parse(eq_parts[1], transformations=_TRANSFORMS, evaluate=True)
            return lhs - rhs, True
        if len(eq_parts) == 1:
            return _sympy_parse(eq_parts[0], transformations=_TRANSFORMS, evaluate=True), False
    except Exception:
        return None, False
    return None, False


def _numeric_zero(expr) -> Optional[bool]:
    """Probe whether `expr` is identically zero by sampling its free symbols.

    Returns True/False, or None if every sample hit a singularity / non-real value.
    """
    syms = list(expr.free_symbols)
    decided = False
    for _ in range(8):
        subs = {sym: sympy.Rational(random.randint(2, 19), random.randint(2, 7)) for sym in syms}
        try:
            val = complex(expr.subs(subs).evalf())
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if val != val:  # NaN
            continue
        decided = True
        if abs(val) > 1e-7:
            return False
    return False if not decided else True  # all finite samples ~0 -> zero


def equivalent(student: str, reference: str, *, symbols=None) -> Optional[bool]:
    """Is the student's expression/equation symbolically equivalent to the reference?

    Returns True / False, or None when either side can't be parsed (caller should
    then fall back to LLM grading). For equations, equivalence is up to a non-zero
    constant factor (so `v=u+at` matches `u+at=v` and `2v=2u+2at`); for plain
    expressions it is exact.
    """
    if not SYMPY_AVAILABLE:
        return None
    s_expr, s_eq = _to_normal_form(student)
    r_expr, r_eq = _to_normal_form(reference)
    if s_expr is None or r_expr is None:
        return None

    if s_eq != r_eq:
        # One side is an equation, the other a bare expression — ambiguous without
        # knowing the subject variable. Defer to the LLM rather than risk a wrong verdict.
        return None

    try:
        if s_eq and r_eq:
            # Equations: equal solution sets iff (s) is a non-zero constant multiple of (r).
            if sympy.simplify(s_expr) == 0 or sympy.simplify(r_expr) == 0:
                return bool(sympy.simplify(s_expr - r_expr) == 0)
            ratio = sympy.simplify(s_expr / r_expr)
            if ratio.free_symbols:
                # Ratio still depends on variables -> not a constant multiple.
                nz = _numeric_zero(s_expr - r_expr)
                return True if nz else False
            return ratio != 0
        else:
            diff = sympy.simplify(s_expr - r_expr)
            if diff == 0:
                return True
            nz = _numeric_zero(s_expr - r_expr)
            return True if nz else False
    except Exception:
        return None
