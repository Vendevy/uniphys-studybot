"""grade._parse robustness on well-formed and malformed grader output."""
from studybot import grade


def test_parse_well_formed():
    text = (
        "MARKS_AWARDED: 3\n"
        "SM2_GRADE: 4\n"
        "ERROR_TAGS: calculation, units\n"
        "FEEDBACK:\n"
        "Good attempt but check the arithmetic."
    )
    r = grade._parse(text, total_marks=5)
    assert r["marks_awarded"] == 3
    assert r["sm2_grade"] in (3, 4, 5)  # clamped to baseline +/- 1
    assert set(r["error_tags"]) == {"calculation", "units"}
    assert "arithmetic" in r["feedback"]


def test_parse_clamps_marks_to_total():
    r = grade._parse("MARKS_AWARDED: 99\nFEEDBACK:\nx", total_marks=5)
    assert r["marks_awarded"] == 5
    r2 = grade._parse("MARKS_AWARDED: -4\nFEEDBACK:\nx", total_marks=5)
    assert r2["marks_awarded"] == 0


def test_parse_missing_marks_defaults_zero():
    r = grade._parse("FEEDBACK:\nNo marks line at all.", total_marks=4)
    assert r["marks_awarded"] == 0
    assert r["sm2_grade"] == 0


def test_parse_drops_none_error_tag():
    r = grade._parse("MARKS_AWARDED: 5\nERROR_TAGS: none\nFEEDBACK:\nPerfect.", total_marks=5)
    assert r["error_tags"] == []


def test_parse_feedback_falls_back_to_full_text():
    # No explicit FEEDBACK: marker -> use the whole text as feedback rather than dropping it.
    r = grade._parse("some unstructured grader text", total_marks=3)
    assert r["feedback"].strip() != ""


def test_symbolic_verdict_note_selects_addendum():
    assert grade._symbolic_verdict_note("m*v**2/2", "1/2 m v^2") is grade.GRADE_SYMBOLIC_EQUIVALENT
    assert grade._symbolic_verdict_note("m*v**2/2", "m v^2") is grade.GRADE_SYMBOLIC_NOT_EQUIVALENT
    assert grade._symbolic_verdict_note(None, "anything") is None
    assert grade._symbolic_verdict_note("m*v**2/2", "the energy is conserved") is None
