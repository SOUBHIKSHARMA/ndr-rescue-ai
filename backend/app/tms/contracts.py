"""Pydantic v2 models matching the verified TMS sandbox contract (docs/tms-contract.md)."""
from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, Field


class _TmsModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class NdrCustomer(_TmsModel):
    name: str | None = Field(default=None, repr=False)
    phone: str | None = Field(default=None, repr=False)
    preferred_language: str | None = None


class NdrAddress(_TmsModel):
    line1: str | None = Field(default=None, repr=False)
    city: str | None = Field(default=None, repr=False)
    pincode: str | None = Field(default=None, repr=False)


class NdrItem(_TmsModel):
    sku: str | None = None
    name: str | None = None
    qty: int | None = None


class NdrRecord(_TmsModel):
    ndr_id: str
    awb: str
    brand: str | None = None
    reason_code: str
    courier_remark: str | None = None
    attempt_no: int | None = None
    attempted_at: datetime | None = None
    payment_mode: str | None = None
    cod_amount: int | None = None
    customer: NdrCustomer = Field(repr=False)
    address: NdrAddress = Field(repr=False)
    items: list[NdrItem] = Field(default_factory=list)


class NdrPage(_TmsModel):
    data: list[NdrRecord]
    per_page: int
    total: int
    next_page: int | None = None


class NextAttempt(_TmsModel):
    date: date
    slot: str


class ShipmentAddress(_TmsModel):
    line1: str | None = Field(default=None, repr=False)
    city: str | None = Field(default=None, repr=False)
    pincode: str | None = Field(default=None, repr=False)


class TimelineEvent(_TmsModel):
    at: str
    event: str
    detail: str | None = None


class ShipmentSummary(_TmsModel):
    awb: str
    status: str
    next_attempt: NextAttempt | None = None
    address: ShipmentAddress | None = Field(default=None, repr=False)
    payment_mode: str | None = None
    payment_link: str | None = Field(default=None, repr=False)
    opted_out: bool
    brand: str | None = None
    cod_amount: int | None = None
    timeline: list[TimelineEvent] = Field(default_factory=list)


class PincodeResult(_TmsModel):
    pincode: str
    valid: bool
    serviceable: bool

    @property
    def ok(self) -> bool:
        return self.valid and self.serviceable


class ErrorDetail(_TmsModel):
    code: str
    message: str


class ErrorBody(_TmsModel):
    error: ErrorDetail