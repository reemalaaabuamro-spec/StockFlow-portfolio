import { expect, test } from "vitest";
import { greeting } from "./greeting";

const at = (hour: number) => new Date(2026, 11, 21, hour, 0);

test("the part of the day follows the hour, and only the first name is used", () => {
  expect(greeting("Reem Abu Amro", at(5))).toBe("Good morning, Reem");
  expect(greeting("Reem", at(11))).toBe("Good morning, Reem");
  expect(greeting("Reem", at(12))).toBe("Good afternoon, Reem");
  expect(greeting("  Omar   Said ", at(17))).toBe("Good afternoon, Omar");
  expect(greeting("Sami", at(18))).toBe("Good evening, Sami");
  expect(greeting("Sami", at(0))).toBe("Good morning, Sami");
});
