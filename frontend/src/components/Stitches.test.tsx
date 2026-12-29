import { expect, test } from "vitest";
import { MOTIF } from "./Stitches";

test("every row of the motif is equally long, or the pattern breaks where it repeats", () => {
  expect(new Set(MOTIF.map((row) => row.length)).size).toBe(1);
  expect(MOTIF.join("")).toMatch(/^[xo.]+$/);
});
