"""Exercise S3's create/update conditions, recovery, and per-user trial history."""

import hashlib
import io
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from backend.aws_profiles import S3ProfileStore
from backend.profiles import ProfileError


class S3Error(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


class MemoryS3:
    def __init__(self):
        self.objects = {}
        self.fail_after_write = False

    def get_object(self, *, Bucket, Key):
        obj = self.head_object(Bucket=Bucket, Key=Key)
        return {"ETag": obj["ETag"], "Body": io.BytesIO(obj["data"])}

    def head_object(self, *, Bucket, Key):
        try:
            return self.objects[Bucket, Key]
        except KeyError:
            raise S3Error("NoSuchKey") from None

    def put_object(self, *, Bucket, Key, Body, Metadata, ContentType, IfMatch=None, IfNoneMatch=None):
        obj = self.objects.get((Bucket, Key))
        if IfNoneMatch == "*" and obj is not None:
            raise S3Error("PreconditionFailed")
        if IfMatch is not None:
            if obj is None:
                raise S3Error("NoSuchKey")
            if obj["ETag"] != IfMatch:
                raise S3Error("PreconditionFailed")
        if (IfNoneMatch == "*") == (IfMatch is not None):
            raise AssertionError("Exactly one version condition is required")
        data = Body.read()
        tag = '"' + hashlib.sha256(data).hexdigest() + '"'
        self.objects[Bucket, Key] = {"ETag": tag, "data": data, "Metadata": Metadata}
        if self.fail_after_write:
            raise TimeoutError("PUT succeeded but the acknowledgment was lost")


def append(folder, value):
    with closing(sqlite3.connect(folder / "trials.sqlite3")) as db:
        db.execute("CREATE TABLE IF NOT EXISTS results(value)")
        db.execute("INSERT INTO results VALUES (?)", (value,))
        db.commit()


def rows(folder):
    with closing(sqlite3.connect(folder / "trials.sqlite3")) as db:
        return [row[0] for row in db.execute("SELECT value FROM results ORDER BY rowid")]


class S3ProfileTests(unittest.TestCase):
    def setUp(self):
        self.client = MemoryS3()
        self.store = S3ProfileStore(self.client, "private-bucket")

    def test_profiles_reopen_across_instances_and_empty_reads_do_not_write(self):
        with self.store.workspace("other/../subject") as empty:
            self.assertFalse((empty / "trials.sqlite3").exists())
            append(empty, "read-side change")
        self.assertFalse(empty.exists())
        self.assertFalse(self.client.objects)
        with self.store.workspace("alice", write=True) as folder:
            append(folder, "saved")
        with self.assertRaises(ValueError), self.store.workspace("alice", write=True) as failed:
            append(failed, "request failed")
            raise ValueError("aborted")
        new_worker = S3ProfileStore(self.client, "private-bucket")
        with new_worker.workspace("alice") as folder:
            self.assertEqual(rows(folder), ["saved"])
        with new_worker.workspace("other/../subject") as folder:
            self.assertFalse((folder / "trials.sqlite3").exists())
        self.assertEqual(len(self.client.objects), 1)
        _, key = next(iter(self.client.objects))
        self.assertRegex(key, r"^profiles/[0-9a-f]{64}/trials\.sqlite3$")

    def test_overlapping_first_and_later_writes_require_a_fresh_snapshot_for_retry(self):
        for existing in (False, True):
            subject = str(existing)
            expected = []
            if existing:
                with self.store.workspace(subject, write=True) as folder:
                    append(folder, "old")
                expected.append("old")
            with self.assertRaises(ProfileError) as conflict:
                with self.store.workspace(subject, write=True) as stale:
                    append(stale, "mine")
                    with self.store.workspace(subject, write=True) as current:
                        append(current, "theirs")
            self.assertEqual(conflict.exception.status, 409)
            with self.store.workspace(subject, write=True) as retried:
                self.assertEqual(rows(retried), expected + ["theirs"])
                append(retried, "mine")
            with self.store.workspace(subject) as stored:
                self.assertEqual(rows(stored), expected + ["theirs", "mine"])

    def test_a_lost_success_response_is_confirmed_without_double_applying(self):
        self.client.fail_after_write = True
        with self.store.workspace("one", write=True) as folder:
            append(folder, "first")
        with self.store.workspace("one", write=True) as folder:
            append(folder, "second")
        with self.store.workspace("one") as folder:
            self.assertEqual(rows(folder), ["first", "second"])

    def test_committed_sqlite_journal_pages_survive_a_cold_start(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "trials.sqlite3"
            with closing(sqlite3.connect(database)) as source:
                source.execute("PRAGMA journal_mode=WAL")
                source.execute("CREATE TABLE results(value)")
                source.execute("INSERT INTO results VALUES ('committed')")
                source.commit()
                with self.store.workspace("one", write=True) as folder:
                    for filename in ("trials.sqlite3", "trials.sqlite3-wal"):
                        shutil.copyfile(database.parent / filename, folder / filename)
        with S3ProfileStore(self.client, "private-bucket").workspace("one") as folder:
            self.assertEqual(rows(folder), ["committed"])

    def test_deleted_or_unwritable_snapshot_cannot_overwrite_another_run(self):
        with self.store.workspace("one", write=True) as seed:
            append(seed, "seed")
        with self.assertRaises(ProfileError) as stale:
            with self.store.workspace("one", write=True) as before_deletion:
                append(before_deletion, "outdated")
                self.client.objects.clear()
        self.assertEqual(stale.exception.status, 409)
        for error_code, expected_status in (("ConditionalRequestConflict", 409), ("AccessDenied", 503)):
            client = Mock(wraps=self.client)
            client.put_object.side_effect = S3Error(error_code)
            with self.assertRaises(ProfileError) as error, S3ProfileStore(client, "b").workspace("u", write=True) as folder:
                append(folder, "unconfirmed")
            self.assertEqual(error.exception.status, expected_status)
            self.assertFalse(folder.exists())

    def test_forbidden_missing_bucket_and_incomplete_body_do_not_create_empty_profiles(self):
        for error_code in ("AccessDenied", "NoSuchBucket", "SlowDown"):
            client = Mock()
            client.get_object.side_effect = S3Error(error_code)
            with self.assertRaises(ProfileError) as error, S3ProfileStore(client, "b").workspace("u", write=True):
                self.fail("Unexpected empty profile")
            self.assertEqual(error.exception.status, 503)
            client.put_object.assert_not_called()
        body = Mock()
        body.read.side_effect = ConnectionError("interrupted download")
        client = Mock()
        client.get_object.return_value = {"ETag": '"v1"', "Body": body}
        with self.assertRaises(ProfileError) as error, S3ProfileStore(client, "b").workspace("u", write=True):
            self.fail("Unexpected incomplete profile")
        self.assertEqual(error.exception.status, 503)
        body.close.assert_called_once()
        client.put_object.assert_not_called()

    def test_botocore_accepts_the_wire_parameters_without_an_aws_account(self):
        try:
            import boto3
            from botocore.stub import ANY, Stubber
        except ImportError:
            self.skipTest("Install the AWS hosting dependency to check the SDK request schema")
        client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="testing", aws_secret_access_key="testing")
        store = S3ProfileStore(client, "private-bucket")
        key = "profiles/" + hashlib.sha256(b"alice").hexdigest() + "/trials.sqlite3"
        location = {"Bucket": "private-bucket", "Key": key}
        put = {**location, "Body": ANY, "ContentType": "application/vnd.sqlite3", "Metadata": {"write-id": ANY}}
        with Stubber(client) as stub:
            stub.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404,
                                  expected_params=location)
            stub.add_response("put_object", {}, {**put, "IfNoneMatch": "*"})
            with store.workspace("alice", write=True) as folder:
                append(folder, 1)
                content = (folder / "trials.sqlite3").read_bytes()
            stub.add_response("get_object", {"ETag": '"v1"', "Body": io.BytesIO(content)}, location)
            stub.add_response("put_object", {}, {**put, "IfMatch": '"v1"'})
            with store.workspace("alice", write=True) as folder:
                append(folder, 2)
            stub.assert_no_pending_responses()
