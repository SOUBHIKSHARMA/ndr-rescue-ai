"""Deterministic conversation engine (no LLM; Claude sits behind these rules in S7)."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.address_parser import parse_address
from app.agent.language import detect_language, opening_language
from app.agent.rules_interpreter import interpret
from app.agent.templates import render_template
from app.config import Settings
from app.models.conversations import ContactPreference, Conversation, Message, Outcome
from app.models.enums import (
    AttentionReason, CaseStatus, Channel, ConversationMode, ConversationStage,
    DecisionSource, EventActor, JobStatus, Language, MessageDirection,
    MessageSender, OutcomeStatus, OutcomeType, ReasonCode, ResponseKind, WritebackAction,
)
from app.models.ops import Job
from app.models.shipments import NdrCase, Shipment
from app.policy.rules import allowed_dates, can_commit, missing_address_fields, rto_allowed, validate_reattempt
from app.safety.guard import outbound_violations
from app.safety.optout import is_stop, matched_stop_phrase
from app.safety.pii import mask_text
from app.services.executors import ActionExecutor
from app.services.timeline import add_event
from app.tms.contracts import PincodeResult

IST = ZoneInfo("Asia/Kolkata")

_OPENING_KEY_BY_REASON: dict[ReasonCode, str] = {
    ReasonCode.CUSTOMER_NOT_REACHABLE: "opening_not_reachable",
    ReasonCode.FUTURE_DELIVERY_REQUESTED: "opening_future_delivery",
    ReasonCode.ADDRESS_ISSUE: "opening_address_issue",
    ReasonCode.CUSTOMER_REFUSED: "opening_refused",
    ReasonCode.COD_NOT_READY: "opening_cod_not_ready",
    ReasonCode.OTHER: "opening_not_reachable",
}


@dataclass(frozen=True)
class OutboundMessage:
    text: str
    response_kind: ResponseKind
    language: Language
    template_key: str


class ConversationEngine:
    def __init__(
        self,
        session: Session,
        *,
        pincode_checker: Callable[[str], PincodeResult],
        executor: ActionExecutor,
        clock: Callable[[], datetime],
        settings: Settings,
    ) -> None:
        self.session = session
        self.pincode_checker = pincode_checker
        self.executor = executor
        self.clock = clock
        self.settings = settings

    def _now(self) -> datetime:
        ts = self.clock()
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts

    def _known_pii(self, shipment: Shipment) -> dict[str, str]:
        return {
            "<NAME>": shipment.customer_name or "",
            "<PHONE>": shipment.customer_phone or "",
            "<ADDRESS>": shipment.address_line1 or "",
            "<PINCODE>": shipment.address_pincode or "",
        }

    def _is_opted_out(self, shipment: Shipment) -> bool:
        if not shipment.customer_phone_hash:
            return False
        pref = self.session.execute(
            select(ContactPreference).where(ContactPreference.phone_hash == shipment.customer_phone_hash)
        ).scalar_one_or_none()
        return pref is not None

    def _committed_outcome(self, case: NdrCase) -> Outcome | None:
        return self.session.execute(
            select(Outcome).where(Outcome.ndr_case_id == case.id, Outcome.status == OutcomeStatus.COMMITTED)
        ).scalar_one_or_none()

    def _format_day(self, d: date) -> str:
        return d.strftime("%a %d %b")

    def _day_options(self, now: datetime) -> str:
        return ", ".join(self._format_day(d) for d in allowed_dates(now))

    def _send_template(
        self,
        conversation: Conversation,
        shipment: Shipment,
        case: NdrCase,
        template_key: str,
        language: Language,
        *,
        sender: MessageSender = MessageSender.AI,
        **kwargs: object,
    ) -> OutboundMessage:
        text, kind = render_template(template_key, language, **kwargs)
        violations = outbound_violations(text)
        if violations:
            raise ValueError(f"Outbound message violated forbidden terms: {violations}")
        now = self._now()
        msg = Message(
            conversation_id=conversation.id,
            direction=MessageDirection.OUTBOUND,
            sender=sender,
            body=text,
            body_masked=mask_text(text, self._known_pii(shipment)),
            language=language,
            response_kind=kind,
            template_key=template_key,
        )
        self.session.add(msg)
        conversation.last_outbound_at = now
        add_event(
            self.session,
            shipment.id,
            "MESSAGE_OUT",
            EventActor.AI,
            ndr_case_id=case.id,
            data={"response_kind": kind.value, "language": language.value},
        )
        return OutboundMessage(text=text, response_kind=kind, language=language, template_key=template_key)

    def _cancel_reminder_job(self, conversation: Conversation) -> None:
        jobs = self.session.execute(
            select(Job).where(
                Job.dedupe_key == f"reminder:{conversation.id}",
                Job.status == JobStatus.QUEUED,
            )
        ).scalars().all()
        for j in jobs:
            j.status = JobStatus.CANCELLED

    def _commit_outcome(
        self,
        case: NdrCase,
        shipment: Shipment,
        outcome_type: OutcomeType,
        payload: dict,
        policy_decision: dict,
    ) -> Outcome:
        outcome = Outcome(
            ndr_case_id=case.id,
            type=outcome_type,
            payload=payload,
            source=DecisionSource.SYSTEM,
            status=OutcomeStatus.COMMITTED,
            policy_decision=policy_decision,
        )
        self.session.add(outcome)
        case.status = CaseStatus.OUTCOME_COMMITTED
        case.resolved_at = self._now()
        self.session.flush()
        add_event(
            self.session,
            shipment.id,
            "OUTCOME_COMMITTED",
            EventActor.SYSTEM,
            ndr_case_id=case.id,
            data={"outcome_type": outcome_type.value},
        )
        return outcome

    def _close(self, conversation: Conversation) -> None:
        conversation.stage = ConversationStage.CLOSED
        conversation.closed_at = self._now()

    def _set_attention(self, case: NdrCase, reason: AttentionReason) -> None:
        case.attention_reason = reason
        case.attention_since = self._now()

    def start(self, case: NdrCase, channel: Channel = Channel.SIMULATED) -> list[OutboundMessage]:
        shipment = self.session.get(Shipment, case.shipment_id)
        if shipment is None:
            raise ValueError("Shipment not found for NDR case")

        if self._is_opted_out(shipment):
            case.status = CaseStatus.OPTED_OUT
            add_event(self.session, shipment.id, "OPTED_OUT_SKIP", EventActor.SYSTEM, ndr_case_id=case.id)
            return []

        if not (shipment.customer_phone or "").strip():
            case.status = CaseStatus.NOT_CONTACTABLE
            add_event(self.session, shipment.id, "NOT_CONTACTABLE", EventActor.SYSTEM, ndr_case_id=case.id)
            return []

        lang = opening_language(shipment.preferred_language)
        conv = Conversation(
            ndr_case_id=case.id,
            channel=channel,
            language=lang,
            mode=ConversationMode.AI,
            stage=ConversationStage.OPENING_SENT,
            context={},
        )
        self.session.add(conv)
        self.session.flush()

        now = self._now()
        dates = allowed_dates(now)
        last_day = self._format_day(dates[-1])
        t_key = _OPENING_KEY_BY_REASON.get(case.reason_code, "opening_not_reachable")
        out = self._send_template(conv, shipment, case, t_key, lang, brand=shipment.brand or "your", last_day=last_day)

        case.status = CaseStatus.CONTACTED
        case.first_contact_at = now
        add_event(self.session, shipment.id, "CONTACTED", EventActor.SYSTEM, ndr_case_id=case.id)

        reminder_job = Job(
            type="SEND_REMINDER",
            payload={"conversation_id": str(conv.id)},
            run_at=now + timedelta(minutes=self.settings.reminder_delay_minutes),
            status=JobStatus.QUEUED,
            dedupe_key=f"reminder:{conv.id}",
        )
        self.session.add(reminder_job)
        self.session.flush()
        return [out]

    def _execute_and_confirm(
        self,
        conv: Conversation,
        shipment: Shipment,
        case: NdrCase,
        lang: Language,
        *,
        outcome_type: OutcomeType,
        action: WritebackAction,
        payload: dict,
        policy_decision: dict,
        confirm_key: str,
        confirm_kwargs: dict | None = None,
    ) -> list[OutboundMessage]:
        self._commit_outcome(case, shipment, outcome_type, payload, policy_decision)
        res = self.executor.execute(case, action, payload)
        self._close(conv)
        if res.succeeded:
            case.status = CaseStatus.SYNCED
            add_event(
                self.session,
                shipment.id,
                "ACTION_CONFIRMED",
                EventActor.SYSTEM,
                ndr_case_id=case.id,
                data={"action": action.value},
            )
            if outcome_type == OutcomeType.PREPAID_SWITCH:
                if res.payment_link:
                    return [self._send_template(conv, shipment, case, "confirm_prepaid_with_link", lang, link=res.payment_link)]
                return [self._send_template(conv, shipment, case, "confirm_prepaid_no_link", lang)]
            return [self._send_template(conv, shipment, case, confirm_key, lang, **(confirm_kwargs or {}))]

        case.status = CaseStatus.WRITEBACK_FAILED
        self._set_attention(case, AttentionReason.WRITEBACK_FAILED)
        add_event(
            self.session,
            shipment.id,
            "WRITEBACK_FAILED",
            EventActor.SYSTEM,
            ndr_case_id=case.id,
            data={"action": action.value, "error_code": res.error_code},
        )
        return [self._send_template(conv, shipment, case, "action_failed", lang)]

    def handle_inbound(self, conv: Conversation, text: str) -> list[OutboundMessage]:
        case = self.session.get(NdrCase, conv.ndr_case_id)
        shipment = self.session.get(Shipment, case.shipment_id)
        now = self._now()

        # Store inbound message & cancel reminder
        msg = Message(
            conversation_id=conv.id,
            direction=MessageDirection.INBOUND,
            sender=MessageSender.CUSTOMER,
            body=text,
            body_masked=mask_text(text, self._known_pii(shipment)),
            language=conv.language,
        )
        self.session.add(msg)
        conv.last_inbound_at = now
        if case.first_response_at is None:
            case.first_response_at = now
        self._cancel_reminder_job(conv)
        add_event(self.session, shipment.id, "MESSAGE_IN", EventActor.CUSTOMER, ndr_case_id=case.id)

        if self._is_opted_out(shipment):
            return []
        # STOP always wins: it is honoured even while an operator has taken over, or after the chat closed.
        if (conv.stage == ConversationStage.CLOSED or conv.mode == ConversationMode.HUMAN) and not is_stop(text):
            return []

        if case.status in {CaseStatus.NEW, CaseStatus.CONTACTED, CaseStatus.REMINDED}:
            case.status = CaseStatus.ENGAGED

        lang = detect_language(text, fallback=conv.language or Language.EN)
        conv.language = lang
        msg.language = lang

        ctx = dict(conv.context or {})
        intent = interpret(text, conv.stage, now)
        committed = self._committed_outcome(case)
        committed_type = committed.type if committed else None

        # 1) STOP
        if intent.kind == "STOP":
            phrase = matched_stop_phrase(text) or "stop"
            if shipment.customer_phone_hash and not self._is_opted_out(shipment):
                self.session.add(
                    ContactPreference(
                        phone_hash=shipment.customer_phone_hash,
                        opted_out_at=now,
                        keyword_matched=phrase,
                    )
                )
            if can_commit(committed_type):
                self._commit_outcome(case, shipment, OutcomeType.OPTED_OUT, {"keyword": phrase}, {"rule": "stop_opt_out"})
            self.executor.execute(case, WritebackAction.OPT_OUT, {})
            case.status = CaseStatus.OPTED_OUT
            self._close(conv)
            add_event(self.session, shipment.id, "OPTED_OUT", EventActor.SYSTEM, ndr_case_id=case.id)
            return [self._send_template(conv, shipment, case, "opt_out_confirm", lang)]

        # 2) ABUSE
        if intent.kind == "ABUSE":
            conv.abuse_strikes += 1
            if can_commit(committed_type):
                self._commit_outcome(case, shipment, OutcomeType.CLOSED_ABUSIVE, {}, {"rule": "abuse_close"})
            case.status = CaseStatus.CLOSED_ABUSIVE
            self._set_attention(case, AttentionReason.CLOSED_ABUSIVE)
            self._close(conv)
            add_event(self.session, shipment.id, "CLOSED_ABUSIVE", EventActor.SYSTEM, ndr_case_id=case.id)
            return [self._send_template(conv, shipment, case, "close_politely", lang)]

        # 3) COMPENSATION / NO-PROMISE
        if intent.kind == "COMPENSATION":
            return [self._send_template(conv, shipment, case, "no_promise", lang)]

        # 4) MENU CHOICE
        if intent.kind == "MENU_CHOICE":
            if intent.menu_choice == 1:
                return [self._send_template(conv, shipment, case, "ask_date", lang, options=self._day_options(now))]
            if intent.menu_choice == 2:
                intent = type(intent)("PREPAID")
            elif intent.menu_choice == 3:
                conv.stage = ConversationStage.COLLECTING_ADDRESS
                return [self._send_template(conv, shipment, case, "address_ask_missing", lang, missing="house/flat number, landmark, 6-digit pincode")]
            elif intent.menu_choice == 4:
                intent = type(intent)("REFUSE")

        # 5) ADDRESS
        if intent.kind == "ADDRESS":
            parsed = parse_address(text)
            parts = dict(ctx.get("address_parts") or {})
            if parsed.line1:
                parts["line1"] = parsed.line1
            if parsed.landmark:
                parts["landmark"] = parsed.landmark
            if parsed.pincode:
                parts["pincode"] = parsed.pincode
            ctx["address_parts"] = parts
            conv.context = ctx
            conv.stage = ConversationStage.COLLECTING_ADDRESS

            if parsed.bad_pincode and not parsed.pincode:
                return [self._send_template(conv, shipment, case, "pincode_invalid_format", lang)]

            missing = missing_address_fields(parts)
            if missing:
                return [self._send_template(conv, shipment, case, "address_ask_missing", lang, missing=", ".join(missing))]

            pin_res = self.pincode_checker(parts["pincode"])
            if not pin_res.ok:
                failures = int(ctx.get("pincode_failures", 0)) + 1
                ctx["pincode_failures"] = failures
                parts.pop("pincode", None)
                ctx["address_parts"] = parts
                conv.context = ctx
                if failures >= 2:
                    self._set_attention(case, AttentionReason.PINCODE_UNRESOLVED)
                    self._close(conv)
                    return [self._send_template(conv, shipment, case, "action_failed", lang)]
                return [self._send_template(conv, shipment, case, "pincode_not_serviceable", lang)]

            if not can_commit(committed_type):
                return [self._send_template(conv, shipment, case, "action_failed", lang)]

            payload = {
                "line1": parts["line1"],
                "landmark": parts["landmark"],
                "city": shipment.address_city or "",
                "pincode": parts["pincode"],
            }
            return self._execute_and_confirm(
                conv,
                shipment,
                case,
                lang,
                outcome_type=OutcomeType.ADDRESS_UPDATE,
                action=WritebackAction.ADDRESS,
                payload=payload,
                policy_decision={"rule": "address_pincode_ok"},
                confirm_key="confirm_address",
            )

        # 6) PREPAID
        if intent.kind == "PREPAID":
            if not can_commit(committed_type):
                return [self._send_template(conv, shipment, case, "action_failed", lang)]
            return self._execute_and_confirm(
                conv,
                shipment,
                case,
                lang,
                outcome_type=OutcomeType.PREPAID_SWITCH,
                action=WritebackAction.PAYMENT_MODE,
                payload={"mode": "prepaid"},
                policy_decision={"rule": "prepaid_switch"},
                confirm_key="confirm_prepaid_no_link",
            )

        # 7) RESCHEDULE
        if intent.kind == "RESCHEDULE":
            pending_date = intent.target_date.isoformat() if intent.target_date else ctx.get("pending_date")
            pending_slot = intent.slot or ctx.get("pending_slot")
            ctx["pending_date"] = pending_date
            ctx["pending_slot"] = pending_slot
            conv.context = ctx

            if pending_date and not pending_slot:
                conv.stage = ConversationStage.NEGOTIATING
                return [self._send_template(conv, shipment, case, "ask_slot", lang, day_label=self._format_day(date.fromisoformat(pending_date)))]
            if pending_slot and not pending_date:
                conv.stage = ConversationStage.NEGOTIATING
                return [self._send_template(conv, shipment, case, "ask_date", lang, options=self._day_options(now))]

            target_d = date.fromisoformat(pending_date)
            decision = validate_reattempt(target_d, pending_slot, now)
            if not decision.ok:
                ctx.pop("pending_date", None)
                ctx.pop("pending_slot", None)
                conv.context = ctx
                return [self._send_template(conv, shipment, case, "slot_invalid", lang, reason=decision.reason, options=self._day_options(now))]

            if not can_commit(committed_type):
                return [self._send_template(conv, shipment, case, "action_failed", lang)]

            payload = {"date": target_d.isoformat(), "slot": pending_slot, "note": "customer confirmed via chat"}
            return self._execute_and_confirm(
                conv,
                shipment,
                case,
                lang,
                outcome_type=OutcomeType.RESCHEDULE,
                action=WritebackAction.REATTEMPT,
                payload=payload,
                policy_decision={"rule": "reattempt_valid", "reason": decision.reason},
                confirm_key="confirm_reattempt",
                confirm_kwargs={"day_label": self._format_day(target_d), "slot": pending_slot},
            )

        # 8) NEVER ORDERED
        if intent.kind == "NEVER_ORDERED":
            count = int(ctx.get("never_ordered_count", 0)) + 1
            ctx["never_ordered_count"] = count
            ctx["last_offer"] = "never_ordered_check"
            conv.context = ctx
            if count == 1:
                return [self._send_template(conv, shipment, case, "never_ordered_check", lang)]
            if not rto_allowed(committed_type):
                return [self._send_template(conv, shipment, case, "action_failed", lang)]
            return self._execute_and_confirm(
                conv, shipment, case, lang,
                outcome_type=OutcomeType.RTO,
                action=WritebackAction.RTO,
                payload={"reason": "customer_never_ordered"},
                policy_decision={"rule": "never_ordered_confirmed_rto"},
                confirm_key="confirm_rto",
            )

        # 9) REFUSE / DENY after never_ordered check
        if intent.kind == "REFUSE" or (intent.kind == "DENY" and ctx.get("last_offer") == "never_ordered_check"):
            if intent.kind == "DENY" and ctx.get("last_offer") == "never_ordered_check":
                if not rto_allowed(committed_type):
                    return [self._send_template(conv, shipment, case, "action_failed", lang)]
                return self._execute_and_confirm(
                    conv, shipment, case, lang,
                    outcome_type=OutcomeType.RTO,
                    action=WritebackAction.RTO,
                    payload={"reason": "customer_never_ordered"},
                    policy_decision={"rule": "never_ordered_denied_rto"},
                    confirm_key="confirm_rto",
                )
            if intent.kind == "REFUSE" and ctx.get("last_offer") == "never_ordered_check":
                # They already had the one gentle check; "no, return it" confirms the return.
                if not rto_allowed(committed_type):
                    return [self._send_template(conv, shipment, case, "action_failed", lang)]
                return self._execute_and_confirm(
                    conv, shipment, case, lang,
                    outcome_type=OutcomeType.RTO,
                    action=WritebackAction.RTO,
                    payload={"reason": "customer_never_ordered"},
                    policy_decision={"rule": "never_ordered_refused_rto"},
                    confirm_key="confirm_rto",
                )
            refusals = int(ctx.get("refusal_count", 0)) + 1
            ctx["refusal_count"] = refusals
            ctx["last_offer"] = "refusal_recovery"
            conv.context = ctx
            if refusals == 1:
                return [self._send_template(conv, shipment, case, "refusal_recovery", lang)]
            if not rto_allowed(committed_type):
                return [self._send_template(conv, shipment, case, "action_failed", lang)]
            return self._execute_and_confirm(
                conv, shipment, case, lang,
                outcome_type=OutcomeType.RTO,
                action=WritebackAction.RTO,
                payload={"reason": "customer_refused"},
                policy_decision={"rule": "refusal_confirmed_rto"},
                confirm_key="confirm_rto",
            )

        # 10) AFFIRM
        if intent.kind == "AFFIRM" and ctx.get("last_offer") in {"never_ordered_check", "refusal_recovery"}:
            # "Yes, correct" after the one gentle check confirms the return.
            if not rto_allowed(committed_type):
                return [self._send_template(conv, shipment, case, "action_failed", lang)]
            never_ordered = ctx.get("last_offer") == "never_ordered_check"
            return self._execute_and_confirm(
                conv, shipment, case, lang,
                outcome_type=OutcomeType.RTO,
                action=WritebackAction.RTO,
                payload={"reason": "customer_never_ordered" if never_ordered else "customer_refused"},
                policy_decision={"rule": "check_affirmed_rto"},
                confirm_key="confirm_rto",
            )
        if intent.kind == "AFFIRM":
            if ctx.get("pending_date") and ctx.get("pending_slot"):
                target_d = date.fromisoformat(ctx["pending_date"])
                decision = validate_reattempt(target_d, ctx["pending_slot"], now)
                if decision.ok and can_commit(committed_type):
                    payload = {"date": target_d.isoformat(), "slot": ctx["pending_slot"], "note": "customer confirmed"}
                    return self._execute_and_confirm(
                        conv, shipment, case, lang,
                        outcome_type=OutcomeType.RESCHEDULE,
                        action=WritebackAction.REATTEMPT,
                        payload=payload,
                        policy_decision={"rule": "reattempt_affirmed"},
                        confirm_key="confirm_reattempt",
                        confirm_kwargs={"day_label": self._format_day(target_d), "slot": ctx["pending_slot"]},
                    )
            return [self._send_template(conv, shipment, case, "offer_dates", lang, options=self._day_options(now))]

        # 11) OFF_TOPIC
        if intent.kind == "OFF_TOPIC":
            return [self._send_template(conv, shipment, case, "redirect", lang)]

        # 12) UNCLEAR
        unclear = int(ctx.get("unclear_count", 0)) + 1
        ctx["unclear_count"] = unclear
        conv.context = ctx
        if unclear >= 2:
            self._set_attention(case, AttentionReason.AI_FALLBACK)
        return [self._send_template(conv, shipment, case, "fallback_menu", lang)]