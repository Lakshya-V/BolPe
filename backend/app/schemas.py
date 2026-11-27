from typing import Literal

from pydantic import BaseModel, Field


class SetupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    pin: str = Field(pattern=r"^\d{4,12}$")


class LoginRequest(BaseModel):
    pin: str = Field(pattern=r"^\d{4,12}$")


class LedgerCreate(BaseModel):
    direction: Literal["in", "out"]
    amount_paise: int = Field(gt=0, le=100_000_000_000)
    description: str = Field(default="Khata entry", min_length=1, max_length=240)


class TranscriptRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=1000)


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    language: Literal["hi-IN", "ta-IN", "en-IN"] = "hi-IN"
