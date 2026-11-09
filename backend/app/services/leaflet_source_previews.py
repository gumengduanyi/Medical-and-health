import threading
import time
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class LeafletSourcePreview:
    preview_id: str
    owner_id: str
    identity: dict[str, str]
    source_url: str
    source_title: str
    content_type: str
    content_hash: str
    identity_status: str
    matched_fields: list[str]
    missing_fields: list[str]
    conflicting_fields: list[str]
    sections: dict[str, str]
    expires_at: float


class LeafletSourcePreviewStore:
    def __init__(self, ttl_seconds: int = 900, capacity: int = 100):
        self.ttl_seconds = ttl_seconds
        self.capacity = capacity
        self._lock = threading.Lock()
        self._items: dict[str, LeafletSourcePreview] = {}

    def remember(self, *, owner_id: str, identity: dict[str, str], source_url: str,
                 source_title: str, content_type: str, content_hash: str,
                 identity_status: str, matched_fields: list[str], missing_fields: list[str],
                 conflicting_fields: list[str], sections: dict[str, str]) -> LeafletSourcePreview:
        with self._lock:
            now = time.monotonic()
            self._items = {key: item for key, item in self._items.items() if item.expires_at > now}
            while len(self._items) >= self.capacity:
                self._items.pop(next(iter(self._items)))
            preview = LeafletSourcePreview(
                preview_id=uuid.uuid4().hex,
                owner_id=owner_id,
                identity=dict(identity),
                source_url=source_url,
                source_title=source_title,
                content_type=content_type,
                content_hash=content_hash,
                identity_status=identity_status,
                matched_fields=list(matched_fields),
                missing_fields=list(missing_fields),
                conflicting_fields=list(conflicting_fields),
                sections=dict(sections),
                expires_at=now + self.ttl_seconds,
            )
            self._items[preview.preview_id] = preview
            return preview

    def resolve(self, preview_id: str, owner_id: str, identity: dict[str, str], content_hash: str) -> LeafletSourcePreview:
        with self._lock:
            preview = self._items.get(preview_id)
            if not preview or preview.expires_at <= time.monotonic() or preview.owner_id != owner_id:
                raise ValueError("说明书预览已过期或不属于当前账号，请重新读取来源")
            if preview.identity != identity or preview.content_hash != content_hash:
                raise ValueError("药品身份或来源版本与预览时不一致，请重新读取并核对")
            return preview

    def remove(self, preview_id: str) -> None:
        with self._lock:
            self._items.pop(preview_id, None)


source_preview_store = LeafletSourcePreviewStore()
