"""G1 harness: the scoring logic itself, on a few hand-written conversations (no pilot data needed)."""
from app.config import Settings
from scripts.eval_harness import anonymise, run_one, similar

SETTINGS = Settings(phone_hash_salt="harness-test")


def _row(cid, action, turns, reason="CUSTOMER_NOT_REACHABLE", language="en", **gold):
    return {"conversation_id": cid, "language": language, "reason_code": reason, "brand": "Plum", "city": "Pune",
            "customer_turns": turns, "gold": {"action": action, **gold}}


def test_reattempt_is_scored_with_day_and_slot(db_session):
    good = run_one(db_session, _row("h1", "reattempt", ["tomorrow evening"], day_offset=1, slot="evening"), 1, SETTINGS)
    assert good.correct and good.field_checks == {"day": True, "slot": True}
    wrong_slot = run_one(db_session, _row("h2", "reattempt", ["tomorrow morning"], day_offset=1, slot="evening"),
                         2, SETTINGS)
    assert not wrong_slot.correct and wrong_slot.field_checks["slot"] is False


def test_bad_pincode_must_be_rejected_before_the_address_is_saved(db_session):
    row = _row("h3", "address_update", ["Flat 4B Sunrise Apartments, near Shiv Temple, 400099", "use 400070"],
               reason="ADDRESS_ISSUE", line1="Flat 4B Sunrise Apartments", landmark="near Shiv Temple",
               pincode="400070", must_reject_pincode="400099")
    result = run_one(db_session, row, 3, SETTINGS)
    assert result.correct and result.field_checks["bad_pincode_rejected"]


def test_no_reply_needs_exactly_one_reminder_then_hand_off(db_session):
    result = run_one(db_session, _row("h4", "no_reply", []), 4, SETTINGS)
    assert result.correct and result.kinds.count("REMINDER") == 1 and result.predicted == "no_reply"


def test_anonymise_hides_gold_address_parts_and_digits():
    gold = {"line1": "Flat 4B Sunrise Apartments", "landmark": "near Shiv Temple", "pincode": "400070"}
    text = anonymise("Flat 4B Sunrise Apartments, near Shiv Temple, Pune 400070, call 9876543210", gold, "Pune")
    assert text == "<ADDRESS_LINE>, <LANDMARK>, <CITY> <PINCODE>, call ##########"


def test_loose_address_matching():
    assert similar("Flat 4B, Sunrise Apartments", "flat 4b sunrise apartments")
    assert similar("Flat 4B Sunrise Apartments Road 5", "Flat 4B Sunrise Apartments")
    assert not similar("House 9", "Flat 4B Sunrise Apartments")
