"""通知の保存（重複防止つき）。"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Notification

TYPES = {
    "new_candidate": "新しい候補", "entry_ready": "エントリー条件成立", "take_profit": "利確価格に到達",
    "stop_loss": "損切価格に到達", "volume_surge": "出来高急増", "price_spike": "急騰・急落",
    "signal_invalidated": "シグナル無効化",
}


@dataclass
class NewNotice:
    dedupe_key: str
    type: str
    code: str | None
    title: str
    body: str


def save_notices(db: Session, notices: list[NewNotice], enabled: dict[str, bool]) -> list[Notification]:
    """同じ dedupe_key の通知は保存しない。設定で無効な種類も保存しない。"""
    created: list[Notification] = []
    for n in notices:
        if not enabled.get(n.type, True):
            continue
        if db.scalar(select(Notification.id).where(Notification.dedupe_key == n.dedupe_key)):
            continue
        row = Notification(dedupe_key=n.dedupe_key, type=n.type, code=n.code, title=n.title, body=n.body)
        db.add(row)
        try:
            db.commit()
        except IntegrityError:  # 同時に保存された場合
            db.rollback()
            continue
        created.append(row)
    return created


def to_dict(n: Notification) -> dict:
    from app.db.repo import aware
    return {"id": n.id, "type": n.type, "type_name": TYPES.get(n.type, n.type), "code": n.code,
            "title": n.title, "body": n.body, "created_at": aware(n.created_at).isoformat(), "read": n.read}
