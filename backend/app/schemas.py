from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.limits import MAX_AMOUNT_PAISE

Language = Literal["hi-IN", "ta-IN", "en-IN"]
IdempotencyKey = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Paise = Annotated[int, Field(gt=0, le=MAX_AMOUNT_PAISE)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProcessRequest(StrictModel):
    text: str = Field(min_length=1, max_length=500)
    confidence: float = Field(default=1.0, ge=0, le=1)
    language: Language = "hi-IN"


class ResolveRequest(StrictModel):
    idempotency_key: IdempotencyKey
    customer_id: int | None = Field(default=None, gt=0)
    create_customer: bool = False
    customer_phone: str | None = Field(default=None, max_length=20)
    amounts: dict[int, Paise] = Field(default_factory=dict)


class CommitRequest(StrictModel):
    idempotency_key: IdempotencyKey
    acknowledge_advance: bool = False


class CancelRequest(StrictModel):
    idempotency_key: IdempotencyKey


class SpeakRequest(StrictModel):
    text: str = Field(min_length=1, max_length=500)
    language: Language = "hi-IN"


class CustomerCreate(StrictModel):
    name: str = Field(min_length=1, max_length=60)
    phone: str | None = Field(default=None, max_length=20)
    house: str | None = Field(default=None, max_length=20)
    tag: str | None = Field(default=None, max_length=30)
    is_doorstep: bool = False


class CustomerUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    phone: str | None = Field(default=None, max_length=20)
    house: str | None = Field(default=None, max_length=20)
    tag: str | None = Field(default=None, max_length=30)
    is_doorstep: bool | None = None


class ItemUpdate(StrictModel):
    unit_price_paise: Paise | None = None
    cost_price_paise: Annotated[int, Field(ge=0, le=MAX_AMOUNT_PAISE)] | None = None


class PinChange(StrictModel):
    new_pin: str = Field(pattern=r"^\d{4}$")


class UpiUpdate(StrictModel):
    upi_id: str = Field(pattern=r"^[A-Za-z0-9._-]{2,256}@[A-Za-z]{2,64}$")
