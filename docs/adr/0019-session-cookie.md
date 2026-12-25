# ADR 0019: the browser's session is an HttpOnly cookie

Date: 2026-12-21. Status: accepted. Logging out now ends the token too: [ADR 0025](0025-ending-sessions.md).

## Context

The page kept its token in a JavaScript variable: a refresh forgot it and sent the person back to the login page.
Keeping it in `localStorage` would survive the refresh, but any script running in the page (an XSS) could read it
and use it from anywhere for its hour. A cookie marked `HttpOnly` survives the refresh and no script can read it. But
the browser then adds it to every request to the API, also one that another page makes it send (CSRF), and one cookie
serves every tab of the browser.

The page (`127.0.0.1:5173`) and the API (`127.0.0.1:8000`) are different origins but the same **site**: the port
does not count. `SameSite` therefore does not separate them from anything else on that host, nor, in a real
installation, from another subdomain of the same domain.

## Decision

- **Sign-in decides by the `Origin` header** (`POST /auth/login`, `POST /invitations/accept`), before any work:
  our page (`FRONTEND_ORIGIN`) gets a cookie and a body without the token (`{"token_type": "cookie"}`); no `Origin`
  (a program: tests, scripts, Locust) or the API's own origin (`/docs`) gets the token in the body, as before; any
  other page gets 403 (login CSRF: being signed in to an attacker's account). An invitation refused this way stays
  open.
- **The cookie:** `stockflow_session`, `HttpOnly; SameSite=Strict; Path=/`, no `Domain`, `Max-Age` = the token's
  hour, `Secure` when `FRONTEND_ORIGIN` is `https`. Its value is the same JWT as the Bearer token. `Strict` costs
  nothing here: the page itself loads without the cookie, and its requests to the API are same-site.
- **CSRF:** a request with the cookie and a method that changes something (POST, PUT, PATCH, DELETE) must carry
  `Origin` = `FRONTEND_ORIGIN`, else 403. This also covers the CSV upload, which a plain HTML form can send.
  `GET` changes nothing anywhere, as before. Bearer requests are not checked: no browser adds that header by itself.
- **Cookie and Bearer together: 400.** Two answers to "who is calling" are refused, not settled by a hidden rule.
- **One cookie, several tabs:** every cookie request sends `X-Expected-User` (the user id the tab shows, from
  `GET /me`); a different account answers 409 and the tab switches to the cookie's account from an empty cache and
  says so. Without it, a tab still showing Noor after another tab signed in to Quds would create products or
  invitations in Quds: tenant isolation stops only requests that name another company's rows. `GET /me` does not
  need the header: it is how a page learns whose the cookie is. A missing header is 400. A custom header also
  makes a cross-origin request need a preflight, which CORS refuses for other origins: a second line against CSRF.
- **CORS** `allow_credentials=True`, with the one exact origin (a wildcard is still refused at start).
- **Logout:** `POST /auth/logout` (no login needed; from another page with a cookie: 403) answers with an expired
  cookie. The token itself is not revoked (option A). A server-side sessions table (option B: real logout, "log out
  everywhere") is a known limit.
- **The page** asks `GET /me` on opening and shows "Loading…" meanwhile, not the login form. A login waits for an
  earlier logout to be answered: otherwise the late logout would remove the new cookie.

## Evidence

- `tests/test_session_cookie.py`: the cookie's attributes, no token for our page, a token for programs and `/docs`,
  sign-in from four other origins refused (another port of `127.0.0.1`, `localhost:5173` and `null` included), forged changes refused and
  nothing changed, the two-tab case, cookie and token together, expiry, logout, invitation stays open when refused,
  tenant isolation through the cookie, the CORS preflight. And every endpoint of the policy list, sent with a cookie
  and another account's id: 409 and nothing changed (only `GET /me` answers). The role tests could not show this:
  they send Bearer tokens. Proved by moving `GET /suppliers` to `session_owner`: only this test failed.
- Mutation checks, 14 on the server and 9 on the page, each caught by a test. One survived at first: removing the
  "Loading…" screen. `Refresh.test.tsx` was written for it.
- CI starts the stack and checks with curl: login from another page 403, the cookie is HttpOnly, it opens `/me`, a
  forged change with it is 403.

## Consequences

- One account per browser. The demo company switch now switches every tab (each then follows, see above).
- Using `/docs` with "Authorize" in a browser that is also signed in to the page sends both: 400. Use another
  browser profile for `/docs`.
- No HTTPS here, so no `Secure` locally. Whether Chrome would keep a `Secure` cookie on `http://127.0.0.1` was not
  tried.
- Still one hour, also while working: no renewal. A copied cookie works until it expires; logout does not stop it.
- `HttpOnly` stops a script from carrying the session away, not from using it while the page is open.

## Revisit when

The page is served over HTTPS (turn `Secure` on and test it), people ask to stay signed in longer, or "log out
everywhere" is needed: then sessions in the database.
