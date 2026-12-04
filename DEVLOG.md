# Dev Log

## 2026-12-04

What I did:
- **Fixed share/join link reuse**: `ProjectShareToken.used` was being set to `True` on
  redemption but never actually checked, so a single invite link could be redeemed
  repeatedly by anyone who got hold of the raw token, for the full 72-hour expiry
  window — not the one-time join link the model/docstrings described. Added the
  missing check (`share_service.redeem_share_token`) plus a regression test proving
  a second redemption of the same token is rejected with 401.
- **Fixed SQL LIKE wildcard injection in project search**: `ProjectSearchParams.search`
  was interpolated straight into an `ilike` pattern, so literal `%` and `_` in a
  user's search term were treated as SQL wildcards instead of literal characters
  (e.g. searching `"100%"` also matched names that merely started with `"100"` and
  had no percent sign at all). Added escaping in `project_service.list_user_projects`
  plus two regression tests (literal `%`, literal `_`).
- **Small cleanup**: `s3_service.delete_file_from_s3` logged its failure path via a
  bare `print()`, bypassing the app's structured JSON logging (`app/core/logging.py`)
  used everywhere else — meant the warning wouldn't show up correctly in the
  CloudWatch/Datadog JSON log stream described in that module's own docstring.
  Switched it to `logging.getLogger(__name__).warning(...)`.

Verified: `bash run_tests.sh` (83/83 passing), `ruff check`, `mypy app` all clean
before and after.

Ideas for next time:
- `document_service.update_document` lets any project member overwrite a document
  (not just the owner who can delete it) — worth confirming that's intentional vs.
  restricting renames/replacements to owner like delete already does.
- No test exercises the S3 failure paths (`upload_file_to_s3`/`delete_file_from_s3`
  raising `ClientError`); a small `tests/unit/test_s3_service.py` using moto with a
  nonexistent bucket would close that gap.
- `build_s3_key` interpolates the raw filename into the S3 key unescaped; worth
  checking behavior for filenames with `/` or other unusual characters.
