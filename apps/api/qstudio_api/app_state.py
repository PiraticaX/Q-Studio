"""Process-wide singletons initialised by the application factory."""
from __future__ import annotations

from .config import Settings
from .services.storage import ObjectStore, make_store

_store: ObjectStore | None = None
_settings: Settings | None = None


def init(settings: Settings) -> None:
    global _store, _settings
    _settings = settings
    _store = make_store(settings)


def object_store() -> ObjectStore:
    if _store is None:
        raise RuntimeError("object store not initialised")
    return _store
