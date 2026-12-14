from datetime import UTC, datetime
from io import BytesIO

import boto3
from botocore.response import StreamingBody
from botocore.stub import Stubber

from app.core.config import Settings
from app.services.dataset_sync_service import DatasetSync
from app.services.financial_source import S3FinancialSource
from scripts.make_synthetic_financial import billing_file


def test_s3_listing_pagination_and_incremental_download(settings, tmp_path):
    settings = Settings(_env_file=None, **(settings.model_dump() | {
        "financial_data_source": "s3", "financial_cache_dir": tmp_path / "financial",
    }))
    source_file = tmp_path / "source.csv"
    billing_file(source_file, [("0001", "000123", "1/1/2026", "1/20/2026", 1, 11, 0, 10)])
    content = source_file.read_bytes()
    prefix = settings.s3_billing_prefix
    key = prefix + "DIM_BILL_2026_masked.csv"
    stray_key = prefix + "ignore.txt"
    aws = boto3.client("s3", region_name=settings.aws_region,
                       aws_access_key_id="synthetic", aws_secret_access_key="synthetic")
    sync = DatasetSync(settings, S3FinancialSource(settings, aws))
    list_params = {"Bucket": settings.s3_bucket_name, "Prefix": prefix}
    item = {"Key": key, "ETag": '"first"', "Size": len(content), "LastModified": datetime.now(UTC)}
    with Stubber(aws) as stub:
        stub.add_response("list_objects_v2", {
            "Contents": [item | {"Key": stray_key}], "IsTruncated": True, "NextContinuationToken": "page-two",
        }, list_params)
        stub.add_response("list_objects_v2", {"Contents": [item]}, list_params | {
            "ContinuationToken": "page-two",
        })
        stub.add_response("get_object", {
            "ETag": item["ETag"], "ContentLength": len(content), "VersionId": "sample-version",
            "Body": StreamingBody(BytesIO(content), len(content)),
        }, {"Bucket": settings.s3_bucket_name, "Key": key, "IfMatch": item["ETag"]})
        stub.add_response("list_objects_v2", {"Contents": [item]}, list_params)
        stub.add_client_error("list_objects_v2", service_error_code="AccessDenied", http_status_code=403,
                              expected_params=list_params)
        sync.refresh("billing")
        first = sync.view()[0]["billing"].objects[0]
        assert first.source.version_id == "sample-version"
        assert first.months == ("2026-01",)
        sync.refresh("billing")
        assert sync.view()[0]["billing"].objects == (first,)
        sync.refresh("billing")
        assert sync.view()[0]["billing"].objects == (first,)
        assert sync.view()[1]["billing"] == "financial_s3_access_denied"
        stub.assert_no_pending_responses()
    aws.close()
