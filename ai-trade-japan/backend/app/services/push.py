"""Web Push の送信。VAPID 鍵が未設定なら送信しない（アプリ内の通知一覧には残る）。"""
from __future__ import annotations

import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Config
from app.db.models import Notification, PushSubscription

log = logging.getLogger(__name__)


class PushSender:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.vapid_public_key and self.cfg.vapid_private_key)

    def send(self, db: Session, notices: list[Notification]) -> int:
        if not self.enabled or not notices:
            return 0
        from pywebpush import WebPushException, webpush
        sent = 0
        subs = db.scalars(select(PushSubscription)).all()
        for n in notices:
            payload = json.dumps({"title": n.title, "body": n.body,
                                  "url": f"/analysis/{n.code}" if n.code else "/notifications",
                                  "tag": n.dedupe_key}, ensure_ascii=False)
            for s in subs:
                try:
                    webpush({"endpoint": s.endpoint, "keys": {"p256dh": s.p256dh, "auth": s.auth}},
                            payload, vapid_private_key=self.cfg.vapid_private_key,
                            vapid_claims={"sub": self.cfg.vapid_subject}, timeout=10)
                    sent += 1
                except WebPushException as e:
                    status = getattr(e.response, "status_code", None)
                    if status in (404, 410):  # 期限切れの購読は削除
                        db.delete(s)
                        db.commit()
                    else:
                        log.warning("Web Push の送信に失敗しました: %s", status)
        return sent
