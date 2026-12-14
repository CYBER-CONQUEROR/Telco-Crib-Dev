import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError, ClientError, ConnectionError as AWSConnectionError,
    HTTPClientError, IncompleteReadError,
)

from app.core.config import Settings
from app.core.exceptions import DatasetInvalid, SourceUnavailable
from app.utils.credentials import DATASET_LIMIT


@dataclass(frozen=True)
class SourceSnapshot:
    revision: str
    content: bytes


class SnapshotSource(Protocol):
    def fetch(self, revision: str | None) -> SourceSnapshot | None: ...


class S3Source:
    def __init__(self, settings: Settings, client=None):
        self.settings = settings
        self.client = client

    def get_client(self):
        if self.client is None:
            session = boto3.Session(
                profile_name=self.settings.aws_profile or None,
                region_name=self.settings.aws_region,
            )
            self.client = session.client("s3", config=Config(
                connect_timeout=3, read_timeout=5,
                retries={"mode": "standard", "total_max_attempts": 2},
            ))
        return self.client

    def fetch(self, revision: str | None) -> SourceSnapshot | None:
        try:
            conditional = {"IfNoneMatch": revision} if revision else {}
            result = self.get_client().get_object(
                Bucket=self.settings.s3_bucket_name,
                Key=self.settings.s3_auth_object_key,
                **conditional,
            )
            with result["Body"] as body:
                if result["ContentLength"] > DATASET_LIMIT:
                    raise DatasetInvalid
                content = body.read(DATASET_LIMIT + 1)
            if len(content) != result["ContentLength"]:
                raise SourceUnavailable("s3_incomplete_response", transient=True)
            return SourceSnapshot(result["ETag"], content)
        except ClientError as error:
            status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if status == 304 and revision:
                return None
            if status in {401, 403}:
                raise SourceUnavailable("s3_access_denied_or_object_missing") from None
            if status == 404:
                raise SourceUnavailable("s3_object_missing") from None
            if status == 429 or status >= 500:
                raise SourceUnavailable("s3_temporary_failure", transient=True) from None
            raise SourceUnavailable("s3_request_failed") from None
        except (AWSConnectionError, HTTPClientError, IncompleteReadError):
            raise SourceUnavailable("s3_connection_failure", transient=True) from None
        except BotoCoreError:
            raise SourceUnavailable("s3_configuration_or_credentials") from None


class LocalCsvSource:
    def __init__(self, path: Path):
        self.path = path

    def fetch(self, revision: str | None) -> SourceSnapshot | None:
        try:
            with self.path.open("rb") as stream:
                content = stream.read(DATASET_LIMIT + 1)
        except FileNotFoundError:
            raise SourceUnavailable("local_file_missing") from None
        except OSError:
            raise SourceUnavailable("local_file_unavailable", transient=True) from None
        if len(content) > DATASET_LIMIT:
            raise DatasetInvalid
        current = hashlib.sha256(content).hexdigest()
        return None if current == revision else SourceSnapshot(current, content)
