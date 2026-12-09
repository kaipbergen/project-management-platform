"""
Unit tests for s3_service's error-handling paths.

These intentionally run inside a `mock_aws()` block with *no bucket created*,
so every S3 call fails with a real `ClientError` (NoSuchBucket) — exercising
the failure branches that the happy-path `mock_s3` fixture never touches.
"""

import logging
import uuid

import pytest
from moto import mock_aws

from app.core.exceptions import BadRequestError
from app.services.s3_service import (
    delete_file_from_s3,
    delete_project_folder_from_s3,
    upload_file_to_s3,
)


class TestUploadFileToS3:
    def test_raises_bad_request_on_client_error(self) -> None:
        with mock_aws(), pytest.raises(BadRequestError):
            upload_file_to_s3(b"data", "projects/x/documents/y/file.pdf", "application/pdf")


class TestDeleteFileFromS3:
    def test_swallows_client_error_and_logs_warning(self, caplog: pytest.LogCaptureFixture) -> None:
        with mock_aws(), caplog.at_level(logging.WARNING):
            # Must not raise — the object may legitimately already be gone.
            delete_file_from_s3("projects/x/documents/y/file.pdf")

        assert any("Could not delete S3 object" in r.message for r in caplog.records)


class TestDeleteProjectFolderFromS3:
    def test_swallows_client_error_and_logs_warning(self, caplog: pytest.LogCaptureFixture) -> None:
        project_id = uuid.uuid4()
        with mock_aws(), caplog.at_level(logging.WARNING):
            # Must not raise — a cleanup failure shouldn't block project deletion.
            delete_project_folder_from_s3(project_id)

        assert any("Could not clean up S3 objects" in r.message for r in caplog.records)
