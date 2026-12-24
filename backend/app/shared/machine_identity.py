"""The id of the machine running the app, kept in a small file in its data folder."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

from backend.app.core.config import settings


def machine_identity_path() -> Path:
    return Path(settings.MEDIA_DATA_DIR) / ".worker-machine-id"


def local_machine_id(*, create: bool = False) -> UUID | None:
    """This machine's id, or None when it has none yet and `create` is false."""
    path = machine_identity_path()
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="ascii") as stream:
                stream.write(str(uuid4()))
        except FileExistsError:
            pass
    elif not path.is_file():
        return None
    return UUID(path.read_text(encoding="ascii").strip())
