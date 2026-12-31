# ADR 0029: the assistant works with any provider, also a free one

Date: 2026-12-29. Status: accepted, changed by [ADR 0030](0030-a-conversation-with-the-assistant.md) (no code on the demo). Changes the provider part of [ADR 0028](0028-assistant.md); its rules stay.

## Problem

The assistant used one provider's own library, and that provider has no free allowance. The owner of the demo does not want to pay for it.

## Decision

- **One common format.** The code sends "chat completions" requests with `httpx`, which was here already. Many providers accept this
  format, so the provider is three settings: `ASSISTANT_URL`, `ASSISTANT_API_KEY`, `ASSISTANT_MODEL`. One dependency less.
- **Our own loop** instead of the library's: at most 5 rounds, 3 look-ups in each. A tool call goes back exactly as it came, because
  some providers sign it. A wrong or unknown call gets an answer the model can read, not an error page.
- **An access code** (`ASSISTANT_ACCESS_CODE`, optional). A free key often comes with rules about who may be served, and a public page
  serves everybody. With a code, only people the owner gave it to can ask. Tries are limited to 20 an hour for each client.
- **A busy model** (503) is asked again after 1 and 3 seconds, then the page says that it is busy. The first real question on the demo
  met one.
- **The page says** that questions go to an outside service.

## Alternatives

- **One adapter for each provider.** Uses all that each one offers, and is more code than this feature needs.
- **Fixed questions without a model.** Free and exact, but nobody could ask in their own words.
- **Guessing the visitor's country from the address.** Often wrong, and a wrong guess breaks the provider's rules.
- **A small model on our own server.** The free host has 512 MB of memory.

## Known limits

- The model must accept tools and `reasoning_effort`.
- Free allowances change without notice. When one is used up, the page says so and the forecast still works.
- With a free key the provider may use questions and answers to improve its products, so it is for the demo's invented data only.
- "The common format" differs in details between providers. The tests play a model; a real one has to be tried after every change of provider.

## Evidence

`tests/test_assistant.py`, `AssistantPage.test.tsx`; 20 protections removed one at a time, each caught by a test in the end.
