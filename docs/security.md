# Security: risks and the test that covers each

Date: 2026-12-20. Tests are in `tests/`. Each protection was removed in turn (25 mutations) and a
test failed every time.

## Access

| Risk | Protection | Test |
|---|---|---|
| A new endpoint is added and nobody thinks about access | every endpoint must be listed with its roles and an attack | `test_security_access.py::test_every_endpoint_has_a_policy` |
| No login, or a role doing more than it may | `current_membership`, `require_role` | `::test_roles` (every endpoint, every role) |
| Company B reads, changes or deletes company A's data by id | the company of the token is in every query | `::test_another_company_cannot_reach_it` (every endpoint; all of A's rows compared) |
| B mixes its warehouse with A's product in an order or a receipt | both are looked up within the company; composite foreign keys | `::test_an_order_cannot_mix_two_companies` |
| Forged, unsigned or expired token; token for another company | signature, expiry, membership read from the database | `::test_forged_and_stale_tokens_are_refused` |
| A web page on another origin reads answers in the browser | CORS allows the one `FRONTEND_ORIGIN`, never `*` | `test_frontend_api.py::test_only_the_frontend_origin_is_allowed` |
| A product is linked to another company's supplier | the API answers 422 (the same as for an id that does not exist); the composite foreign key `(organization_id, supplier_id)` refuses it even if a query forgets the check | `test_suppliers.py::test_a_product_cannot_take_another_companys_supplier`, `::test_the_database_itself_refuses_a_foreign_supplier` |
| Someone joins a company, or takes a higher role, without permission | only an admin creates invitations; company and role come from the stored invitation; extra fields are refused | `test_invitations.py` |
| An invitation used twice, late, by another address, or after it was revoked | one conditional `UPDATE`, in the same transaction as the new account; only the hash of the code is stored | `test_invitations.py::test_ten_accepts_at_once_make_one_account` |
| Fake payment webhook | HMAC over timestamp and body | `::test_the_webhook_refuses_an_unsigned_call`, `test_webhooks.py` |

## Input

| Risk | Protection | Test |
|---|---|---|
| SQL injection through text, filters, cursor, ids, CSV cells, file names | bound parameters, typed inputs | `test_security_input.py::test_injection_is_stored_as_plain_text_or_refused` |
| NUL bytes and huge numbers causing server errors | 422 for values the database cannot hold | `::test_broken_values_are_refused_without_a_server_error` |
| A huge body fills memory or disk, even without logging in | body size checked while it arrives (20 MB for imports, 1 MB elsewhere) | `::test_a_huge_body_is_cut_off_before_it_is_read`, `::test_a_file_over_the_limit_is_refused_and_nothing_is_kept` |
| A file that is not CSV | `.csv` name and no NUL byte; the worker fails non UTF-8 files | `::test_only_csv_files_are_accepted`, `test_imports.py` |
| Path or control characters in a file name | stored as `<job id>.csv`; the shown name is cleaned | `::test_dangerous_file_names_never_reach_the_disk`, `::test_control_characters_are_removed_from_a_file_name` |
| Formula injection through the error file | leading apostrophe, removed again on import | `::test_the_error_file_holds_no_formulas_and_can_be_uploaded_again` |

## Secrets

| Risk | Protection | Test |
|---|---|---|
| Secrets committed to Git | `.env` ignored | `test_security_secrets.py` (this machine's `.env` values and key/token patterns, all history) |
| Passwords or tokens in logs | masking of every log record | `::test_passwords_and_tokens_are_masked_in_log_messages`, `::test_the_access_log_still_works_and_masks_the_query` |
| A database error printing password hashes or card tokens | `hide_parameters` | `::test_a_database_error_does_not_print_the_values` |
| The validation error echoing a password | input removed from 422 answers | `test_security_input.py::test_an_invalid_request_does_not_echo_what_was_sent` |

## Not covered

- **Known limit:** no limit on login attempts, so passwords can be guessed at full speed. No rate limit anywhere.
- **Known limit:** registration answers 409 for a known email, so it reveals which emails exist. With no rate limit, a script can test a long list of addresses.
- **Known limit:** one email belongs to one company. Registering an email that another company already uses is refused, and login enters the first company only.
- A token stays valid for its hour; there is no logout. Removing the membership does stop it.
- PostgreSQL's own error text can quote a row's values (`DETAIL`); only known shapes get masked.
- Isolation lives in the application's queries. The database does not enforce it: no row level security, by decision ([ADR 0012](adr/0012-tenant-isolation-in-the-application.md)).
- Dependencies are not scanned for known vulnerabilities. No HTTPS: nothing is deployed yet.
- The history scan knows this machine's secrets and a few patterns, not every possible secret.
