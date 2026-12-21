import { expect, test } from "vitest";
import { fileSize, missingColumns } from "./csvHeader";

test("a header with the three columns, in any order and with others, misses nothing", () => {
  expect(missingColumns("sku,name,price\nA,Laptop,5\n", true)).toEqual([]);
  expect(missingColumns("price,supplier,name,sku\r\n", true)).toEqual([]);
  expect(missingColumns("sku,name,price", true)).toEqual([]); // the whole file is one line
});

test("read as the server reads it: byte order mark removed, quotes understood", () => {
  expect(missingColumns("\uFEFFsku,name,price\n", true)).toEqual([]); // Excel's "CSV UTF-8"
  expect(missingColumns('"sku","name","price"\n', true)).toEqual([]);
  expect(missingColumns('"a,b",sku,name,price\n', true)).toEqual([]); // a comma inside quotes is no separator
});

test("never laxer than the server: case and spaces count, as they do there", () => {
  expect(missingColumns("SKU,name,price\n", true)).toEqual(["sku"]);
  expect(missingColumns("sku, name, price\n", true)).toEqual(["name", "price"]);
  expect(missingColumns("sku;name;price\n", true)).toEqual(["sku", "name", "price"]); // semicolons are not commas
});

test("an empty file or an empty first line misses everything", () => {
  expect(missingColumns("", true)).toEqual(["sku", "name", "price"]);
  expect(missingColumns("\nsku,name,price\n", true)).toEqual(["sku", "name", "price"]); // the server reads line 1 only
});

test("no end of line in the part that was read, of a longer file: cannot tell, so nothing is blocked", () => {
  expect(missingColumns("x".repeat(100), false)).toBeNull();
});

test("sizes", () => {
  expect(fileSize(512)).toBe("512 B");
  expect(fileSize(1536)).toBe("1.5 KB");
  expect(fileSize(3 * 1024 * 1024)).toBe("3.0 MB");
});
