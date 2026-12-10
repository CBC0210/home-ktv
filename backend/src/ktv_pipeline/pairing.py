"""電視播放器的掃碼配對：已加入房間的手機核准後，電視取得 player 憑證。

流程：
1. 電視 create() 拿到公開的 6 碼配對碼（放進 QR Code）與不公開的 secret。
2. 已加入同一房間的手機用配對碼 approve()。
3. 電視以 code + secret 輪詢 claim()；核准後領到一次憑證，配對隨即作廢。

只有持有 secret 的電視能領取，所以看到 QR Code 的人無法拿走憑證。
配對存在記憶體：後端是單一 worker（--workers 1），而且配對只活幾分鐘，
重啟後電視會自動重新產生一組。
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

PAIRING_TTL_SEC = 300
MAX_ACTIVE = 200
_CODE_RE = re.compile(r"^\d{6}$")


@dataclass
class _Pairing:
    room_id: str
    secret_hash: str
    expires_at: float
    approved: bool = False


class PairingStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic, ttl: int = PAIRING_TTL_SEC):
        self._clock = clock
        self._ttl = ttl
        self._items: dict[str, _Pairing] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _hash(secret: str) -> str:
        return hashlib.sha256(secret.encode()).hexdigest()

    def _purge(self) -> None:
        now = self._clock()
        for code in [c for c, p in self._items.items() if p.expires_at <= now]:
            del self._items[code]

    def _get(self, room_id: str, code: str) -> Optional[_Pairing]:
        if not _CODE_RE.fullmatch(code):
            return None
        p = self._items.get(code)
        if p is None or p.room_id != room_id or p.expires_at <= self._clock():
            return None
        return p

    def create(self, room_id: str) -> tuple[str, str, int]:
        """Return (code, secret, expires_in_sec)."""
        with self._lock:
            self._purge()
            if len(self._items) >= MAX_ACTIVE:
                raise OverflowError("too many active pairings")
            while True:
                code = f"{secrets.randbelow(1_000_000):06d}"
                if code not in self._items:
                    break
            secret = secrets.token_urlsafe(32)
            self._items[code] = _Pairing(room_id, self._hash(secret), self._clock() + self._ttl)
            return code, secret, self._ttl

    def approve(self, room_id: str, code: str) -> bool:
        with self._lock:
            p = self._get(room_id, code)
            if p is None:
                return False
            p.approved = True
            return True

    def claim(self, room_id: str, code: str, secret: str) -> Optional[str]:
        """Return "pending" / "approved", or None when unknown or expired.

        Raises PermissionError on a wrong secret. "approved" consumes the
        pairing, so a token is issued at most once.
        """
        with self._lock:
            p = self._get(room_id, code)
            if p is None:
                return None
            if not hmac.compare_digest(p.secret_hash, self._hash(secret)):
                raise PermissionError("wrong pairing secret")
            if not p.approved:
                return "pending"
            del self._items[code]
            return "approved"


store = PairingStore()
