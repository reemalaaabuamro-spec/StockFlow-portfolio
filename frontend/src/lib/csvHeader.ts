/** The columns the server needs (REQUIRED_COLUMNS in app/imports/service.py). */
export const REQUIRED_COLUMNS = ["sku", "name", "price"] as const;

/** How much of the file is read to find its first line. A header is far shorter. */
export const HEADER_BYTES = 64 * 1024;

/** The fields of one CSV line, as Python's csv module reads them: commas, double quotes, "" for a quote. */
function fields(line: string): string[] {
  const out: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (quoted) {
      if (c === '"' && line[i + 1] === '"') {
        field += '"';
        i++;
      } else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      out.push(field);
      field = "";
    } else field += c;
  }
  out.push(field);
  return out;
}

/**
 * The required columns missing from the first line of `start` (the beginning of the file), or null when it cannot
 * tell: no end of line in what was read, from a file longer than that. The server decides then; this check is only
 * a convenience and must never refuse a file that the server would take, so it compares exactly as the server does:
 * the byte order mark removed, no trimming, case kept.
 */
export function missingColumns(start: string, wholeFile: boolean): string[] | null {
  const text = start.replace(/^\uFEFF/, "");
  const end = text.search(/\r?\n/);
  if (end === -1 && !wholeFile) return null;
  const header = end === -1 ? text : text.slice(0, end);
  const names = header === "" ? [] : fields(header);
  return REQUIRED_COLUMNS.filter((column) => !names.includes(column));
}

/** Reads the start of the file and checks its header. */
export async function checkHeader(file: File): Promise<string[] | null> {
  const start = await file.slice(0, HEADER_BYTES).text();
  return missingColumns(start, file.size <= HEADER_BYTES);
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
