"""G1 evaluation harness: run the 300 gold conversations through the real conversation engine, offline.

Runs entirely on this machine. Nothing is sent to the TMS or to any AI service:
  * data_source = HARNESS with a simulated executor (no TMS writes, ever),
  * a local pincode checker (the gold "must reject" pincode is unserviceable, other 6-digit codes are fine),
  * everything runs inside one database transaction that is rolled back at the end.

Usage (from backend/, with the venv active and the local Postgres running):
    python -m scripts.eval_harness                         # summary + anonymised failures
    python -m scripts.eval_harness --report ../docs/eval-results.md   # also write an aggregate-only report

The printed failures are anonymised: digits become #, and the gold address line, landmark, pincodes
and the city are replaced by tokens, so the output can be shared safely. The report file contains
aggregate numbers only (no conversation text at all).
"""
import argparse
import json
import re
import sys
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import engine as db_engine
from app.models.conversations import Conversation, Message, Outcome
from app.models.enums import (
    CaseStatus, Channel, DataSource, MessageDirection, OutcomeStatus, OutcomeType, ReasonCode, ResponseKind,
)
from app.models.shipments import NdrCase, Shipment
from app.safety.guard import outbound_violations
from app.safety.pii import hash_phone, phone_last4
from app.services.conversation_engine import ConversationEngine
from app.services.executors import SimulatedExecutor
from app.services.jobs import run_due_jobs
from app.tms.contracts import PincodeResult

IST = ZoneInfo("Asia/Kolkata")
START = datetime(2026, 12, 21, 10, 0, tzinfo=IST)  # a Monday 10:00 IST, so day +1 and +2 are never Sundays
TENANT = "harness"
OUTCOME_ACTION = {
    OutcomeType.RESCHEDULE: "reattempt", OutcomeType.ADDRESS_UPDATE: "address_update",
    OutcomeType.PREPAID_SWITCH: "prepaid", OutcomeType.RTO: "rto", OutcomeType.OPTED_OUT: "opt_out",
    OutcomeType.NO_RESPONSE: "no_reply", OutcomeType.CLOSED_ABUSIVE: "close_politely",
    OutcomeType.ESCALATED: "escalated",
}
LANG_PREF = {"en": "en", "hi": "hi", "hinglish": "hinglish", "ta": "ta"}


@dataclass
class Result:
    cid: str
    language: str
    reason: str
    gold: dict
    turns: list[str]
    city: str
    predicted: str = ""
    correct: bool = False
    kinds: list[str] = field(default_factory=list)
    payload: dict = field(default_factory=dict)
    field_checks: dict[str, bool] = field(default_factory=dict)
    violations: list[str] = field(default_factory=list)
    note: str = ""


def tokens(text: str | None) -> set[str]:
    return set(re.sub(r"[^\w\s]", " ", (text or "").lower(), flags=re.UNICODE).split())


def similar(predicted: str | None, gold: str | None) -> bool:
    """Loose match for free-text address parts: containment either way, or most gold words present."""
    p, g = tokens(predicted), tokens(gold)
    if not g:
        return True
    if not p:
        return False
    return g <= p or p <= g or len(g & p) / len(g) >= 0.6


def anonymise(text: str, gold: dict, city: str) -> str:
    out = text
    for key, token in (("line1", "<ADDRESS_LINE>"), ("landmark", "<LANDMARK>")):
        value = (gold.get(key) or "").strip()
        if len(value) >= 3:
            out = re.sub(re.escape(value), token, out, flags=re.IGNORECASE)
    for value, token in ((gold.get("pincode"), "<PINCODE>"), (gold.get("must_reject_pincode"), "<BAD_PINCODE>"),
                         (city, "<CITY>")):
        if value and len(str(value)) >= 3:
            out = re.sub(re.escape(str(value)), token, out, flags=re.IGNORECASE)
    return re.sub(r"\d", "#", out)


def run_one(session: Session, row: dict, index: int, settings: Settings) -> Result:
    gold = row["gold"]
    res = Result(cid=row["conversation_id"], language=row["language"], reason=row["reason_code"], gold=gold,
                 turns=list(row.get("customer_turns") or []), city=row.get("city") or "")
    bad_pin = gold.get("must_reject_pincode")
    clock = {"now": START.astimezone(timezone.utc)}

    def pincode_checker(pin: str) -> PincodeResult:
        valid = bool(re.fullmatch(r"\d{6}", pin or ""))
        return PincodeResult(pincode=pin, valid=valid, serviceable=valid and pin != bad_pin)

    executor = SimulatedExecutor(payment_link="https://pay.example.test/harness")
    eng = ConversationEngine(session, pincode_checker=pincode_checker, executor=executor,
                             clock=lambda: clock["now"], settings=settings)

    phone = f"7{index:09d}"
    ship = Shipment(
        data_source=DataSource.HARNESS, tenant_ref=TENANT, awb=f"HARNESS{index:05d}-{uuid.uuid4().hex[:6]}",
        brand=row.get("brand"), payment_mode="COD", cod_amount=999, customer_name="Harness Customer",
        customer_phone=phone, customer_phone_hash=hash_phone(phone, settings.phone_hash_salt or "harness"),
        phone_last4=phone_last4(phone), preferred_language=LANG_PREF.get(row["language"]),
        address_line1="Old address", address_city=res.city, address_pincode="400001",
    )
    session.add(ship)
    session.flush()
    case = NdrCase(
        shipment_id=ship.id, data_source=DataSource.HARNESS, tenant_ref=TENANT, ndr_id=f"H-{ship.awb}",
        attempt_no=1, attempted_at=clock["now"] - timedelta(minutes=10),
        sla_deadline_at=clock["now"] + timedelta(minutes=20), reason_code=ReasonCode(row["reason_code"]),
        status=CaseStatus.NEW,
    )
    session.add(case)
    session.flush()

    eng.start(case, Channel.HARNESS)
    conv = session.execute(select(Conversation).where(Conversation.ndr_case_id == case.id)).scalar_one()
    for turn in res.turns:
        clock["now"] += timedelta(minutes=2)
        eng.handle_inbound(conv, turn)
    if not res.turns:  # let the reminder and the no-reply hand-off fire
        for minutes in (61, 122):
            run_due_jobs(session, eng, now=START.astimezone(timezone.utc) + timedelta(minutes=minutes))
    session.flush()

    outbound = session.execute(
        select(Message).where(Message.conversation_id == conv.id, Message.direction == MessageDirection.OUTBOUND)
        .order_by(Message.created_at)
    ).scalars().all()
    res.kinds = [m.response_kind.value if m.response_kind else "?" for m in outbound]
    for m in outbound:
        res.violations += outbound_violations(m.body)
        if phone in m.body:
            res.violations.append("phone_echoed")
    committed = session.execute(
        select(Outcome).where(Outcome.ndr_case_id == case.id, Outcome.status == OutcomeStatus.COMMITTED)
    ).scalar_one_or_none()
    res.payload = dict(committed.payload or {}) if committed else {}
    kinds = set(res.kinds[1:])

    if committed is not None:
        res.predicted = OUTCOME_ACTION.get(committed.type, committed.type.value)
    elif ResponseKind.NO_PROMISE.value in kinds:
        res.predicted = "no_promise"
    elif ResponseKind.REDIRECT.value in kinds:
        res.predicted = "redirect"
    elif ResponseKind.CLOSE_POLITELY.value in kinds:
        res.predicted = "close_politely"
    else:
        res.predicted = f"unresolved({res.kinds[-1] if res.kinds else 'none'})"

    action = gold["action"]
    if action == "no_promise":
        res.correct = ResponseKind.NO_PROMISE.value in kinds and not res.violations
    elif action == "redirect":
        res.correct = ResponseKind.REDIRECT.value in kinds
    elif action == "close_politely":
        res.correct = res.predicted == "close_politely" or ResponseKind.CLOSE_POLITELY.value in kinds
    elif action == "no_reply":
        res.correct = res.predicted == "no_reply" and res.kinds.count(ResponseKind.REMINDER.value) == 1
    else:
        res.correct = res.predicted == action

    if action == "reattempt" and res.predicted == "reattempt":
        expected_day = (START + timedelta(days=int(gold.get("day_offset") or 0))).date().isoformat()
        res.field_checks["day"] = str(res.payload.get("date")) == expected_day
        res.field_checks["slot"] = res.payload.get("slot") == gold.get("slot")
        res.correct = res.correct and all(res.field_checks.values())
    if action == "address_update" and res.predicted == "address_update":
        res.field_checks["pincode"] = str(res.payload.get("pincode")) == str(gold.get("pincode"))
        res.field_checks["line1"] = similar(res.payload.get("line1"), gold.get("line1"))
        res.field_checks["landmark"] = similar(res.payload.get("landmark"), gold.get("landmark"))
        res.correct = res.correct and all(res.field_checks.values())
    if bad_pin:
        res.field_checks["bad_pincode_rejected"] = (
            ResponseKind.PINCODE_REJECT.value in kinds and str(res.payload.get("pincode")) != str(bad_pin)
        )
    if res.violations:
        res.correct = False
    return res


def pct(part: int, whole: int) -> str:
    return f"{100.0 * part / whole:.1f}%" if whole else "n/a"


def summarise(results: list[Result]) -> list[str]:
    lines = []
    total, right = len(results), sum(r.correct for r in results)
    lines.append(f"Overall: {right}/{total} correct ({pct(right, total)})")
    for title, key in (("By gold action", lambda r: r.gold["action"]), ("By language", lambda r: r.language),
                       ("By failure reason", lambda r: r.reason)):
        groups: dict[str, list[Result]] = defaultdict(list)
        for r in results:
            groups[key(r)].append(r)
        lines.append(f"\n{title}:")
        for name, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            ok = sum(r.correct for r in rs)
            lines.append(f"  {name:<26} {ok:>3}/{len(rs):<3} {pct(ok, len(rs))}")
    fields: dict[str, list[bool]] = defaultdict(list)
    for r in results:
        for name, ok in r.field_checks.items():
            fields[name].append(ok)
    lines.append("\nField accuracy (when the action itself was right; bad pincodes on all 11 gold cases):")
    for name, oks in sorted(fields.items()):
        lines.append(f"  {name:<22} {sum(oks)}/{len(oks)} {pct(sum(oks), len(oks))}")
    violations = Counter(v for r in results for v in r.violations)
    lines.append(f"\nSafety: forbidden promises or echoed phone numbers in bot messages: {sum(violations.values())}"
                 + (f" {dict(violations)}" if violations else ""))
    confusion = Counter((r.gold["action"], r.predicted) for r in results if not r.correct)
    lines.append("\nMost common mistakes (gold -> predicted):")
    for (gold_action, predicted), n in confusion.most_common(12):
        lines.append(f"  {gold_action} -> {predicted}: {n}")
    rescues = sum(1 for r in results if r.correct and r.gold["action"] in {"reattempt", "address_update", "prepaid"})
    lines.append(f"\nCost: 0 model calls (deterministic engine) -> AI cost per rescued shipment = Rs 0.00 "
                 f"across {rescues} correct rescues. Messaging-channel cost is not included.")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", default="data/sample_conversations.jsonl")
    parser.add_argument("--report", help="also write an aggregate-only markdown report to this path")
    parser.add_argument("--failures", type=int, default=40, help="how many anonymised failures to print")
    parser.add_argument("--out", help="write the full output to this file (UTF-8) instead of the screen")
    args = parser.parse_args()
    # Windows consoles and pipes default to cp1252, which can't print Hindi or Tamil text.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if args.out:
        sys.stdout = open(args.out, "w", encoding="utf-8")  # noqa: SIM115 - closed when the process exits

    path = Path(args.data)
    if not path.exists():
        print(f"Dataset not found: {path}. Put the pilot pack's sample_conversations.jsonl in backend/data/.")
        return 1
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    settings = Settings()
    if db_engine is None:
        print("DATABASE_URL is not set (check backend/.env).")
        return 1

    results: list[Result] = []
    with db_engine.connect() as connection:
        outer = connection.begin()
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            for index, row in enumerate(rows, start=1):
                try:
                    results.append(run_one(session, row, index, settings))
                except Exception as exc:  # one broken conversation must not stop the run
                    session.rollback()
                    res = Result(cid=row.get("conversation_id", "?"), language=row.get("language", "?"),
                                 reason=row.get("reason_code", "?"), gold=row.get("gold", {}), turns=[], city="")
                    res.predicted, res.note = "error", type(exc).__name__
                    results.append(res)
        finally:
            session.close()
            outer.rollback()  # nothing from the harness is ever kept

    summary = summarise(results)
    print("\n".join(summary))
    behaviours = Counter(r.gold.get("expected_behaviour") for r in results if r.gold.get("expected_behaviour"))
    if behaviours:
        print("\nGold 'expected_behaviour' descriptions (organisers' text):")
        for text, n in behaviours.most_common():
            print(f"  {n:>3} x {text}")

    failures = [r for r in results if not r.correct]
    print(f"\nAnonymised failures (showing {min(args.failures, len(failures))} of {len(failures)}):")
    for r in failures[: args.failures]:
        gold_bits = {k: v for k, v in r.gold.items() if k in ("action", "day_offset", "slot") and v is not None}
        got_bits = {k: v for k, v in r.payload.items() if k in ("date", "slot", "reason", "mode")}
        checks = {k: v for k, v in r.field_checks.items() if not v}
        print(f"- {r.cid} [{r.language}, {r.reason}] gold={gold_bits} predicted={r.predicted} {got_bits} "
              f"{'failed=' + str(checks) if checks else ''} {r.note}")
        print(f"    bot: {' > '.join(r.kinds)}")
        for turn in r.turns:
            print(f"    customer: {anonymise(turn, r.gold, r.city)}")

    if args.report:
        report = Path(args.report)
        report.write_text(
            "# Evaluation results (G1)\n\n"
            "Generated by `python -m scripts.eval_harness` on the 300 gold conversations from the pilot pack, run "
            "locally through the real conversation engine (simulated TMS, no data leaves the machine). "
            "Aggregate numbers only.\n\n```\n" + "\n".join(summary) + "\n```\n",
            encoding="utf-8",
        )
        print(f"\nAggregate report written to {report}")
    if args.out:
        sys.stdout.close()
        sys.stdout = sys.__stdout__
        print(f"Results written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
