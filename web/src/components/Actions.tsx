import { Bookmark, BookmarkCheck, Download, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { download, useApi, useApiMutation } from "../lib/api";
import { Button } from "./ui";

/** Toggle a bookmark for any record (product, document, opportunity, ...). */
export function BookmarkButton({ type, id, label }: { type: string; id: string; label?: string }) {
  const list = useApi<any[]>("/api/bookmarks");
  const existing = list.data?.find((b) => b.target_type === type && b.target_id === id);
  const add = useApiMutation("POST", () => "/api/bookmarks", ["/api/bookmarks"]);
  const del = useApiMutation("DELETE", (b: { id: number }) => `/api/bookmarks/${b.id}`, ["/api/bookmarks"]);
  const err = add.error ?? del.error;
  return (
    // `relative` anchors the visually hidden label (position:absolute) to the button; otherwise it lands at the page's
    // far edge inside a scrolling table and makes the whole page scroll sideways
    <Button size="sm" variant="ghost" className="relative" title={err ? `Bookmark failed: ${err.message}` : existing ? "Remove bookmark" : "Bookmark"}
      onClick={() => existing ? del.mutate({ id: existing.id }) : add.mutate({ target_type: type, target_id: id, label } as any)}>
      {existing ? <BookmarkCheck size={14} className="text-accent" /> : <Bookmark size={14} className={err ? "text-red-500" : undefined} />}
      <span className="sr-only">{err ? `Bookmark failed: ${err.message}` : existing ? "Remove bookmark" : "Bookmark"}</span>
    </Button>
  );
}

export function ExportButton({ dataset }: { dataset: string }) {
  const [err, setErr] = useState<string | null>(null);
  const cls = "inline-flex items-center gap-1 px-2 py-1 text-[12px] border border-line rounded-lg hover:bg-panel2 text-dim";
  const get = (fmt: "csv" | "json") => {
    setErr(null);
    download(`/api/export/${dataset}?format=${fmt}`, `${dataset}.${fmt}`).catch((e) => setErr(e.message));
  };
  return (
    <div className="inline-flex gap-1 items-center">
      <button type="button" className={cls} onClick={() => get("csv")}><Download size={12} />CSV</button>
      <button type="button" className={cls} onClick={() => get("json")}>JSON</button>
      {err && <span role="alert" className="text-[11.5px] text-red-500">Export failed: {err}</span>}
    </div>
  );
}

/** Save and restore a workspace's filter state. */
export function SavedViews<T extends object>({ workspace, state, onLoad }: { workspace: string; state: T; onLoad: (s: T) => void }) {
  const views = useApi<any[]>(`/api/views?workspace=${workspace}`);
  const save = useApiMutation("POST", () => "/api/views", ["/api/views"]);
  const del = useApiMutation("DELETE", (v: { id: number }) => `/api/views/${v.id}`, ["/api/views"]);
  const [name, setName] = useState("");
  const [loaded, setLoaded] = useState<{ id: number; name: string } | null>(null);
  return (
    <div className="inline-flex items-center gap-1.5">
      <select aria-label="Load saved view" className="bg-panel border border-line rounded-lg px-2 py-1 text-[12px]" value=""
        onChange={(e) => { const v = views.data?.find((x) => String(x.id) === e.target.value); if (v) { onLoad(v.state); setLoaded({ id: v.id, name: v.name }); } }}>
        <option value="">Saved views ({views.data?.length ?? 0})</option>
        {views.data?.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
      </select>
      {loaded && (
        <Button size="sm" variant="ghost" title={`Delete the saved view "${loaded.name}"`} aria-label={`Delete saved view ${loaded.name}`} disabled={del.isPending}
          onClick={() => del.mutate({ id: loaded.id }, { onSuccess: () => setLoaded(null) })}><Trash2 size={12} /></Button>
      )}
      <input aria-label="View name" value={name} onChange={(e) => setName(e.target.value)} placeholder="View name"
        className="bg-panel border border-line rounded-lg px-2 py-1 text-[12px] w-28" />
      <Button size="sm" disabled={!name || save.isPending} onClick={() => save.mutate({ workspace, name, state } as any, { onSuccess: () => setName("") })}>
        <Save size={12} />Save
      </Button>
      {(save.error || del.error) && <span className="text-[11px] text-red-500">{(save.error ?? del.error)?.message}</span>}
    </div>
  );
}
