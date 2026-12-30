"""Backups in S3. Off unless DIPLOMACY_BACKUP_BUCKET names a bucket.

Credentials come from the usual AWS places: a server's role, or AWS_PROFILE.
"""

import os
from functools import lru_cache
from pathlib import Path

BUCKET_VARIABLE = "DIPLOMACY_BACKUP_BUCKET"
CONNECT_SECONDS = 10


class OffsiteError(Exception):
    """S3 couldn't be used; the message says why."""


def bucket():
    return os.environ.get(BUCKET_VARIABLE) or None


@lru_cache(maxsize=1)
def _client():
    import boto3
    from botocore.config import Config

    return boto3.client("s3", config=Config(connect_timeout=CONNECT_SECONDS))


def _call(operation, **arguments):
    from boto3.exceptions import Boto3Error
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        return operation(_client())(Bucket=bucket(), **arguments)
    except (Boto3Error, BotoCoreError, ClientError) as error:
        raise OffsiteError(f"S3 bucket {bucket()}: {error}") from error


def _key(db_path, name):
    return f"{Path(db_path).stem}/{name}"


def names(db_path):
    """Names of this game's backups in the bucket."""
    prefix, found, more = _key(db_path, ""), set(), {}
    while True:
        page = _call(lambda s3: s3.list_objects_v2, Prefix=prefix, **more)
        found |= {item["Key"].removeprefix(prefix) for item in page.get("Contents", [])}
        if not page["IsTruncated"]:
            return found
        more = {"ContinuationToken": page["NextContinuationToken"]}


def upload(db_path, path):
    with open(path, "rb") as body:
        _call(lambda s3: s3.put_object, Key=_key(db_path, path.name), Body=body)


def download(db_path, name, path):
    _call(lambda s3: s3.download_file, Key=_key(db_path, name), Filename=str(path))
