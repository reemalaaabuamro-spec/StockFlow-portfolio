# ADR 0030: a conversation with the assistant, open to every visitor

Date: 2026-12-31. Status: accepted. Changes [ADR 0028](0028-assistant.md) and [ADR 0029](0029-any-provider-for-the-assistant.md); the
model still only reads, and only one company.

## Problem

The assistant answered one question at a time, only about stock, and only for people with an access code. The owner wanted what people know
from their phones: write anything, get an answer, go on.

## Decision

- **A chat.** The browser keeps the conversation and sends the last 10 messages with each new one. The server stores nothing. A
  visitor can make up the assistant's part too; that wins nothing, because the tools decide what can be read, not the words.
- **Also general questions.** Facts about the shop still have to come from the tools, and those rows are shown under the answer.
- **Sales and deliveries, and the latest orders** became tools after the owner's first real question, "how is business today?", which the
  assistant could not answer. Our code adds up the periods (today, yesterday, this week and the one before, four weeks); the model only compares.
- **Amounts come with a note that they have no currency.** The first real answers called the same amounts riyals and dollars. One also
  called today "the same as yesterday" when yesterday was 0, so the model now thinks longer (`reasoning_effort` medium) and is told how to
  compare. Neither is a guarantee: the rows stay under every answer.
- **No access code on the demo.** That needs a provider whose agreement allows public visitors, so the demo's instructions moved from
  Gemini to Groq ([setup](../deploy.md)). The code stays possible for keys that need it.
- **Several models** in `ASSISTANT_MODEL`: the next is asked when one is busy, used up, or wrote a call its provider refuses.
- **Limits:** 30 messages a day for each person and client (visitors of the demo share its accounts), 100 per company, 100 for the installation.

## Alternatives

- **Keeping conversations in the database.** They could be opened again later, and would have to be protected and deleted.
- **Answering about the shop only.** Cheaper and safer from misuse, but not what was wanted. The daily limits hold the cost.

## Known limits

- Leaving the page forgets the conversation.
- The rows of earlier answers are not sent again; the model looks them up again when it needs them.
- One visitor with many addresses can use up the day for everyone.
- Answers to general questions come from the model's memory and can be wrong or old. The page says so.

- A day begins at midnight UTC, not where the shop is.
- Adding up the periods took about 0.2 s for a company with 200,000 orders and 500,000 deliveries (measured once on the development machine).

## Evidence

`tests/test_assistant.py`, `AssistantPage.test.tsx`.
