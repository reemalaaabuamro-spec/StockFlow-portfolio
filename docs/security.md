# Security: risks and the test that covers each

Date: 2026-12-28. Tests are in `tests/`. The protections were removed one at a time to see whether a test fails:

- 2026-12-20 and 21: 25 mutations, then 23 for the session cookie (14 on the server, 9 on the page). All failed a test.
- 2026-12-25: 62 more, for the attempt limits, password reset, members, the demo, ending sessions, several companies and
  the limit on requests. Three went unnoticed at first and got a better test; now all fail one. One further mutation,
  letting employees change roles, changes nothing: a second check of the caller refuses it.
- 2026-12-28: 13 more, for the request id, the logs and the metrics. All failed a test.
- 2026-12-28: 16 more, for the assistant. 14 failed a test; the other two, which keep companies apart in the forecast, cover for
  each other and fail one when removed together.
- 2026-12-29: 20 more, for the assistant's own loop and access code. 18 failed a test at once; tests were added for the other two.

Not removed one at a time: what CI itself does (the scans, HTTPS).

## Access

| Risk | Protection | Test |
|---|---|---|
| A new endpoint is added and nobody thinks about access | every endpoint must be listed with its roles and an attack | `test_security_access.py::test_every_endpoint_has_a_policy` |
| No login, or a role doing more than it may | `current_membership`, `require_role` | `::test_roles` (every endpoint, every role) |
| Company B reads, changes or deletes company A's data by id | the company of the token is in every query | `::test_another_company_cannot_reach_it` (every endpoint; all of A's rows compared) |
| B mixes its warehouse with A's product in an order or a receipt | both are looked up within the company; composite foreign keys | `::test_an_order_cannot_mix_two_companies` |
| Forged, unsigned or expired token; token for another company | signature, expiry, membership read from the database | `::test_forged_and_stale_tokens_are_refused` |
| A web page on another origin reads answers in the browser | CORS allows the one `FRONTEND_ORIGIN`, never `*` (also with credentials) | `test_frontend_api.py::test_only_the_frontend_origin_is_allowed`, `test_session_cookie.py::test_the_page_may_send_its_cookie_and_the_account_header` |
| A script injected into the page carries the session away | the browser's session is an `HttpOnly; SameSite=Strict` cookie; our page never receives the token ([ADR 0019](adr/0019-session-cookie.md)) | `test_session_cookie.py::test_our_page_gets_an_httponly_cookie_and_no_token` |
| Another page makes the browser send the cookie with a change (CSRF), also from another port of the same host | a change with the cookie needs `Origin` = `FRONTEND_ORIGIN`, before anything is read or written | `::test_a_change_with_the_cookie_from_another_page_is_refused_and_changes_nothing` (no Origin, another site, another port) |
| Another page signs our user in to an account of its own (login CSRF) | sign-in from any other origin is 403, before an invitation is used | `::test_a_sign_in_from_another_page_is_refused`, `::test_accepting_an_invitation_from_our_page_signs_in_with_the_cookie` |
| A tab still showing one account acts as the account another tab signed in | every cookie request names its user (`X-Expected-User`), else 400, another one 409 | `::test_a_tab_showing_another_account_is_stopped`, `::test_a_cookie_request_must_say_which_account_it_expects`, and on every endpoint `test_security_access.py::test_a_tab_showing_another_account_cannot_use_any_endpoint` |
| Cookie and Bearer token in one request, each naming someone | refused (400), never one picked silently | `::test_a_cookie_and_a_token_together_are_refused` |
| Someone uses an email address that is not theirs | a new account cannot sign in until its address is confirmed (`403` only after the right password); the code is random, stored as a hash, works once and for 24 hours; the page sends it with POST, so a program that only opens the link changes nothing | `test_email_confirmation.py` |
| A stranger registers someone's address, and the owner opens the link and so switches on an account with the stranger's password | confirming needs the password chosen at registration as well as the code | `test_email_confirmation.py::test_the_owner_cannot_switch_on_an_account_with_a_strangers_password` |
| A confirmation code used twice, or after it expired | one conditional `UPDATE ... RETURNING` | `test_email_confirmation.py::test_ten_confirms_at_once_confirm_once` |
| Registering an address nobody confirmed, to keep it from its owner | the next registration replaces the unconfirmed account | `test_email_confirmation.py::test_registering_again_replaces_an_account_nobody_confirmed` |
| Registering an address nobody confirmed, to stop its owner from being invited | an unconfirmed account does not block an invitation, and accepting one replaces it | `test_invitations.py::test_an_account_nobody_confirmed_does_not_block_an_invitation` |
| The time of a failed sign-in tells which addresses exist | an unknown address costs one password check too | `test_email_confirmation.py::test_an_unknown_address_costs_one_password_check_too` |
| The mail server's password is sent to someone in between | STARTTLS checks the server's certificate | `::test_starttls_checks_the_servers_certificate` |
| A password is guessed by trying | tries are limited per address and client, per client and per address, counted before the password check | `test_login_limits.py` |
| A forgotten-password link is used twice, late, or by someone who got a list of codes from the database | one conditional `UPDATE`, one hour, only the hash is stored | `test_password_reset.py` |
| A stolen password or session goes on working after the password was changed | the change ends every session of the account | `test_password_reset.py::test_the_link_changes_the_password_once_and_ends_every_session` |
| A company loses its last admin, also when two admins act at once | all admins are locked before the check | `test_members.py::test_admins_removing_each_other_at_once_leave_one` |
| Someone removed goes on working | the membership is read on every request | `test_members.py::test_someone_removed_loses_access_at_once_and_their_orders_stay` |
| Emailing a victim again and again | one confirmation email a minute per account, decided in the database | `test_email_confirmation.py::test_resend_sends_a_new_code_at_most_once_a_minute` |
| A company name that adds lines to an invitation email | whitespace and newlines in the name are collapsed into one line | `test_email_confirmation.py::test_a_company_name_cannot_add_lines_to_an_invitation_email` |
| A product is linked to another company's supplier | the API answers 422 (the same as for an id that does not exist); the composite foreign key `(organization_id, supplier_id)` refuses it even if a query forgets the check | `test_suppliers.py::test_a_product_cannot_take_another_companys_supplier`, `::test_the_database_itself_refuses_a_foreign_supplier` |
| Another company's product or warehouse is asked for in the stock history, or a cursor is edited | the API answers 404 before reading anything; a cursor belongs to its filter (422 otherwise) and an edited one only moves inside the caller's own history | `test_stock_movements.py::test_another_company_gets_not_found_and_never_sees_rows`, `::test_a_bad_or_foreign_cursor_is_refused`, and the policy test |
| An employee or manager reads what only an admin may see on the dashboard | `open_conflicts` is `null` unless the role is admin; the checklist is `null` for an employee and has no team step for a manager (the server decides, the page only draws it) | `test_dashboard.py::test_open_conflicts_are_for_admins_only`, `::test_the_checklist_is_for_those_who_set_up_and_the_team_step_for_admins` |
| A company reads another company's numbers on the dashboard | the endpoint takes no id: every count is filtered by the company of the token | `test_dashboard.py::test_needs_attention_counts_only_what_waits_for_a_person_in_my_company`, `::test_low_stock_counts_a_warehouse_holding_fewer_than_ten`, and the policy test |
| A name with a control character, a newline or 101 characters is sent when registering or joining | refused with 422 before anything is stored; the name is shown as text, never as markup | `test_user_name.py::test_a_missing_or_broken_name_is_refused_when_registering` |
| Someone joins a company, or takes a higher role, without permission | only an admin creates invitations; company and role come from the stored invitation; extra fields are refused | `test_invitations.py` |
| An invitation used twice, late, by another address, or after it was revoked | one conditional `UPDATE`, in the same transaction as the new account; only the hash of the code is stored | `test_invitations.py::test_ten_accepts_at_once_make_one_account` |
| Registering tells whether an address has an account | the same answer either way; only the owner gets an email about it (not in the demo, which sends none) | `test_email_confirmation.py::test_a_confirmed_address_cannot_be_registered_again` |
| An admin invites someone who has an account elsewhere, and uses the code to get into it | joining with an account in use needs its password, counted by the sign-in limits | `test_companies.py::test_only_the_password_of_the_account_joins_it`, `::test_an_invitation_is_no_way_around_the_limit_on_guesses` |
| Switching to a company one is not in | the membership is checked; 404 as for one that does not exist | `test_companies.py::test_nobody_switches_to_a_company_they_are_not_in` |
| A tab still showing one company acts in the one another tab switched to | the page names its company (`X-Expected-Company`), another one is 409 | `test_companies.py::test_a_tab_still_showing_the_other_company_cannot_act_in_this_one` |
| A copied session goes on working after logging out | logging out ends the token itself, here or on every device ([ADR 0025](adr/0025-ending-sessions.md)) | `test_sessions.py` |
| A script put into the page runs, or sends data away | Content-Security-Policy: only our own files run, and the page may only talk to the API | `test_demo_server.py`, and CI for the nginx image |
| One client keeps the API busy | 600 requests a minute per client | `test_guards.py::test_one_client_cannot_keep_the_api_busy` |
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
| Secrets of a kind nobody thought of, in any commit | gitleaks reads the whole history on every push | the `secrets` job of CI |
| A dependency with a known vulnerability | `pip-audit` and `npm audit` every week and when versions change; Dependabot proposes updates | `.github/workflows/audit.yml` |
| Passwords or tokens in logs | masking of every log record | `::test_passwords_and_tokens_are_masked_in_log_messages`, `::test_the_access_log_still_works_and_masks_the_query` |
| The assistant is talked into reading another company, or changing something | the company comes from the session; no tool has a parameter for it, and none writes ([ADR 0028](adr/0028-assistant.md)) | `test_assistant.py::test_a_model_that_was_talked_into_it_still_reads_one_company` |
| What a language model writes runs in the page | shown as plain text | `AssistantPage.test.tsx` |
| Strangers use a key whose terms do not allow them | an optional access code; 20 tries an hour for each client | `test_assistant.py::test_with_an_access_code_only_those_who_have_it_can_ask` |
| Questions to the model run up a bill | limits per person, company and installation, counted before the call; rounds and tokens per question | `test_assistant.py::test_questions_are_limited`, `::test_a_question_cannot_go_on_for_ever` |
| A forged log line (line break, or a made-up request id) | one JSON object per line; an id from outside is kept only if it is 8 to 64 letters, digits, `-` or `_` | `test_observe.py::test_a_line_break_cannot_forge_a_second_line`, `::test_an_id_from_outside_is_kept_only_when_it_is_harmless` |
| The numbers about all companies being read by a user | `GET /metrics` has a token of its own; without one configured it does not exist | `test_observe.py::test_the_numbers_are_for_the_operator_only` |
| A database error printing password hashes or card tokens | `hide_parameters` | `::test_a_database_error_does_not_print_the_values` |
| PostgreSQL's own error quoting a row (`DETAIL`) | the quoted part is masked in every log record | `test_guards.py::test_the_row_postgresql_quotes_is_masked` |
| The validation error echoing a password | input removed from 422 answers | `test_security_input.py::test_an_invalid_request_does_not_echo_what_was_sent` |

## Not covered

- **Row level security**, by decision ([ADR 0012](adr/0012-tenant-isolation-in-the-application.md)): isolation lives in the application's queries and the database does not enforce it by itself. The composite foreign keys do stop rows of two companies from being linked.
- **Email** is tried three times within seconds, by the API process itself. If the process stops in between, or the mail server is away for longer, the email is lost and the person asks again. A queue would have to store the codes, which the database now keeps only as hashes. Mailpit has no login and is for development only.
- **A client is an IP address.** Many clients together can use up the sign-in tries of one address and keep its owner out for 15 minutes: any limit per address can be used this way. Resetting the password lets the owner in at once.
- **`HttpOnly` and the Content-Security-Policy** make a script in the page unlikely and less useful, not harmless: one that did run could use the session while the page is open.
- **`docker compose` alone has no HTTPS.** `compose.https.yaml` adds it, and the [demo](deploy.md) has it from its host. A real domain was not tried.
- **The scans know what is known:** published vulnerabilities, and secrets that look like one.
- More: [ADR 0021](adr/0021-attempt-limits.md), [0024](adr/0024-several-companies.md) and [0025](adr/0025-ending-sessions.md), "Known limits".
