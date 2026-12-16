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

## 2026-12-11

What I did:
- **Fixed `document_service.update_document`'s delete-before-upload ordering**: it
  deleted the old S3 object first and only then uploaded the replacement.
  `upload_file_to_s3` raises `BadRequestError` on a `ClientError`, and that path left
  the document's `s3_key` pointing at an object no longer in the bucket — a
  previously-working document could be permanently broken by a single failed update,
  with the DB giving no sign anything was wrong. Reordered to upload first, delete
  old after (guarding the unchanged-filename case so the fresh upload isn't deleted
  by its own cleanup step). This also closed a real gap: there were no tests at all
  for `update_document` before today; added four covering the happy path, the fix
  itself (reverted it locally first to confirm the new test actually fails without
  the fix, then restored it), permission, and 404.
- **Pinned `ruff` to an exact version** (`==0.17.6`, matching the local toolchain)
  instead of `>=0.4.4` — the 2026-12-09 session already hit CI silently going red
  because a newer resolved ruff changed its own formatting opinion; an unbounded
  range just lets that recur.
- **Wired up the unused `MemberOut` schema**: `GET /projects/{id}/members` declared
  `response_model=list[dict[str, Any]]`, so FastAPI emitted an untyped "any object"
  OpenAPI schema, and the `MemberOut` model (clearly meant for this response —
  `login`, `role`, `joined_at`, `user_id`) sat unused. The underlying query didn't
  even select `user_id`, so no caller could get it regardless. Added it to the query
  and switched the endpoint to the typed schema; extended the existing member test
  to assert `user_id` is present and correct.
- **README endpoint table was out of date**: missing `/auth/refresh`, `/auth/logout`,
  `/projects/{id}/members`, and `PATCH /documents/{id}/metadata` — all four exist,
  are tested, and are routed, just never documented. Added them and refreshed the
  Features list (refresh-token rotation, rate limiting, member listing).
- **Rate-limited `/auth/refresh`**: it takes no auth, like register/login, but unlike
  them had no limit at all — a free endpoint for anyone to hammer. Added the same
  `@limiter.limit` pattern (20/min, more generous than login since legitimate clients
  refresh more often than they log in), with a test following the existing
  register-rate-limit pattern.

Verified: `bash run_tests.sh` (94/94 passing), `ruff check .`, `ruff format --check .`,
`mypy app` all clean before and after each change.

Ideas for next time:
- `document_service.patch_document_metadata` lets any member rename a document
  without re-validating that the new filename's extension still matches the file
  actually stored at `s3_key` — probably fine since the content-type doesn't change,
  but worth a second look if document previews ever start trusting the extension.
- No per-file upload size cap, only the aggregate 100MB project limit — a single
  upload close to the limit is still bounded today, but a dedicated per-file limit
  (e.g. reject anything over the project limit outright, independent of current
  usage) would give a clearer error than the aggregate check currently produces.
- `/auth/logout` still has no rate limit. Lower priority than refresh was (it only
  revokes a token the caller already has to supply), but worth the same treatment
  for consistency if another auth-hardening pass happens.

## 2026-12-16

What I did:
- **Added a per-file upload size cap**: closed the first idea from last time —
  uploads were only ever bounded by the aggregate 100MB project limit, so a single
  file near that ceiling produced an error talking about the *project* total for
  what's really just "this file is too big". Added `MAX_UPLOAD_FILE_SIZE_MB`
  (20MB default, new `.env` setting) and a `_check_file_size` guard in
  `document_service`, called in both `upload_documents` and `update_document`
  before the aggregate check, with its own message. Tests patch the module-level
  `MAX_FILE_SIZE_BYTES` constant down to a few bytes rather than uploading
  real oversized payloads, following the same pattern already used for the
  aggregate `LIMIT_BYTES` check.
- **Rate-limited `/auth/logout`**: closed the second idea from last time —
  logout took no auth beyond the refresh token itself, like refresh before it,
  but had no limit. Added the same `@limiter.limit` pattern (10/min). The test
  follows the existing refresh-rate-limit shape, but asserts `200`s (not `401`s)
  for the pre-limit requests, since revoking an unknown token is a silent no-op
  rather than an error.
- **Closed a real test gap**: `GET /projects/{id}/storage` had zero test coverage
  despite computing real numbers (byte→MB conversion, usage percent) and gating
  access through `get_project_with_access`. Added tests for the empty-project
  baseline, usage after an upload, no-access (403), and a nonexistent project
  (404).

Verified: `.venv/bin/python -m pytest tests/` (101/101 passing), `ruff check .`,
`ruff format --check .`, `mypy app` all clean before and after each change.

Ideas for next time:
- `document_service.patch_document_metadata`'s extension-validation question
  (carried over from 2026-12-11) is still open and still low priority.
- The per-file cap and the aggregate project limit are two separate settings
  (`MAX_UPLOAD_FILE_SIZE_MB`, `PROJECT_STORAGE_LIMIT_MB`) with no validation that
  the former is sane relative to the latter — e.g. nothing stops someone from
  configuring a per-file cap larger than the project limit, which would just
  make the per-file check a no-op in practice. Not a bug today (both defaults
  are sane), but worth a startup assertion if these become independently
  configurable per deployment.
- No test yet for the *aggregate* storage-limit rejection path (`StorageLimitError`
  from exceeding `PROJECT_STORAGE_LIMIT_MB` itself, as opposed to the new
  per-file cap) — same gap pattern as the per-file cap had before today.
