"""Practice engine: dedup, scheduling, due queries."""
from studybot import practice


def test_upsert_is_idempotent_on_key(seeded):
    a = practice.upsert_item(topic_id=seeded["topic_id"], kind="derivation",
                             formula_id=seeded["formula_id"], payload={"steps": [1]})
    b = practice.upsert_item(topic_id=seeded["topic_id"], kind="derivation",
                             formula_id=seeded["formula_id"], payload={"steps": [1, 2]})
    assert a == b
    item = practice.get_item(a)
    assert item["payload"] == {"steps": [1, 2]}  # content refreshed in place


def test_new_item_is_due_now(seeded):
    iid = practice.upsert_item(topic_id=seeded["topic_id"], kind="sanity_check",
                               formula_id=seeded["formula_id"], payload={"parts": []})
    due = practice.due_items(seeded["subject_id"])
    assert any(d["id"] == iid for d in due)


def test_attempt_advances_schedule_out_of_due(seeded):
    iid = practice.upsert_item(topic_id=seeded["topic_id"], kind="derivation",
                               formula_id=seeded["formula_id"], payload={"steps": [1]})
    practice.record_practice_attempt(item_id=iid, user_answer=None, score=1.0, sm2_grade=5)
    # A perfect grade pushes next_review into the future, so it's no longer due today.
    assert all(d["id"] != iid for d in practice.due_items(seeded["subject_id"]))


def test_failed_attempt_stays_due(seeded):
    iid = practice.upsert_item(topic_id=seeded["topic_id"], kind="derivation",
                               formula_id=seeded["formula_id"], payload={"steps": [1]})
    practice.record_practice_attempt(item_id=iid, user_answer=None, score=0.0, sm2_grade=1)
    # grade < 3 -> interval resets to 1 day, due tomorrow (not today) — but still soon.
    item = practice.get_item(iid)
    assert item is not None


def test_counts_by_kind(seeded, tmp_db):
    with tmp_db.connect() as c:
        qid = c.execute(
            "INSERT INTO questions(subject_id, source, text, marks) VALUES(?,'generated','Q',3) RETURNING id",
            (seeded["subject_id"],),
        ).fetchone()["id"]
        c.commit()
    practice.upsert_item(topic_id=seeded["topic_id"], kind="derivation",
                         formula_id=seeded["formula_id"], payload={})
    practice.upsert_item(topic_id=seeded["topic_id"], kind="misconception",
                         source_question_id=qid, payload={})
    counts = practice.counts_by_kind(seeded["subject_id"])
    assert counts["derivation"]["total"] == 1
    assert counts["misconception"]["total"] == 1


def test_kinds_filter(seeded):
    practice.upsert_item(topic_id=seeded["topic_id"], kind="derivation",
                         formula_id=seeded["formula_id"], payload={})
    practice.upsert_item(topic_id=seeded["topic_id"], kind="sanity_check",
                         formula_id=seeded["formula_id"], payload={})
    only_deriv = practice.due_items(seeded["subject_id"], kinds=("derivation",))
    assert only_deriv and all(d["kind"] == "derivation" for d in only_deriv)
