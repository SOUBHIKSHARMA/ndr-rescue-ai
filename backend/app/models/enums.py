"""Fixed vocabularies used across the database. Stored as text with a CHECK constraint."""
from enum import StrEnum


class DataSource(StrEnum):
    TMS = "TMS"          # Real TMS tenant (our sandbox tenant or an evaluator's). Only source allowed to write.
    DEMO = "DEMO"        # Offline demo data. Never written to the TMS.
    HARNESS = "HARNESS"  # Local eval harness (300 gold conversations). Never written to the TMS.


class ReasonCode(StrEnum):
    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"
    COD_NOT_READY = "COD_NOT_READY"
    OTHER = "OTHER"


class CaseStatus(StrEnum):
    NEW = "NEW"
    NOT_CONTACTABLE = "NOT_CONTACTABLE"
    CONTACTED = "CONTACTED"
    REMINDED = "REMINDED"
    ENGAGED = "ENGAGED"
    OUTCOME_COMMITTED = "OUTCOME_COMMITTED"
    SYNCED = "SYNCED"
    WRITEBACK_FAILED = "WRITEBACK_FAILED"
    NO_RESPONSE = "NO_RESPONSE"
    CLOSED_ABUSIVE = "CLOSED_ABUSIVE"
    ESCALATED = "ESCALATED"
    OPTED_OUT = "OPTED_OUT"


class AttentionReason(StrEnum):
    NO_RESPONSE = "NO_RESPONSE"
    CLOSED_ABUSIVE = "CLOSED_ABUSIVE"
    ESCALATED_HUMAN = "ESCALATED_HUMAN"
    ESCALATED_COMPLAINT = "ESCALATED_COMPLAINT"
    PINCODE_UNRESOLVED = "PINCODE_UNRESOLVED"
    WRITEBACK_FAILED = "WRITEBACK_FAILED"
    OPT_OUT_SYNC_FAILED = "OPT_OUT_SYNC_FAILED"
    AI_FALLBACK = "AI_FALLBACK"


class Language(StrEnum):
    EN = "en"
    HI = "hi"
    HINGLISH = "hinglish"
    TA = "ta"
    BN = "bn"
    MR = "mr"
    TE = "te"


class Channel(StrEnum):
    SIMULATED = "SIMULATED"
    EVAL_API = "EVAL_API"
    HARNESS = "HARNESS"


class ConversationMode(StrEnum):
    AI = "AI"
    HUMAN = "HUMAN"


class ConversationStage(StrEnum):
    OPENING_SENT = "OPENING_SENT"
    AWAITING_REPLY = "AWAITING_REPLY"
    NEGOTIATING = "NEGOTIATING"
    COLLECTING_ADDRESS = "COLLECTING_ADDRESS"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    CLOSED = "CLOSED"


class MessageDirection(StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


class MessageSender(StrEnum):
    CUSTOMER = "CUSTOMER"
    AI = "AI"
    OPERATOR = "OPERATOR"
    SYSTEM = "SYSTEM"


class ResponseKind(StrEnum):
    OPENING = "OPENING"
    REMINDER = "REMINDER"
    CLARIFY = "CLARIFY"
    CONFIRM = "CONFIRM"
    REDIRECT = "REDIRECT"
    NO_PROMISE = "NO_PROMISE"
    CLOSE_POLITELY = "CLOSE_POLITELY"
    OPT_OUT_CONFIRM = "OPT_OUT_CONFIRM"
    ADDRESS_ASK = "ADDRESS_ASK"
    PINCODE_REJECT = "PINCODE_REJECT"
    HANDOFF = "HANDOFF"
    OPERATOR = "OPERATOR"
    FALLBACK = "FALLBACK"


class OutcomeType(StrEnum):
    RESCHEDULE = "RESCHEDULE"
    ADDRESS_UPDATE = "ADDRESS_UPDATE"
    PREPAID_SWITCH = "PREPAID_SWITCH"
    RTO = "RTO"
    OPTED_OUT = "OPTED_OUT"
    NO_RESPONSE = "NO_RESPONSE"
    CLOSED_ABUSIVE = "CLOSED_ABUSIVE"
    ESCALATED = "ESCALATED"


class OutcomeStatus(StrEnum):
    PROPOSED = "PROPOSED"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    COMMITTED = "COMMITTED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class DecisionSource(StrEnum):
    AI = "AI"
    OPERATOR = "OPERATOR"
    SYSTEM = "SYSTEM"


class WritebackAction(StrEnum):
    REATTEMPT = "REATTEMPT"
    ADDRESS = "ADDRESS"
    PAYMENT_MODE = "PAYMENT_MODE"
    RTO = "RTO"
    OPT_OUT = "OPT_OUT"


class WritebackStatus(StrEnum):
    PENDING = "PENDING"
    IN_FLIGHT = "IN_FLIGHT"
    SUCCEEDED = "SUCCEEDED"
    RETRY_SCHEDULED = "RETRY_SCHEDULED"
    FAILED = "FAILED"
    DEAD = "DEAD"
    SIMULATED = "SIMULATED"


class EventActor(StrEnum):
    SYSTEM = "SYSTEM"
    AI = "AI"
    CUSTOMER = "CUSTOMER"
    OPERATOR = "OPERATOR"
    TMS = "TMS"
    SIMULATOR = "SIMULATOR"


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"