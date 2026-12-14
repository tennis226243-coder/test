"""無料データ（FRED・e-Stat・EDINET）のキーをアプリの画面から登録するための保存場所。

- キーの値はバックエンドのファイル（既定 ./data/free_keys.json、所有者だけが読める権限）にだけ保存する。
- 画面や API の応答、ログにはキーの値を一切出さない（「設定済みかどうか」だけを返す）。
- 環境変数に同じ名前が設定されていれば、そちらを優先する。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class KeyDef:
    name: str
    label: str
    secret: bool
    pattern: str  # 形式の確認（貼り付けの間違いを防ぐ）


KEYS: dict[str, KeyDef] = {k.name: k for k in [
    KeyDef("FRED_API_KEY", "FRED の API キー", True, r"[a-z0-9]{32}"),
    KeyDef("ESTAT_APP_ID", "e-Stat のアプリケーションID", True, r"[A-Za-z0-9]{20,64}"),
    KeyDef("EDINET_API_KEY", "EDINET の API キー", True, r"[A-Za-z0-9]{16,64}"),
    KeyDef("ESTAT_TABLES", "e-Stat の統計表", False, r"[A-Za-z0-9_:=,;]{1,1000}"),
]}


class KeyStore:
    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if k in KEYS and isinstance(v, str)}

    def _write(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".keys-")
        try:
            os.chmod(tmp, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def get(self, name: str) -> str | None:
        """値を返す（環境変数が優先）。バックエンドの取得処理だけが使う。"""
        return os.environ.get(name) or self._read().get(name) or None

    def where(self, name: str) -> str | None:
        if os.environ.get(name):
            return "env"
        return "app" if self._read().get(name) else None

    def set(self, name: str, value: str) -> None:
        kd = KEYS.get(name)
        if kd is None:
            raise KeyError(name)
        value = value.strip()
        if not re.fullmatch(kd.pattern, value):
            raise ValueError(f"{kd.label}の形式が正しくありません。コピーした内容を確認してください")
        with self._lock:
            data = self._read()
            data[name] = value
            self._write(data)

    def delete(self, name: str) -> None:
        if name not in KEYS:
            raise KeyError(name)
        with self._lock:
            data = self._read()
            if data.pop(name, None) is not None:
                self._write(data)

    def public_value(self, name: str) -> str | None:
        """秘密でない設定（統計表の指定）だけ値を返す。"""
        return None if KEYS[name].secret else self.get(name)
