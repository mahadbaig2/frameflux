"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { AppShell } from "@/components/layout/AppShell";
import { api, authFetch, type ApiEvent, type ApiSource } from "@/lib/api";
import type { ZoneConfig } from "@/types/contracts";

const field = "w-full rounded-md border border-[#334155] bg-[#0B1119] px-3 py-2 text-sm";
const panel = "space-y-4 rounded-lg border border-[#252D38] bg-[#10151B] p-4";
const action = "rounded-md bg-[#2DD4BF] px-4 py-2 text-sm font-semibold text-[#090C10] disabled:opacity-50";

type Match = {
  scan_id: string; session_id: string; unit_id: string; camera: string; from_zone: string; to_zone: string;
  departed_s: number; arrived_s: number; recorded_at: string;
  evidence_event_ids: string[];
  clip: { status: string; url?: string; start_s: number; end_s: number };
};

function cameraZones(source?: ApiSource): ZoneConfig[] {
  const zones = source?.config?.zones;
  return Array.isArray(zones) ? zones as ZoneConfig[] : [];
}

type Result = { sku: string | null; matches: Match[]; status: string; truncated: boolean };

async function post<T>(path: string, body: FormData | string) {
  const res = await authFetch("/api/v1/warehouse/" + path, {
    method: "POST", body,
    headers: typeof body === "string" ? { "Content-Type": "application/json" } : undefined,
  });
  if (!res.ok) {
    const payload = await res.json().catch(() => null);
    throw new Error(typeof payload?.detail === "string" ? payload.detail : "Request failed. Check the inputs and try again.");
  }
  return res.json() as Promise<T>;
}

function EvidenceClip({ clip }: { clip: Match["clip"] }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [failed, setFailed] = useState(false);
  if (!clip.url || failed) {
    const messages: Record<string, string> = {
      expired: "The source recording has expired.",
      not_recorded: "This live session was not recorded.",
      missing: "The source recording is missing.",
    };
    return <p className="text-sm text-[#94A3B8]">{failed ? "The recording is no longer available." : messages[clip.status] ?? "No recording is linked to this session."}</p>;
  }
  const start = (video: HTMLVideoElement) => Math.min(clip.start_s, video.duration);
  return <div className="space-y-2">
    <video ref={ref} controls playsInline muted preload="metadata" aria-label="Movement clip"
      className="max-h-[50vh] w-full rounded bg-black" src={clip.url}
      onError={() => setFailed(true)}
      onLoadedMetadata={(event) => { event.currentTarget.currentTime = start(event.currentTarget); }}
      onTimeUpdate={(event) => {
        const video = event.currentTarget;
        if (video.currentTime >= clip.end_s && !video.paused) video.pause();
      }} />
    <button type="button" className="text-sm text-[#2DD4BF] underline" onClick={() => {
      const video = ref.current;
      if (!video) return;
      video.currentTime = start(video);
      void video.play().catch(() => {});
    }}>Play matching segment</button>
  </div>;
}

export default function WarehousePage() {
  const [sources, setSources] = useState<ApiSource[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [entryRefresh, refreshEntries] = useState(0);
  const [entries, setEntries] = useState<ApiEvent[]>([]);
  const [entry, setEntry] = useState("");
  const [sku, setSku] = useState("");
  const [unit, setUnit] = useState("");
  const [question, setQuestion] = useState("");
  const [results, setResults] = useState<Result | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [scanStatus, setScanStatus] = useState("");
  const [searchError, setSearchError] = useState("");
  const [searching, setSearching] = useState(false);
  const [saving, setSaving] = useState(false);

  function selectSource(source: ApiSource | undefined) {
    const configured = cameraZones(source);
    setSourceId(source?.id ?? "");
    setFrom(configured[0]?.id ?? "");
    setTo(configured[1]?.id ?? "");
    setEntry("");
    setResults(null);
    setOpen(null);
  }

  useEffect(() => {
    let active = true;
    api.listSources().then(data => {
      if (!active) return;
      setSources(data);
      selectSource(data.find(source => Array.isArray(source.config?.zones) && source.config.zones.length >= 2) ?? data[0]);
    }).catch(() => { if (active) setSearchError("Camera sources could not be loaded."); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!sourceId || !from) return;
    let active = true;
    api.listEvents({ stream_id: sourceId, event_type: "object_entered_zone", limit: 100 })
      .then(events => {
        if (active) setEntries(events.filter(event => event.geometry_id === from && event.track_id && !event.gap_flag));
      }).catch(() => { if (active) setScanStatus("Zone entries could not be loaded."); });
    return () => { active = false; };
  }, [sourceId, from, entryRefresh]);

  const zones = cameraZones(sources.find(source => source.id === sourceId));
  const ready = !!(sourceId && from && to && from !== to);

  async function importLog(file: File) {
    setSaving(true);
    setScanStatus("");
    try {
      const body = new FormData();
      body.set("file", file);
      const result = await post<{ imported: number; repeated: number }>("scans", body);
      setScanStatus(result.imported + " added · " + result.repeated + " already imported");
      return true;
    } catch (error) {
      setScanStatus(error instanceof Error ? error.message : "Scan log could not be imported.");
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function saveScan(event: FormEvent) {
    event.preventDefault();
    const row = [crypto.randomUUID(), sku.trim(), unit.trim(), entry].join(",");
    const file = new File(["scan_id,sku,unit_id,entry_event_id\n" + row + "\n"], "scan.csv", { type: "text/csv" });
    if (await importLog(file)) {
      setSku("");
      setUnit("");
    }
  }

  async function search(event: FormEvent) {
    event.preventDefault();
    setSearchError("");
    setResults(null);
    setOpen(null);
    setSearching(true);
    try {
      setResults(await post<Result>("movements", JSON.stringify({
        source_id: sourceId, from_zone_id: from, to_zone_id: to, question,
      })));
    } catch (error) {
      setSearchError(error instanceof Error ? error.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  }

  return <AppShell title="Warehouse Search" subtitle="Find inventory moves and review the matching footage">
    <div className="mx-auto grid max-w-5xl gap-4">
      <section className={panel}>
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="space-y-2 text-xs text-[#94A3B8]">Camera or recording
            <select className={field + " text-[#F0F4F8]"} value={sourceId} disabled={searching}
              onChange={e => selectSource(sources.find(source => source.id === e.target.value))}>
              {sources.map(source => <option key={source.id} value={source.id}>{source.name}</option>)}
            </select>
          </label>
          <label className="space-y-2 text-xs text-[#94A3B8]">Origin zone
            <select className={field + " text-[#F0F4F8]"} value={from} disabled={searching} onChange={e => {
              setFrom(e.target.value); setEntries([]); setEntry(""); setResults(null);
            }}>{zones.map(zone => <option key={zone.id} value={zone.id}>{zone.name}</option>)}</select>
          </label>
          <label className="space-y-2 text-xs text-[#94A3B8]">Destination zone
            <select className={field + " text-[#F0F4F8]"} value={to} disabled={searching} onChange={e => {
              setTo(e.target.value); setResults(null);
            }}>{zones.map(zone => <option key={zone.id} value={zone.id}>{zone.name}</option>)}</select>
          </label>
        </div>
        {!ready && <p className="text-sm text-[#94A3B8]">Draw and save two distinct zones for this source in the <Link href="/monitor" className="text-[#2DD4BF] underline">monitor</Link>.</p>}
        <form onSubmit={search} className="flex flex-wrap items-end gap-2">
          <label className="min-w-52 flex-1 space-y-2 text-xs text-[#94A3B8]">Movement question
            <input className={field + " text-[#F0F4F8]"} required maxLength={240} value={question} placeholder="When did SKU47 move?" onChange={e => setQuestion(e.target.value)} />
          </label>
          <button className={action} disabled={!ready || searching}>{searching ? "Searching…" : "Search moves"}</button>
        </form>
        {searchError && <p role="alert" className="text-sm text-[#FBBF24]">{searchError}</p>}
      </section>

      {results && <section className={panel} aria-live="polite">
        <h2 className="font-semibold">{results.sku ? results.sku + " movements" : "Movement search"}</h2>
        {results.status === "unsupported" && <p>Enter a SKU or ask “When did SKU47 move?”</p>}
        {results.status === "insufficient_evidence" && <p>No recorded move matches this SKU and zone pair. Check the scan log and the zone observations.</p>}
        {results.truncated && <p className="text-sm text-[#94A3B8]">Search covered the 100 most recent matching scans.</p>}
        {results.matches.map(match => <article key={match.scan_id} className="space-y-3 rounded-lg border border-[#334155] bg-[#0B1119] p-4">
          <h3 className="font-medium">{match.unit_id} · {match.from_zone} → {match.to_zone}</h3>
          <p className="text-sm text-[#94A3B8]">{match.camera} · left at {match.departed_s.toFixed(2)} s · arrived at {match.arrived_s.toFixed(2)} s into the source</p>
          <p className="text-xs text-[#94A3B8]">Scan {match.scan_id} · arrival logged {new Date(match.recorded_at).toLocaleString()} · session {match.session_id.slice(0, 8)}</p>
          {open === match.scan_id ? <EvidenceClip key={match.scan_id} clip={match.clip} /> :
            <button className="text-sm text-[#2DD4BF] underline" onClick={() => setOpen(match.scan_id)}>
              {match.clip.status === "available" ? "Review clip" : "View playback status"}
            </button>}
          <details className="text-xs text-[#94A3B8]"><summary>Observation IDs</summary>{match.evidence_event_ids.join(" · ")}</details>
        </article>)}
      </section>}

      <section className={panel}>
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-semibold">Scan log</h2>
          <button type="button" className="text-xs text-[#2DD4BF] underline"
            onClick={() => refreshEntries(value => value + 1)}>Refresh zone entries</button>
        </div>
        <p className="text-sm text-[#94A3B8]">Link a scanned unit to its observed entry into the origin zone. Verify the track before saving.</p>
        <form onSubmit={saveScan} className="grid items-end gap-3 sm:grid-cols-[2fr_1fr_1fr_auto]">
          <label className="space-y-2 text-xs">Origin observation
            <select className={field} required value={entry} onChange={e => setEntry(e.target.value)}>
              <option value="">Choose entry</option>
              {entries.map(event => <option key={event.id} value={event.id}>
                {event.object_class} #{event.track_id} · {(event.confirmation_us / 1e6).toFixed(2)} s · {event.session_id.slice(0, 8)}
              </option>)}
            </select>
          </label>
          <label className="space-y-2 text-xs">SKU<input className={field} required pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}" value={sku} onChange={e => setSku(e.target.value)} placeholder="SKU47" /></label>
          <label className="space-y-2 text-xs">Pallet or carton ID<input className={field} required pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}" value={unit} onChange={e => setUnit(e.target.value)} placeholder="PALLET-12" /></label>
          <button className={action} disabled={!entry || saving}>Save scan</button>
        </form>
        <div className="flex flex-wrap items-center gap-4 text-xs">
          <label>Import CSV <input type="file" accept=".csv,text/csv" disabled={saving}
            onChange={e => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void importLog(file); }} /></label>
          <a className="text-[#2DD4BF] underline" download="frameflux-scans.csv"
            href="data:text/csv,scan_id%2Csku%2Cunit_id%2Centry_event_id%0A">Download CSV header</a>
          {entry && <span className="break-all text-[#94A3B8]">Selected entry ID {entry}</span>}
        </div>
        {scanStatus && <p role="status" className="text-sm text-[#94A3B8]">{scanStatus}</p>}
      </section>
    </div>
  </AppShell>;
}
