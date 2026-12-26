const TOKEN_KEY = "twiggy-token";

export const session = {
  get token() {
    return localStorage.getItem(TOKEN_KEY);
  },
  set token(value: string | null) {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
    window.dispatchEvent(new Event("twiggy-session"));
  },
};

async function request(path: string, method: string, body?: unknown, signal?: AbortSignal, extra = {}) {
  const headers: Record<string, string> = { ...extra };
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}`, {
    method,
    headers,
    signal,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.ok) return response;
  if (response.status === 401 && session.token) session.token = null;
  const problem = await response.json().catch(() => null);
  const invalid = problem?.detail?.[0];
  throw new Error(
    problem?.error?.message ??
      (invalid ? `${invalid.loc.at(-1)}: ${invalid.msg}` : "Twiggy isn't responding. Try again."),
  );
}

export async function api<T>(path: string, method = "GET", body?: unknown, headers = {}): Promise<T> {
  const response = await request(path, method, body, undefined, headers);
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Read server-sent events with fetch, because EventSource can't send an Authorization header. */
export async function* stream<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): AsyncGenerator<T> {
  const response = await request(path, options.method ?? "GET", options.body, options.signal);
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop()!;
    for (const event of events) yield JSON.parse(event.slice("data: ".length));
  }
}

export const rupees = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;
