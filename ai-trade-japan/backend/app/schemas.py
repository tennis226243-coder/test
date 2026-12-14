"""API の入力の型と検証。"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CODE = r"^[0-9][0-9A-Z]{3}$"
CODE_RE = re.compile(CODE)


class WatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=CODE)
    note: str = Field("", max_length=200)


class TradeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=CODE)
    direction: Literal["buy", "sell"]
    entry_price: float = Field(gt=0, le=100_000_000)
    shares: int = Field(gt=0, le=10_000_000)
    opened_at: datetime | None = None
    signal_id: int | None = None
    mode: Literal["cautious", "aggressive"] | None = None
    planned_entry_low: float | None = Field(None, gt=0)
    planned_entry_high: float | None = Field(None, gt=0)
    planned_tp: float | None = Field(None, gt=0)
    planned_sl: float | None = Field(None, gt=0)
    note: str = Field("", max_length=500)

    @field_validator("shares")
    @classmethod
    def _lot(cls, v: int) -> int:
        if v % 100:
            raise ValueError("株数は100株単位で入力してください")
        return v


class TradeClose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exit_price: float = Field(gt=0, le=100_000_000)
    closed_at: datetime | None = None
    exit_reason: Literal["take_profit", "stop_loss", "manual"] = "manual"
    fee: float | None = Field(None, ge=0, le=1_000_000)


class ReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[int] = Field(default_factory=list, max_length=500)
    all: bool = False


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=10, max_length=200)
    auth: str = Field(min_length=10, max_length=100)


class PushOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(pattern=r"^https://", max_length=1000)


class PushIn(BaseModel):
    endpoint: str = Field(pattern=r"^https://", max_length=1000)
    keys: PushKeys


class BacktestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["cautious", "aggressive", "compare"]
    days: int = Field(5, ge=1, le=20)
    codes: list[str] | None = Field(None, max_length=50)


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    period_to: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
