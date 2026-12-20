import { expect, test } from "vitest";
import { formatTime, parseServerTime } from "./Time";

const now = new Date("2026-12-20T17:40:00Z");
const ago = (value: string) => formatTime(parseServerTime(value), now);

test("a time without a zone is read as UTC", () => {
  expect(parseServerTime("2026-12-20T17:20:00").toISOString()).toBe("2026-12-20T17:20:00.000Z");
  expect(parseServerTime("2026-12-20T19:20:00+02:00").toISOString()).toBe("2026-12-20T17:20:00.000Z");
  expect(parseServerTime("2026-12-20T17:20:00.123456").toISOString()).toBe("2026-12-20T17:20:00.123Z");
});

test("under a day says how long ago, older shows date and time", () => {
  expect(ago("2026-12-20T17:39:30")).toBe("just now");
  expect(ago("2026-12-20T17:12:00")).toBe("28 min ago");
  expect(ago("2026-12-20T14:00:00")).toBe("3 h ago");
  // The clock part is in the zone of whoever runs this, so only its shape is checked.
  expect(ago("2026-12-18T17:20:00")).toMatch(/^Dec 1[89], 2026 · \d\d:\d\d$/);
});

test("a time ahead of us is shown as a date, not as just now", () => {
  expect(ago("2026-12-23T17:40:00")).toMatch(/^Dec 2[34], 2026 · \d\d:\d\d$/);
});
