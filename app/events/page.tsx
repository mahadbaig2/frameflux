"use client";

import { useCallback, useEffect, useState } from "react";
import { Download, Search, Trash2 } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { api, type ApiEvent } from "@/lib/api";

export default function EventsPage() {
  const [events, setEvents] = useState<ApiEvent[]>([]);
  const [query, setQuery] = useState("");
  const [eventType, setEventType] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await api.listEvents({
        q: query.trim() || undefined,
        event_type: eventType || undefined,
        limit: 100,
      });
      setEvents(data);
    } catch {
      // ignore
    }
  }, [query, eventType]);

  useEffect(() => {
    let active = true;
    api
      .listEvents({
        q: query.trim() || undefined,
        event_type: eventType || undefined,
        limit: 100,
      })
      .then((data) => {
        if (active) setEvents(data);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [query, eventType]);

  function exportCsv() {
    const header = "id,event_type,object_class,track_id,confidence_max,offset_s,source_name,committed_at\n";
    const rows = events
      .map((e) =>
        [
          e.id,
          e.event_type,
          e.object_class,
          e.track_id ?? "",
          e.confidence_max.toFixed(3),
          (e.confirmation_us / 1_000_000).toFixed(2),
          `"${e.source_name.replaceAll('"', '""')}"`,
          e.committed_at ?? "",
        ].join(","),
      )
      .join("\n");
    const blob = new Blob([header + rows], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "frameflux-events.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <AppShell
      title="Event Explorer"
      subtitle="Persisted temporal events across sessions"
      actions={
        <>
          <a
            download="frameflux-events.json"
            href={`data:application/json,${encodeURIComponent(JSON.stringify(events, null, 2))}`}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#252D38] bg-[#151B23] px-3 py-1.5 text-xs hover:border-[#2DD4BF]/50"
          >
            <Download size={14} /> JSON
          </a>
          <button
            type="button"
            onClick={exportCsv}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#252D38] bg-[#151B23] px-3 py-1.5 text-xs hover:border-[#2DD4BF]/50"
          >
            <Download size={14} /> CSV
          </button>
          <button
            type="button"
            onClick={() => {
              if (confirm("Delete all saved events?")) {
                void api.clearEvents().then(load);
              }
            }}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#F87171]/40 bg-[#F87171]/10 px-3 py-1.5 text-xs text-[#F87171]"
          >
            <Trash2 size={14} /> Clear All
          </button>
        </>
      }
    >
      <div className="mb-4 flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search size={14} className="absolute left-3 top-2.5 text-[#64748B]" />
          <input
            type="text"
            placeholder="Filter by class, source, or reason..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-full rounded-md border border-[#252D38] bg-[#10151B] pl-8 pr-3 py-2 text-xs text-[#F0F4F8]"
          />
        </div>
        <select
          value={eventType}
          onChange={(e) => setEventType(e.target.value)}
          className="rounded-md border border-[#252D38] bg-[#10151B] px-3 py-2 text-xs text-[#F0F4F8]"
        >
          <option value="">All event types</option>
          <option value="object_appeared">object_appeared</option>
          <option value="object_visibility_lost">object_visibility_lost</option>
          <option value="object_entered_zone">object_entered_zone</option>
          <option value="object_exited_zone">object_exited_zone</option>
          <option value="object_crossed_line">object_crossed_line</option>
          <option value="coverage_interrupted">coverage_interrupted</option>
        </select>
      </div>

      <section className="rounded-lg border border-[#252D38] bg-[#10151B] overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-[#252D38] bg-[#151B23] text-[#94A3B8]">
            <tr>
              <th className="px-4 py-2.5 font-medium">Event</th>
              <th className="px-4 py-2.5 font-medium">Object</th>
              <th className="px-4 py-2.5 font-medium">Confidence</th>
              <th className="px-4 py-2.5 font-medium">Offset</th>
              <th className="px-4 py-2.5 font-medium">Source</th>
              <th className="px-4 py-2.5 font-medium">Coverage</th>
              <th className="px-4 py-2.5 font-medium text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#252D38]">
            {events.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-[#94A3B8]">
                  No matching events found.
                </td>
              </tr>
            ) : (
              events.map((ev) => (
                <tr key={ev.id} className="hover:bg-[#151B23]/50">
                  <td className="px-4 py-2.5 font-mono-telemetry text-[#2DD4BF]">
                    {ev.event_type}
                  </td>
                  <td className="px-4 py-2.5 capitalize">
                    {ev.object_class} {ev.track_id ? `#${ev.track_id}` : ""}
                  </td>
                  <td className="px-4 py-2.5 font-mono-telemetry">
                    {Math.round(ev.confidence_max * 100)}%
                  </td>
                  <td className="px-4 py-2.5 font-mono-telemetry">
                    {(ev.confirmation_us / 1_000_000).toFixed(2)}s
                  </td>
                  <td className="px-4 py-2.5 text-[#94A3B8]">{ev.source_name}</td>
                  <td className="px-4 py-2.5 font-mono-telemetry text-[#94A3B8]">
                    {ev.coverage_status}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <button
                      type="button"
                      aria-label="Delete event"
                      onClick={() => void api.deleteEvent(ev.id).then(load)}
                      className="text-[#F87171] hover:underline"
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </AppShell>
  );
}
