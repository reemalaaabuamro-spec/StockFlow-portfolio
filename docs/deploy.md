# The live demo

One free container on [Render](https://render.com) shows the whole application: the page, the API, the workers, the
fake providers and PostgreSQL (`scripts/demo_server.py`, `deploy/demo/Dockerfile`, `render.yaml`).

## Put it online

1. Make an account on <https://dashboard.render.com/register>, with "GitHub".
2. Open <https://dashboard.render.com/blueprint/new?repo=https://github.com/reemalaaabuamro-spec/StockFlow-portfolio>
   and press **Apply**. Render reads `render.yaml`.
3. When the build is done, the address is at the top of the page of the service. Put it at the top of the README, and
   under "About" on GitHub.

From then on, each push to `master` whose CI passes is put online by itself. There are no secrets to enter: the
container makes its own on every start.

## What a visitor should know

- Free services sleep after 15 minutes without a visitor. The next visit wakes it, which takes a minute or more.
- **Nothing is kept.** Every start begins with the same demo data. That also undoes whatever the last visitor did,
  which matters because the demo accounts and their password are public.
- No email is sent. A new company can therefore sign in without confirming its address (`DEMO_SKIP_CONFIRMATION`, for
  this demo only: anyone could use an address that is not theirs). "Forgot your password?" does not work. Inviting does:
  the page shows the link.
- The registration page does not say that companies are erased; the README does.

## The assistant's chat, for free

Without these settings the assistant shows its forecast only. Groq has a free plan that needs no card, and its
[agreement](https://console.groq.com/docs/legal/services-agreement) (3.1, read 2026-12-31) allows an application to serve its own visitors:

1. Make an account (18 or older) and a key on <https://console.groq.com/keys>.
2. On Render, open the service, then **Environment**, and set:
   - `ASSISTANT_API_KEY`: the key. Never put it in the repository.
   - `ASSISTANT_URL`: `https://api.groq.com/openai/v1`
   - `ASSISTANT_MODEL`: `openai/gpt-oss-120b,openai/gpt-oss-20b`. The second is asked when the first is busy or has used up its day.
   - No `ASSISTANT_ACCESS_CODE`: then every signed-in visitor can ask.
3. Ask something and compare the answer with "The numbers it was given".

The free plan has [limits](https://console.groq.com/docs/rate-limits) for each model, and one message takes one to five requests. When they are used up
the chat says so and works again later.

**A key that may not serve everybody** needs `ASSISTANT_ACCESS_CODE`. Google's free Gemini key is one: its
[terms](https://aistudio.google.com/docs/terms) exclude users in the European Economic Area, Switzerland and the United Kingdom.

## Why one container

Free hosts give one small web service and no background workers, and a free database usually expires or needs a second
account. The page and the API must also share one site: the session cookie is `SameSite=Strict`, and two
`onrender.com` addresses count as two sites. So the API is under `/api`.

This is for showing only. For real use the parts run separately as in `compose.yaml`, with a database that is kept and
[backed up](backup.md), real providers, a mail server, and HTTPS in front.
