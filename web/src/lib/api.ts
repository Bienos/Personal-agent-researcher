import { useMutation, useQuery, useQueryClient, type UseQueryOptions } from "@tanstack/react-query";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export function token(): string | null {
  try {
    return localStorage.getItem("dos-token");
  } catch {
    return null;
  }
}

/** Store (or clear) the deployment access token; the Layout's dialog calls this after a 401. */
export function setToken(t: string | null) {
  try {
    if (t) localStorage.setItem("dos-token", t);
    else localStorage.removeItem("dos-token");
  } catch {
    /* storage unavailable: the token lasts for this page only */
  }
}

export const AUTH_EVENT = "dos-auth-required";

/** Download an API export with the access token attached (a plain <a href> cannot send it). */
export async function download(path: string, filename: string) {
  const headers: Record<string, string> = {};
  const t = token();
  if (t) headers["Authorization"] = `Bearer ${t}`;
  const res = await fetch(path, { headers });
  if (res.status === 401) window.dispatchEvent(new Event(AUTH_EVENT));
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  if (init.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const t = token();
  if (t) headers["Authorization"] = `Bearer ${t}`;
  const res = await fetch(path, { ...init, headers });
  if (res.status === 401) window.dispatchEvent(new Event(AUTH_EVENT));
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg);
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("json") ? res.json() : res.text()) as Promise<T>;
}

export function useApi<T = any>(path: string | null, opts: Partial<UseQueryOptions<T>> = {}) {
  return useQuery<T>({
    queryKey: [path],
    queryFn: () => api<T>(path as string),
    enabled: !!path,
    staleTime: 30_000,
    ...opts,
  });
}

export function useApiMutation<TBody = any, TRes = any>(
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  pathFn: (b: TBody) => string,
  invalidate: string[] = [],
) {
  const qc = useQueryClient();
  return useMutation<TRes, ApiError, TBody>({
    mutationFn: (b: TBody) =>
      api<TRes>(pathFn(b), { method, body: method === "DELETE" ? undefined : JSON.stringify((b as any)?.body ?? b) }),
    onSuccess: () => {
      for (const p of invalidate) qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0] ?? "").startsWith(p) });
    },
  });
}

export const qs = (o: Record<string, any>) =>
  Object.entries(o)
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
    .join("&");
