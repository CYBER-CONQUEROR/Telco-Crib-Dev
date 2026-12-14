import hashlib
import shutil
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.services.s3_service import S3Source


@dataclass(frozen=True)
class FinancialObject:
    key: str
    etag: str
    size: int
    modified: str
    version_id: str | None = None

    def fingerprint(self, configuration: str) -> str:
        return hashlib.sha256(repr((asdict(self), configuration)).encode()).hexdigest()


class S3FinancialSource:
    def __init__(self, settings, client=None):
        self.reader = S3Source(settings, client)
        self.bucket = settings.s3_bucket_name

    def list(self, prefix: str):
        pages = self.reader.get_client().get_paginator("list_objects_v2")
        for page in pages.paginate(Bucket=self.bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                yield FinancialObject(
                    item["Key"], item["ETag"], item["Size"], item["LastModified"].isoformat()
                )

    def download(self, source: FinancialObject, target: Path) -> str | None:
        result = self.reader.get_client().get_object(
            Bucket=self.bucket, Key=source.key, IfMatch=source.etag,
        )
        count = 0
        with closing(result["Body"]) as body, target.open("wb") as output:
            for chunk in body.iter_chunks(chunk_size=1024 * 1024):
                count += len(chunk)
                if count > source.size:
                    raise OSError("Unexpected object size.")
                output.write(chunk)
        if count != source.size or result["ETag"] != source.etag:
            raise OSError("Object changed during synchronization.")
        return result.get("VersionId")


class SyntheticFinancialSource:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()

    def list(self, prefix: str):
        # Synthetic mode uses the same key layout as S3.
        for file in (self.directory / prefix.rstrip("/")).glob("*"):
            if not file.is_file() or file.is_symlink():
                continue
            stat = file.stat()
            yield FinancialObject(
                file.relative_to(self.directory).as_posix(), str(stat.st_mtime_ns),
                stat.st_size, datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
            )

    def download(self, source: FinancialObject, target: Path) -> None:
        file = self.directory / source.key
        if not file.resolve().is_relative_to(self.directory) or file.is_symlink():
            raise OSError("Invalid synthetic source path.")
        before = file.stat()
        if str(before.st_mtime_ns) != source.etag or before.st_size != source.size:
            raise OSError("Synthetic source changed.")
        shutil.copyfile(file, target)
        after = file.stat()
        if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
            raise OSError("Synthetic source changed.")
