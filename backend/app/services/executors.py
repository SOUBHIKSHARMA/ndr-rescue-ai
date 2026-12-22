"""Action executor interface + S5 SimulatedExecutor (never writes to the TMS)."""
from dataclasses import dataclass
from typing import Protocol

from app.models.enums import WritebackAction
from app.models.shipments import NdrCase


@dataclass(frozen=True)
class ExecutionResult:
    succeeded: bool
    payment_link: str | None = None
    error_code: str | None = None


class ActionExecutor(Protocol):
    def execute(self, case: NdrCase, action: WritebackAction, payload: dict) -> ExecutionResult: ...


class SimulatedExecutor:
    """Offline executor for DEMO/HARNESS data and tests. Always succeeds without touching the TMS."""

    def __init__(self, *, should_succeed: bool = True, payment_link: str | None = None, error_code: str | None = None) -> None:
        self.should_succeed = should_succeed
        self.payment_link = payment_link
        self.error_code = error_code
        self.calls: list[tuple[WritebackAction, dict]] = []

    def execute(self, case: NdrCase, action: WritebackAction, payload: dict) -> ExecutionResult:
        self.calls.append((action, dict(payload)))
        return ExecutionResult(
            succeeded=self.should_succeed,
            payment_link=self.payment_link if action == WritebackAction.PAYMENT_MODE else None,
            error_code=self.error_code,
        )