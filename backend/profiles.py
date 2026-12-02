"""Request-scoped SQLite workspaces shared by the hosted storage adapters."""

import hashlib
import sqlite3
import tempfile
from abc import ABC, abstractmethod
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path


CHANGED = "This profile changed in another request. Refresh the trial before trying again."


class ProfileError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Identity:
    subject: str
    email: str


class SnapshotStore(ABC):
    @abstractmethod
    def _download(self, key, database):
        """Download the current snapshot, returning its version or an absent marker."""

    @abstractmethod
    def _upload(self, key, snapshot, version):
        """Save only if the remote object still matches the version read."""

    @contextmanager
    def workspace(self, subject, *, write=False):
        if not isinstance(subject, str) or not subject.strip():
            raise ProfileError("A verified account is required.", 401)
        profile_id = hashlib.sha256(subject.encode("utf-8")).hexdigest()
        key = f"profiles/{profile_id}/trials.sqlite3"
        with tempfile.TemporaryDirectory(prefix="nevron-profile-") as directory:
            folder = Path(directory)
            database = folder / "trials.sqlite3"
            version = self._download(key, database)
            yield folder
            if write:
                if not database.is_file():
                    raise ProfileError("The trial database could not be saved.", 500)
                snapshot = folder / "snapshot.sqlite3"
                # Include committed pages that are still in a WAL sidecar.
                with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(snapshot)) as target:
                    source.backup(target)
                self._upload(key, snapshot, version)
