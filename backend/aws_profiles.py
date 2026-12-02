"""Keep one private SQLite snapshot per authenticated account in Amazon S3."""

import shutil
import uuid
from contextlib import closing

from .profiles import CHANGED, ProfileError, SnapshotStore


def _error_code(error):
    return getattr(error, "response", {}).get("Error", {}).get("Code")


class S3ProfileStore(SnapshotStore):
    def __init__(self, client, bucket_name):
        if not bucket_name:
            raise ValueError("Set the private S3 bucket for profiles.")
        self.client = client
        self.bucket_name = bucket_name

    @classmethod
    def from_bucket_name(cls, bucket_name):
        import boto3
        from botocore.config import Config

        config = Config(connect_timeout=5, read_timeout=30, retries={"mode": "standard", "total_max_attempts": 3})
        return cls(boto3.client("s3", config=config), bucket_name)

    def _download(self, key, database):
        try:
            obj = self.client.get_object(Bucket=self.bucket_name, Key=key)
            with closing(obj["Body"]) as body, database.open("wb") as output:
                version = obj["ETag"]
                if not version:
                    raise ValueError("The stored snapshot has no ETag.")
                shutil.copyfileobj(body, output, length=256 * 1024)
            return version
        except Exception as exc:
            if _error_code(exc) == "NoSuchKey":
                return None
            raise ProfileError("Profile storage is temporarily unavailable. Try again.", 503) from exc

    def _upload(self, key, snapshot, version):
        condition = {"IfNoneMatch": "*"} if version is None else {"IfMatch": version}
        write_id = uuid.uuid4().hex
        try:
            with snapshot.open("rb") as body:
                self.client.put_object(Bucket=self.bucket_name, Key=key, Body=body,
                                       ContentType="application/vnd.sqlite3",
                                       Metadata={"write-id": write_id}, **condition)
        except Exception as exc:
            # A PUT may have committed even when its response was lost. A retry
            # can then fail its own precondition. Confirm this exact save first.
            try:
                current = self.client.head_object(Bucket=self.bucket_name, Key=key)
                if current.get("Metadata", {}).get("write-id") == write_id:
                    return
            except Exception:
                pass
            code = _error_code(exc)
            if code in ("PreconditionFailed", "ConditionalRequestConflict", "412", "409"):
                raise ProfileError(CHANGED, 409) from exc
            if version is not None and code in ("NoSuchKey", "NotFound", "404"):
                raise ProfileError(CHANGED, 409) from exc
            raise ProfileError("Could not confirm that the profile was saved. Refresh the trial.", 503) from exc
