const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

/** What the API says when this browser's cookie now belongs to another account than the one a tab shows. */
export const ACCOUNT_CHANGED = "This browser is now signed in as another account";

/** status 0: no answer at all, so we do not know what the server did. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly retryAfter: string | null = null,
    readonly accountChanged = false,
  ) {
    super(message);
  }
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  headers?: Record<string, string>;
  /** The account this screen shows (its user id). With it the API refuses to act for another one (ADR 0019). */
  asUser?: number;
  /** The company this screen shows: the same person may have switched to another one in another tab (ADR 0024). */
  asCompany?: number;
  blob?: boolean; // a file to save, not JSON
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { ...options.headers };
  if (options.asUser !== undefined) headers["X-Expected-User"] = String(options.asUser);
  if (options.asCompany !== undefined) headers["X-Expected-Company"] = String(options.asCompany);
  let body: BodyInit | undefined;
  if (options.body instanceof FormData) body = options.body;
  else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    // The session is an HttpOnly cookie: the browser adds it, this code never sees it.
    response = await fetch(API_URL + path, { method: options.method ?? "GET", headers, body, credentials: "include" });
  } catch {
    throw new ApiError(0, "No answer from the server. Check your connection and try again.");
  }
  if (!response.ok) {
    const answer = await response.json().catch(() => null);
    const changed = response.status === 409 && answer?.detail === ACCOUNT_CHANGED;
    throw new ApiError(response.status, errorMessage(response.status, answer?.detail), response.headers.get("Retry-After"), changed);
  }
  if (options.blob) return (await response.blob()) as T;
  return response.status === 204 ? (undefined as T) : response.json();
}

/** detail is a sentence, or for 422 a list of {loc, msg}. */
export function errorMessage(status: number, detail: unknown): string {
  const text = Array.isArray(detail)
    ? detail.map((item) => `${item.loc?.slice(1).join(".")}: ${item.msg}`).join("; ")
    : typeof detail === "string"
      ? detail
      : "";
  const lead: Record<number, string> = {
    403: "You are not allowed to do this.",
    404: "Not found.",
    409: "This conflicts with the current state.",
    422: "Some values are not valid.",
  };
  if (lead[status]) return text ? `${lead[status]} ${text}` : lead[status];
  return text || `The request failed (${status}).`;
}
