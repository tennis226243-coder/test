"""よく使う DB 操作。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.risk import TradeLite
from app.core.settings_model import Settings
from app.db.models import AppSettings, Trade


def get_settings(db: Session) -> Settings:
    row = db.get(AppSettings, 1)
    if row is None:
        s = Settings()
        db.add(AppSettings(id=1, data=s.model_dump()))
        try:
            db.commit()
        except IntegrityError:  # 同時に初回の読み込みが走り、ほかの処理が先に作った
            db.rollback()
            row = db.get(AppSettings, 1)
            if row is None:
                raise
            return Settings.model_validate(row.data)
        return s
    return Settings.model_validate(row.data)


def save_settings(db: Session, s: Settings) -> Settings:
    row = db.get(AppSettings, 1)
    if row is None:
        db.add(AppSettings(id=1, data=s.model_dump()))
    else:
        row.data = s.model_dump()
    db.commit()
    return s


def trade_lites(db: Session) -> list[TradeLite]:
    rows = db.scalars(select(Trade)).all()
    return [TradeLite(_aware(t.opened_at), _aware(t.closed_at) if t.closed_at else None, t.pnl,
                      t.entry_price * t.shares) for t in rows]


def _aware(dt: datetime) -> datetime:
    """SQLite はタイムゾーンを保存しないため、UTC として扱う。"""
    from datetime import timezone

    from app.data.market import JST
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(JST)


aware = _aware
