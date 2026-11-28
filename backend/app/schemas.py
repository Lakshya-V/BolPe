from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.limits import MAX_AMOUNT_PAISE, MAX_QUANTITY_MILLI

Language = Literal["hi-IN", "ta-IN", "en-IN"]
VoiceGender = Literal["female", "male"]
PreferredLanguage = Literal["auto", "en-IN", "hi-IN", "ta-IN"]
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
    voice_gender: VoiceGender | None = None  # defaults to the shop setting


class ReplyRequest(StrictModel):
    text: str = Field(min_length=1, max_length=200)


class CashDraftRequest(StrictModel):
    item_id: int | None = Field(default=None, gt=0)
    quantity_milli: int | None = Field(default=None, gt=0, le=MAX_QUANTITY_MILLI)
    amount_paise: Paise | None = None

    @model_validator(mode="after")
    def _needs_item_or_amount(self):
        if self.item_id is None and self.amount_paise is None:
            raise ValueError("Choose an item or enter an amount")
        if self.item_id is None and self.quantity_milli is not None:
            raise ValueError("Quantity needs an item")
        return self


class VoiceSettings(StrictModel):
    voice_gender: VoiceGender | None = None
    preferred_language: PreferredLanguage | None = None

    @model_validator(mode="after")
    def _needs_a_change(self):
        if self.voice_gender is None and self.preferred_language is None:
            raise ValueError("Nothing to change")
        return self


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
