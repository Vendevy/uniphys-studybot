"""Truth table for the deterministic symbolic checker."""
import pytest

from studybot.symbolic import equivalent, parse_expr

EQUIVALENT = [
    ("1/2 m v^2", "m*v**2/2"),
    ("0.5*m*v^2", "m v^2 / 2"),
    (r"\frac{1}{2}mv^2", "0.5 m v^2"),
    (r"\sqrt{2 g h}", "sqrt(2*g*h)"),
    (r"2 \pi \sqrt{\frac{L}{g}}", "2*pi*sqrt(L/g)"),
    ("a+b", "b + a"),
    ("x^2 - 1", "(x-1)*(x+1)"),
    ("v = u + a*t", "u + a t = v"),
    ("v=u+a t", "2v = 2u + 2 a t"),
    ("F = m a", "F = m*a"),
    ("E = m c^2", "E = m*c**2"),
    (r"\frac{q_1 q_2}{4\pi\epsilon_0 r^2}", "q_1*q_2/(4*pi*epsilon_0*r**2)"),
    ("sin(x)^2 + cos(x)^2", "1"),
]

NOT_EQUIVALENT = [
    ("mv^2", "m*v**2/2"),
    ("F = m a", "F = m"),
    ("2*x", "x"),
    ("g*t", "g*t**2/2"),
]

INCONCLUSIVE = [  # unparseable / prose / ambiguous -> None (defer to LLM)
    ("", "x"),
    ("the speed increases", "v"),
    ("kinetic energy is conserved", "E"),
    ("T = 2 pi sqrt(L/g)", "2 pi sqrt(L/g)"),  # equation vs bare expression
]


@pytest.mark.parametrize("a,b", EQUIVALENT)
def test_equivalent_true(a, b):
    assert equivalent(a, b) is True


@pytest.mark.parametrize("a,b", NOT_EQUIVALENT)
def test_equivalent_false(a, b):
    assert equivalent(a, b) is False


@pytest.mark.parametrize("a,b", INCONCLUSIVE)
def test_equivalent_none(a, b):
    assert equivalent(a, b) is None


def test_equivalent_is_symmetric_for_expressions():
    assert equivalent("m*v**2/2", "1/2 m v^2") is True
    assert equivalent("1/2 m v^2", "m*v**2/2") is True


def test_subscripts_not_treated_as_prose():
    assert equivalent("F_net = m a", "m a = F_net") is True


def test_parse_expr_rejects_equations_and_prose():
    assert parse_expr("v = u + a t") is None  # equations not single expressions
    assert parse_expr("the ball falls") is None
    assert parse_expr("sqrt(2*g*h)") is not None
