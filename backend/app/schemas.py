from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.limits import MAX_AMOUNT_PAISE, MAX_QUANTITY_MILLI, MAX_STOCK_MILLI
from app.offers import clean_text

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
    speak: bool = False  # also return the reply's audio (audio_base64 / audio_mime), saving a /speak call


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


class ChooseRequest(ReplyRequest):
    customer_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=10)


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


StockLevel = Annotated[int, Field(ge=0, le=MAX_STOCK_MILLI)]


class ItemUpdate(StrictModel):
    unit_price_paise: Paise | None = None
    cost_price_paise: Annotated[int, Field(ge=0, le=MAX_AMOUNT_PAISE)] | None = None
    stock_milli: StockLevel | None = None  # explicit null stops tracking
    low_stock_threshold_milli: StockLevel | None = None
    add_stock_milli: Annotated[int, Field(gt=0, le=MAX_STOCK_MILLI)] | None = None

    @model_validator(mode="after")
    def _consistent_stock_change(self):
        sent = self.model_fields_set
        if "add_stock_milli" in sent and (self.add_stock_milli is None or "stock_milli" in sent):
            raise ValueError("Send either add_stock_milli or stock_milli")
        if "low_stock_threshold_milli" in sent and self.low_stock_threshold_milli is None:
            raise ValueError("Low-stock threshold cannot be empty")
        return self


class OfferRequest(StrictModel):
    template: Literal["festival", "weekend", "new_stock", "item"]
    occasion: str | None = Field(default=None, max_length=40)
    discount_percent: int | None = Field(default=None, ge=1, le=90)
    discount_text: str | None = Field(default=None, max_length=40)  # wins over discount_percent
    item_name: str | None = Field(default=None, max_length=40)
    language: Literal["hi-IN", "en-IN"] = "hi-IN"

    @model_validator(mode="after")
    def _meaningful_offer(self):
        text = clean_text(self.discount_text)
        if text and text.replace(".", "", 1).isdigit():
            raise ValueError("Say what the number means, for example 10% or ₹5 off")
        if self.template == "item" and not (clean_text(self.item_name) or text or self.discount_percent):
            raise ValueError("An item offer needs an item or a discount")
        return self


class PinChange(StrictModel):
    new_pin: str = Field(pattern=r"^\d{4}$")


class ProfileUpdate(StrictModel):
    shop_name: str = Field(min_length=1, max_length=60)
    owner_name: str = Field(min_length=1, max_length=60)

    @field_validator("shop_name", "owner_name")
    @classmethod
    def _single_printable_line(cls, value: str) -> str:
        # These names go into WhatsApp messages and the UPI QR.
        text = clean_text(value)
        if text is None:
            raise ValueError("Name cannot be blank")
        return text


class UpiUpdate(StrictModel):
    upi_id: str = Field(pattern=r"^[A-Za-z0-9._-]{2,256}@[A-Za-z]{2,64}$")
