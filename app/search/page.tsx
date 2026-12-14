"use client";

import { useEffect, useState } from "react";
import { Search, Trash2 } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { api, type ApiEvidenceItem } from "@/lib/api";

export default function VisualMemorySearchPage() {
  const [query, setQuery] = useState("");
  const [evidence, setEvidence] = useState<ApiEvidenceItem[]>([]);
  const [searchResults, setSearchResults] = useState<
    Array<{
      event_id: string;
      source_name: string;
      event_type: string;
      object_class: string;
      confidence_max: number;
      offset_s: number;
      evidence: Array<{ id: string; kind: string; caption: string; file_url: string }>;
    }>
  >([]);
  const [searched, setSearched] = useState(false);

  async function loadEvidence() {
    try {
      setEvidence(await api.listEvidence());
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    let active = true;
    api
      .listEvidence()
      .then((items) => {
        if (active) setEvidence(items);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  async function runSearch(e: React.FormEvent) {
    e.preventDefault();
    const res = await api.search({ query });
    setSearchResults(res.results);
    setSearched(true);
  }

  return (
    <AppShell
      title="Visual Memory & Search"
      subtitle="Hybrid structured SQL and retained keyframe evidence search"
    >
      <form onSubmit={runSearch} className="mb-5 flex gap-2">
        <div className="relative flex-1">
          <Search size={14} className="absolute left-3 top-2.5 text-[#64748B]" />
          <input
            type="text"
            placeholder="Search events and keyframes (e.g. car, person, appeared)..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-full rounded-md border border-[#252D38] bg-[#10151B] pl-8 pr-3 py-2 text-xs text-[#F0F4F8]"
          />
        </div>
        <button
          type="submit"
          className="rounded-md bg-[#2DD4BF] px-4 py-2 text-xs font-semibold text-[#090C10]"
        >
          Search
        </button>
      </form>

      {searched && (
        <section className="mb-6 rounded-lg border border-[#252D38] bg-[#10151B] p-4">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8] mb-3">
            Search Results ({searchResults.length})
          </h2>
          {searchResults.length === 0 ? (
            <p className="text-xs text-[#64748B]">No matching events or visual evidence found.</p>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
              {searchResults.map((r) => (
                <div key={r.event_id} className="rounded-md border border-[#252D38] bg-[#151B23] p-3 text-xs space-y-2">
                  <div className="flex justify-between">
                    <span className="font-medium capitalize text-[#F0F4F8]">{r.object_class}</span>
                    <span className="font-mono-telemetry text-[#2DD4BF]">
                      {Math.round(r.confidence_max * 100)}% · {r.offset_s}s
                    </span>
                  </div>
                  <div className="text-[#94A3B8]">
                    {r.event_type} · {r.source_name}
                  </div>
                  {r.evidence[0] && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={r.evidence[0].file_url}
                      alt={r.evidence[0].caption}
                      className="h-36 w-full rounded object-cover border border-[#252D38]"
                    />
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8] mb-3">
          Retained Keyframe Evidence ({evidence.length})
        </h2>
        {evidence.length === 0 ? (
          <p className="text-xs text-[#64748B]">
            No visual evidence retained yet. Enable &ldquo;Save Keyframe Evidence&rdquo; in Live Monitor to capture event keyframes.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {evidence.map((item) => (
              <div key={item.id} className="rounded-md border border-[#252D38] bg-[#151B23] overflow-hidden text-xs">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={item.file_url}
                  alt={item.caption}
                  className="h-40 w-full object-cover"
                />
                <div className="p-3 space-y-1.5">
                  <div className="font-medium text-[#F0F4F8]">{item.caption}</div>
                  <div className="flex items-center justify-between font-mono-telemetry text-[11px] text-[#94A3B8]">
                    <span>{item.offset_s}s · {(item.size_bytes / 1024).toFixed(1)} KB</span>
                    <button
                      type="button"
                      onClick={() => void api.deleteEvidence(item.id).then(loadEvidence)}
                      className="inline-flex items-center gap-1 text-[#F87171] hover:underline"
                    >
                      <Trash2 size={12} /> Delete
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </AppShell>
  );
}
