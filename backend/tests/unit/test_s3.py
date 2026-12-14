from io import BytesIO

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError
from botocore.response import StreamingBody
from botocore.stub import Stubber

from app.core.exceptions import SourceUnavailable
from app.services.s3_service import S3Source


@pytest.fixture
def s3(settings):
    client = boto3.client("s3", region_name=settings.aws_region,
                          aws_access_key_id="synthetic", aws_secret_access_key="synthetic")
    yield client
    client.close()


@pytest.mark.parametrize(("status", "code", "reason"), [
    (403, "AccessDenied", "s3_access_denied_or_object_missing"),
    (404, "NoSuchKey", "s3_object_missing"),
])
def test_s3_denied_or_missing(settings, s3, status, code, reason):
    with Stubber(s3) as stub:
        stub.add_client_error("get_object", service_error_code=code, http_status_code=status, expected_params={
            "Bucket": settings.s3_bucket_name, "Key": settings.s3_auth_object_key,
        })
        with pytest.raises(SourceUnavailable, match=reason) as error:
            S3Source(settings, s3).fetch(None)
        assert not error.value.transient


def test_s3_connection_failure(settings, s3, monkeypatch):
    def fail(**_):
        raise EndpointConnectionError(endpoint_url="https://example.test")

    monkeypatch.setattr(s3, "get_object", fail)
    with pytest.raises(SourceUnavailable, match="s3_connection_failure") as error:
        S3Source(settings, s3).fetch(None)
    assert error.value.transient


def test_s3_fetch_and_conditional_refresh(settings, s3):
    content = settings.local_auth_csv_path.read_bytes()
    params = {"Bucket": settings.s3_bucket_name, "Key": settings.s3_auth_object_key}
    buffer = BytesIO(content)
    body = StreamingBody(buffer, len(content))
    with Stubber(s3) as stub:
        stub.add_response("get_object", {
            "ETag": '"revision"', "ContentLength": len(content), "Body": body,
        }, params)
        stub.add_client_error(
            "get_object", service_error_code="304", http_status_code=304,
            expected_params={**params, "IfNoneMatch": '"revision"'},
        )
        source = S3Source(settings, s3)
        snapshot = source.fetch(None)
        assert snapshot.content == content
        assert buffer.closed
        assert source.fetch(snapshot.revision) is None
        stub.assert_no_pending_responses()
