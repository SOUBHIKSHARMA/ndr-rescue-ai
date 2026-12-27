"""Phrasings found by the G1 harness on the pilot's gold conversations (synthetic values), kept as regressions."""
from datetime import datetime, timezone

import pytest

from app.agent.address_parser import parse_address
from app.agent.rules_interpreter import interpret
from app.models.enums import ConversationStage
from app.safety.guard import is_abusive
from app.safety.optout import is_stop

NOW = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)  # Monday 10:30 IST
STAGE = list(ConversationStage)[0]


@pytest.mark.parametrize(("text", "kind"), [
    ("I never ordered this. Cancel it.", "NEVER_ORDERED"),
    ("मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।", "NEVER_ORDERED"),
    ("நான் இதை ஆர்டர் செய்யவில்லை. ரத்து செய்யுங்கள்.", "NEVER_ORDERED"),
    ("பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "PREPAID"),
    ("Yes, correct", "AFFIRM"),
    ("Haan sahi hai", "AFFIRM"),
    ("हाँ, सही है", "AFFIRM"),
    ("ஆம், சரி", "AFFIRM"),
    ("Haan, wapas bhej do", "REFUSE"),
    ("Aaj match kaun jeeta?", "OFF_TOPIC"),
    ("What's the weather today?", "OFF_TOPIC"),
    ("kal shaam ko bhej do", "RESCHEDULE"),
    ("Can you stop by tomorrow evening?", "RESCHEDULE"),
    ("Can I pay online?", "PREPAID"),
])
def test_interpretation(text, kind):
    assert interpret(text, STAGE, NOW).kind == kind


@pytest.mark.parametrize(("text", "expected"), [
    ("stop bhejna band karo", True),
    ("STOP", True),
    ("Can you stop by tomorrow evening?", False),
])
def test_stop_detection(text, expected):
    assert is_stop(text) is expected


def test_brand_name_is_not_abuse():
    assert not is_abusive("Mera Bewakoof order kab aayega?")


@pytest.mark.parametrize(("text", "line1", "landmark", "pincode"), [
    ("House no is missing. Full address: Flat 21 Lotus Residency, landmark Hanuman Mandir, 411038",
     "Flat 21 Lotus Residency", "Hanuman Mandir", "411038"),
    ("Ghar ka number missing tha. B-14 Green Park Society, landmark Shiv Mandir, pin 226010",
     "B-14 Green Park Society", "Shiv Mandir", "226010"),
    ("Address galat hai. Flat 302 Shanti Apartments, Shiv Mandir ke paas, pincode 411038",
     "Flat 302 Shanti Apartments", "Shiv Mandir", "411038"),
    ("मकान नंबर 45, गांधी नगर, शिव मंदिर के पास, पिन 226001", "मकान नंबर 45, गांधी नगर", "शिव मंदिर", "226001"),
    ("வீடு எண் 12, காந்தி தெரு, பெருமாள் கோயில் அருகில், 600017", "வீடு எண் 12, காந்தி தெரு", "பெருமாள் கோயில்", "600017"),
    ("12, MG Road, opposite City Mall, Bengaluru 560001", "12, MG Road", "City Mall", "560001"),
])
def test_address_parsing(text, line1, landmark, pincode):
    parts = parse_address(text)
    assert (parts.line1, parts.landmark, parts.pincode) == (line1, landmark, pincode)


@pytest.mark.parametrize(("text", "day_offset", "slot"), [
    ("Thursday after 5 pm", 3, "evening"),      # contains the letters "day after" - must still be Thursday
    ("day after tomorrow, morning please", 2, "morning"),
    ("parso shaam ko bhejna", 2, "evening"),
    ("tmrw evening works", 1, "evening"),
    ("Tomorrow after lunch", 1, "afternoon"),
    ("I'll be home tomorrow from 9 to 12", 1, "morning"),
    ("kal shaam 7 baje", 1, "evening"),          # the slot word wins over the clock time
    ("புதன்கிழமை காலை", 2, "morning"),
])
def test_dates_and_slots_from_varied_wording(text, day_offset, slot):
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    intent = interpret(text, STAGE, NOW)
    assert intent.kind == "RESCHEDULE"
    assert intent.target_date == NOW.astimezone(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=day_offset)
    assert intent.slot == slot


@pytest.mark.parametrize(("text", "expected"), [
    ("Please stop sending me these messages", True),
    ("mujhe aur message mat karna", True),
    ("don't message me", True),
    ("don't stop the delivery", False),
    ("stop by tomorrow", False),
])
def test_more_opt_out_phrasings(text, expected):
    assert is_stop(text) is expected


@pytest.mark.parametrize(("text", "kind"), [
    ("no cash at home, I'll transfer the money", "PREPAID"),
    ("Yes, I'm sure", "AFFIRM"),
])
def test_more_interpretations(text, kind):
    assert interpret(text, STAGE, NOW).kind == kind
