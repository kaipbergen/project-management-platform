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

## 2026-12-09

What I did:
- **Fixed orphaned S3 objects on project deletion**: `s3_service.delete_project_folder_from_s3`
  existed but was never called from anywhere — deleting a project cascade-deleted its
  documents in the DB but left every one of its S3 objects behind forever, contradicting
  the deletion notification email's own "all associated documents have been removed"
  claim. Wired it into `project_service.delete_project` (made non-fatal on `ClientError`,
  same philosophy as `delete_file_from_s3`, so a cleanup failure can't block the delete).
  Regression test uses the previously-unused `mock_s3` fixture to prove the objects are
  actually gone from the (moto) bucket after delete, not just that the call happened.
- **Closed the S3 failure-path test gap** from the previous session's ideas list: added
  `tests/unit/test_s3_service.py` running inside a bare `mock_aws()` block with no bucket
  created, so `upload_file_to_s3`/`delete_file_from_s3`/`delete_project_folder_from_s3`
  hit real `ClientError`s and the tests verify the wrap-as-`BadRequestError` /
  swallow-and-log behavior each one claims in its docstring.
- **Fixed register() 500 on concurrent duplicate signups**: `POST /auth/register` checks
  for an existing login with a SELECT, then inserts — a classic check-then-act race. The
  loser of two concurrent requests for the same login hit the DB's unique constraint
  unhandled, falling through to the catch-all 500 handler instead of the 409 the
  sequential case already returns. Now catches `IntegrityError` around the flush and
  raises the same `ConflictError`. Verified the test actually catches a regression by
  reverting the fix locally and confirming the test fails (raw `IntegrityError`
  propagates), then restored it.
- **Rate-limited registration**: `/auth/login` had a 10/min-per-IP limit but
  `/auth/register` had none — unauthenticated, unlimited account creation. Added the
  same `@limiter.limit` pattern (5/min). Test flips `limiter.enabled` on just for itself
  (it's disabled repo-wide in the test env) and restores it in a `finally`, so it can't
  leak into other tests.
- **Fixed a `ruff format` drift that was already failing on main**: confirmed (by
  checking out the prior HEAD before touching anything) that `ruff format --check .`
  already flagged `s3_service.py` as unformatted under the locally installed ruff
  (0.17.6) — a `logger.warning(...)` call fit under the 100-col limit as one line but
  was hand-wrapped across three. Since `ruff` is pinned as `>=0.4.4` with no upper
  bound, CI's lint job was silently red for anyone resolving a recent ruff. Ran
  `ruff format .` across the repo to fix it.

Verified: `python -m pytest tests/` (89/89 passing), `ruff check .`, `ruff format --check .`,
`mypy app` all clean before and after each change.

Ideas for next time:
- Pin `ruff` to an exact version (or a narrow range) in `pyproject.toml` instead of
  `>=0.4.4` — otherwise the same format-drift-breaks-CI issue fixed today will just
  recur the next time ruff ships a formatting change.
- `document_service.update_document` permission question from last time is still open
  (any member can replace a document's file; only owner can delete it) — it's at least
  *consistent* with upload also being any-member, so may well be intentional; needs a
  product call, not a unilateral change.
- Checked `build_s3_key`'s unescaped filename concern from last time: not actually
  exploitable — S3 keys are opaque strings (no path-traversal semantics), and both
  `delete_project_folder_from_s3` and the Lambda's `_extract_project_id`/
  `_calculate_project_size` only ever match by literal prefix, so a `/` or `..` in a
  filename can't escape a project's key prefix. No fix needed; closing this one out.
