import uuid
from abc import ABC, abstractmethod
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Set

import boto3
from boto3.exceptions import S3UploadFailedError
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import (
    CONTENT_DISPOSITION_ATTACHMENT,
    ERROR_INVALID_PROJECT_ID,
    ERROR_S3_BUCKET_FAILED,
    ERROR_S3_CHUNK_PLAN,
    ERROR_S3_CHUNKED_UPLOAD_FAILED,
    ERROR_S3_DELETE_FAILED,
    ERROR_S3_DELETE_PROJECT_FAILED,
    ERROR_S3_GET_FAILED,
    ERROR_S3_PUT_FAILED,
    PROJECTS_DIR,
    S3_ADDRESSING_STYLE,
    S3_BUCKET_EXISTS_CODES,
    S3_FIRST_PART_NUMBER,
    S3_KEY_SEPARATOR,
    S3_MAX_ATTEMPTS,
    S3_MAX_PARTS,
    S3_MIN_PART_SIZE_BYTES,
    S3_NO_SUCH_UPLOAD_CODE,
    S3_REGION,
    S3_RETRY_MODE,
    S3_SERVICE_NAME,
    S3_SIGNATURE_VERSION,
    get_settings,
)

_S3_ERRORS = (BotoCoreError, ClientError, S3UploadFailedError)


class ObjectStorageError(Exception):
    pass


class ObjectStorage(ABC):
    """Durable per-project storage; S3ObjectStorage is the implementation.

    Keys are relative to the project, as stored in the database (e.g. proxy/proxy.mp4).
    LocalStorage stays as the workers' scratch area, because PyAV and yt-dlp need local files.
    """

    @abstractmethod
    def put_file(self, project_id: str, key: str, path: Path) -> None:
        """Store a local file, replacing any object with the same key."""

    @abstractmethod
    def put_stream(self, project_id: str, key: str, data: BinaryIO) -> None:
        """Store the content of an open file, replacing any object with the same key."""

    @abstractmethod
    def delete(self, project_id: str, key: str) -> None:
        """Remove an object of the project if it exists."""

    @abstractmethod
    def delete_project(self, project_id: str) -> None:
        """Remove every object of the project (US34)."""

    @abstractmethod
    def get_file(self, project_id: str, key: str, path: Path) -> None:
        """Copy an object to a local file."""

    @abstractmethod
    def start_chunked_upload(self, project_id: str, key: str) -> str:
        """Open an upload that arrives in chunks; returns the ID its chunks refer to."""

    @abstractmethod
    def put_chunk(self, project_id: str, key: str, upload_id: str, index: int, data: BinaryIO) -> None:
        """Store one chunk, numbered from 0; sending the same index again replaces it."""

    @abstractmethod
    def received_chunks(self, project_id: str, key: str, upload_id: str) -> Set[int]:
        """Return the indexes of the chunks stored so far."""

    @abstractmethod
    def complete_chunked_upload(self, project_id: str, key: str, upload_id: str) -> None:
        """Join the chunks, in order, into the object with that key."""

    @abstractmethod
    def abort_chunked_upload(self, project_id: str, key: str, upload_id: str) -> None:
        """Discard the chunks of an upload; an upload that no longer exists is not an error."""

    @abstractmethod
    def signed_url(
        self, project_id: str, key: str, content_type: str, expires_in_seconds: int, download_name: Optional[str] = None
    ) -> str:
        """Return a temporary link to an object, served with the given content type.

        With `download_name` the browser saves the object under that name instead of showing it.
        """


# Keep the media of every project in one bucket of the S3 API, under projects/<project_id>/.
# Source: architecture §2 (object storage); MS2 NFR Security (AES-256 at rest, applied by SeaweedFS).
class S3ObjectStorage(ObjectStorage):
    """Calls are blocking: run them in workers or in threads, never directly in the event loop."""

    def __init__(
        self,
        endpoint_url: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        public_endpoint_url: Optional[str] = None,
    ) -> None:
        self._bucket = bucket
        self._client = _s3_client(endpoint_url, access_key, secret_key)
        self._public_client = _s3_client(public_endpoint_url or endpoint_url, access_key, secret_key)

    def ensure_bucket(self) -> None:
        """Create the bucket when missing; safe to call on every start and from several services."""
        message = ERROR_S3_BUCKET_FAILED.format(bucket=self._bucket)
        with _translate_errors(message):
            try:
                self._client.create_bucket(Bucket=self._bucket)
            except ClientError as exc:
                if exc.response["Error"]["Code"] not in S3_BUCKET_EXISTS_CODES:
                    raise

    def put_file(self, project_id: str, key: str, path: Path) -> None:
        """Streams from disk; large files go as a multipart upload, so they are never held in memory."""
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_PUT_FAILED.format(key=object_key)):
            self._client.upload_file(str(path), self._bucket, object_key)

    def put_stream(self, project_id: str, key: str, data: BinaryIO) -> None:
        """Like put_file, but from an open file (e.g. a received form file), without copying it to disk first."""
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_PUT_FAILED.format(key=object_key)):
            self._client.upload_fileobj(data, self._bucket, object_key)

    def delete(self, project_id: str, key: str) -> None:
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_DELETE_FAILED.format(key=object_key)):
            self._client.delete_object(Bucket=self._bucket, Key=object_key)

    def delete_project(self, project_id: str) -> None:
        """Also discards uploads still open, whose chunks are not listed as objects.

        Raises if any object could not be deleted: the S3 API reports those inside a successful response.
        """
        prefix = _project_prefix(project_id)
        message = ERROR_S3_DELETE_PROJECT_FAILED.format(project_id=project_id)
        with _translate_errors(message):
            for page in self._client.get_paginator("list_multipart_uploads").paginate(Bucket=self._bucket, Prefix=prefix):
                for upload in page.get("Uploads", []):
                    self._client.abort_multipart_upload(
                        Bucket=self._bucket, Key=upload["Key"], UploadId=upload["UploadId"]
                    )
            for page in self._client.get_paginator("list_objects_v2").paginate(Bucket=self._bucket, Prefix=prefix):
                objects = [{"Key": item["Key"]} for item in page.get("Contents", [])]
                if objects:
                    response = self._client.delete_objects(Bucket=self._bucket, Delete={"Objects": objects})
                    if response.get("Errors"):
                        raise ObjectStorageError(message)

    def get_file(self, project_id: str, key: str, path: Path) -> None:
        """Streams to disk, so a large object is never held in memory."""
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_GET_FAILED.format(key=object_key)):
            self._client.download_file(self._bucket, object_key, str(path))

    def start_chunked_upload(self, project_id: str, key: str) -> str:
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_CHUNKED_UPLOAD_FAILED.format(key=object_key)):
            return self._client.create_multipart_upload(Bucket=self._bucket, Key=object_key)["UploadId"]

    def put_chunk(self, project_id: str, key: str, upload_id: str, index: int, data: BinaryIO) -> None:
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_CHUNKED_UPLOAD_FAILED.format(key=object_key)):
            self._client.upload_part(
                Bucket=self._bucket,
                Key=object_key,
                UploadId=upload_id,
                PartNumber=index + S3_FIRST_PART_NUMBER,
                Body=data,
            )

    def received_chunks(self, project_id: str, key: str, upload_id: str) -> Set[int]:
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_CHUNKED_UPLOAD_FAILED.format(key=object_key)):
            return {part["PartNumber"] - S3_FIRST_PART_NUMBER for part in self._parts(object_key, upload_id)}

    def complete_chunked_upload(self, project_id: str, key: str, upload_id: str) -> None:
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_CHUNKED_UPLOAD_FAILED.format(key=object_key)):
            parts = sorted(self._parts(object_key, upload_id), key=lambda part: part["PartNumber"])
            self._client.complete_multipart_upload(
                Bucket=self._bucket,
                Key=object_key,
                UploadId=upload_id,
                MultipartUpload={"Parts": [{"PartNumber": part["PartNumber"], "ETag": part["ETag"]} for part in parts]},
            )

    def abort_chunked_upload(self, project_id: str, key: str, upload_id: str) -> None:
        object_key = _project_prefix(project_id) + key
        with _translate_errors(ERROR_S3_CHUNKED_UPLOAD_FAILED.format(key=object_key)):
            try:
                self._client.abort_multipart_upload(Bucket=self._bucket, Key=object_key, UploadId=upload_id)
            except ClientError as exc:
                if exc.response["Error"]["Code"] != S3_NO_SUCH_UPLOAD_CODE:
                    raise

    def _parts(self, object_key: str, upload_id: str) -> List[Dict]:
        pages = self._client.get_paginator("list_parts").paginate(
            Bucket=self._bucket, Key=object_key, UploadId=upload_id
        )
        return [part for page in pages for part in page.get("Parts", [])]

    def signed_url(
        self, project_id: str, key: str, content_type: str, expires_in_seconds: int, download_name: Optional[str] = None
    ) -> str:
        """Signed locally, without a request to the storage service."""
        params: Dict[str, Any] = {
            "Bucket": self._bucket, "Key": _project_prefix(project_id) + key, "ResponseContentType": content_type
        }
        if download_name is not None:
            params["ResponseContentDisposition"] = CONTENT_DISPOSITION_ATTACHMENT.format(name=download_name)
        return self._public_client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_in_seconds)


@lru_cache
def get_object_storage() -> S3ObjectStorage:
    """Refuses a chunk size the S3 API cannot join, instead of failing only after a whole upload has arrived."""
    settings = get_settings()
    size = settings.upload_chunk_size_bytes
    if size < S3_MIN_PART_SIZE_BYTES or settings.max_upload_bytes / size > S3_MAX_PARTS:
        raise ValueError(ERROR_S3_CHUNK_PLAN.format(size=size, minimum=S3_MIN_PART_SIZE_BYTES, parts=S3_MAX_PARTS))
    storage = S3ObjectStorage(
        settings.s3_endpoint_url,
        settings.s3_access_key,
        settings.s3_secret_key,
        settings.s3_bucket,
        settings.s3_public_endpoint_url,
    )
    storage.ensure_bucket()
    return storage


def _s3_client(endpoint_url: str, access_key: str, secret_key: str):
    # A session of its own: the default boto3 session is not safe to share between threads.
    return boto3.session.Session().client(
        S3_SERVICE_NAME,
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=S3_REGION,
        config=Config(
            signature_version=S3_SIGNATURE_VERSION,
            s3={"addressing_style": S3_ADDRESSING_STYLE},
            retries={"mode": S3_RETRY_MODE, "total_max_attempts": S3_MAX_ATTEMPTS},
        ),
    )


@contextmanager
def _translate_errors(message: str) -> Generator[None, None, None]:
    try:
        yield
    except _S3_ERRORS as exc:
        raise ObjectStorageError(message) from exc


def _project_prefix(project_id: str) -> str:
    # Project IDs must be UUIDs, as in LocalStorage; the final separator keeps one project out of another's prefix.
    try:
        normalized = str(uuid.UUID(project_id))
    except (ValueError, AttributeError, TypeError):
        raise ValueError(ERROR_INVALID_PROJECT_ID.format(project_id=project_id))
    return PROJECTS_DIR + S3_KEY_SEPARATOR + normalized + S3_KEY_SEPARATOR
