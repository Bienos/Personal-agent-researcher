import { Bookmark, BookmarkCheck, Download, Save } from "lucide-react";
import { useState } from "react";
import { useApi, useApiMutation } from "../lib/api";
import { Button } from "./ui";

/** Toggle a bookmark for any record (product, document, opportunity, ...). */
export function BookmarkButton({ type, id, label }: { type: string; id: string; label?: string }) {
  const list = useApi<any[]>("/api/bookmarks");
  const existing = list.data?.find((b) => b.target_type === type && b.target_id === id);
  const add = useApiMutation("POST", () => "/api/bookmarks", ["/api/bookmarks"]);
  const del = useApiMutation("DELETE", (b: { id: number }) => `/api/bookmarks/${b.id}`, ["/api/bookmarks"]);
  return (
    <Button size="sm" variant="ghost" title={existing ? "Remove bookmark" : "Bookmark"}
      onClick={() => existing ? del.mutate({ id: existing.id }) : add.mutate({ target_type: type, target_id: id, label } as any)}>
      {existing ? <BookmarkCheck size={14} className="text-accent" /> : <Bookmark size={14} />}
      <span className="sr-only">{existing ? "Remove bookmark" : "Bookmark"}</span>
    </Button>
  );
}

export function ExportButton({ dataset }: { dataset: string }) {
  return (
    <div className="inline-flex gap-1">
      <a href={`/api/export/${dataset}?format=csv`} className="inline-flex items-center gap-1 px-2 py-1 text-[12px] border border-line rounded-lg hover:bg-panel2 text-dim no-underline">
        <Download size={12} />CSV
      </a>
      <a href={`/api/export/${dataset}?format=json`} className="inline-flex items-center gap-1 px-2 py-1 text-[12px] border border-line rounded-lg hover:bg-panel2 text-dim no-underline">
        JSON
      </a>
    </div>
  );
}

/** Save and restore a workspace's filter state. */
export function SavedViews<T extends object>({ workspace, state, onLoad }: { workspace: string; state: T; onLoad: (s: T) => void }) {
  const views = useApi<any[]>(`/api/views?workspace=${workspace}`);
  const save = useApiMutation("POST", () => "/api/views", ["/api/views"]);
  const [name, setName] = useState("");
  return (
    <div className="inline-flex items-center gap-1.5">
      <select aria-label="Load saved view" className="bg-panel border border-line rounded-lg px-2 py-1 text-[12px]" value=""
        onChange={(e) => { const v = views.data?.find((x) => String(x.id) === e.target.value); if (v) onLoad(v.state); }}>
        <option value="">Saved views ({views.data?.length ?? 0})</option>
        {views.data?.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
      </select>
      <input aria-label="View name" value={name} onChange={(e) => setName(e.target.value)} placeholder="View name"
        className="bg-panel border border-line rounded-lg px-2 py-1 text-[12px] w-28" />
      <Button size="sm" disabled={!name || save.isPending} onClick={() => save.mutate({ workspace, name, state } as any, { onSuccess: () => setName("") })}>
        <Save size={12} />Save
      </Button>
      {save.error && <span className="text-[11px] text-red-500">{save.error.message}</span>}
    </div>
  );
}
