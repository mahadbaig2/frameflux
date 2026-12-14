"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { MonitorPlay, Plus, Radio, Trash2 } from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { api, type ApiSource } from "@/lib/api";

export default function StreamsPage() {
  const [sources, setSources] = useState<ApiSource[]>([]);
  const [name, setName] = useState("");
  const [sourceType, setSourceType] = useState<ApiSource["source_type"]>("webcam");
  const [uri, setUri] = useState("");
  const [error, setError] = useState("");

  async function refresh() {
    try {
      setSources(await api.listSources());
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sources");
    }
  }

  useEffect(() => {
    let active = true;
    api
      .listSources()
      .then((list) => {
        if (active) {
          setSources(list);
          setError("");
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load sources");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    try {
      await api.createSource({
        name: name.trim(),
        source_type: sourceType,
        uri: uri.trim() || undefined,
        config: { fps: 5, threshold: 0.55 },
      });
      setName("");
      setUri("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create source");
    }
  }

  return (
    <AppShell
      title="Streams & Sources"
      subtitle="Register and manage video sources and configuration revisions"
      actions={
        <Link
          href="/monitor"
          className="inline-flex items-center gap-1.5 rounded-md bg-[#2DD4BF] px-3 py-1.5 text-xs font-semibold text-[#090C10]"
        >
          <MonitorPlay size={14} /> Open Live Monitor
        </Link>
      }
    >
      {error && (
        <div role="alert" className="mb-4 rounded-md border border-[#F87171]/40 bg-[#F87171]/10 px-3 py-2 text-xs text-[#F87171]">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <form
          onSubmit={handleCreate}
          className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-3 h-fit"
        >
          <h2 className="text-sm font-medium text-[#F0F4F8]">Register Video Source</h2>
          <div>
            <label className="block text-xs text-[#94A3B8] mb-1">Display Name</label>
            <input
              type="text"
              required
              placeholder="e.g. Front Entrance Camera"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full rounded border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs text-[#F0F4F8]"
            />
          </div>
          <div>
            <label className="block text-xs text-[#94A3B8] mb-1">Source Type</label>
            <select
              value={sourceType}
              onChange={(e) => setSourceType(e.target.value as ApiSource["source_type"])}
              className="w-full rounded border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs text-[#F0F4F8]"
            >
              <option value="webcam">Webcam</option>
              <option value="file">Local File</option>
              <option value="screen">Screen Share</option>
              <option value="demo">Demo Clip</option>
              <option value="rtsp">RTSP Stream</option>
              <option value="rtmp">RTMP Stream</option>
            </select>
          </div>
          {(sourceType === "rtsp" || sourceType === "rtmp" || sourceType === "file") && (
            <div>
              <label className="block text-xs text-[#94A3B8] mb-1">URI / Path</label>
              <input
                type="text"
                placeholder={sourceType === "rtsp" ? "rtsp://127.0.0.1:8554/stream" : "/demo.mp4"}
                value={uri}
                onChange={(e) => setUri(e.target.value)}
                className="w-full rounded border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs text-[#F0F4F8]"
              />
            </div>
          )}
          <button
            type="submit"
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-md bg-[#2DD4BF] px-3 py-2 text-xs font-semibold text-[#090C10]"
          >
            <Plus size={14} /> Add Source
          </button>
        </form>

        <section className="lg:col-span-2 rounded-lg border border-[#252D38] bg-[#10151B]">
          <div className="border-b border-[#252D38] px-4 py-3 text-sm font-medium">
            Registered Sources ({sources.length})
          </div>
          <div className="divide-y divide-[#252D38]">
            {sources.map((src) => (
              <div key={src.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs">
                <div className="flex items-center gap-3">
                  <Radio size={15} className="text-[#2DD4BF]" />
                  <div>
                    <div className="font-medium text-[#F0F4F8]">{src.name}</div>
                    <div className="font-mono-telemetry text-[11px] text-[#64748B]">
                      {src.source_type} · rev {src.config_revision} · {src.uri || "browser-capture"}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="rounded bg-[#151B23] px-2 py-0.5 font-mono-telemetry text-[11px] text-[#94A3B8] border border-[#252D38]">
                    {src.status}
                  </span>
                  <button
                    type="button"
                    aria-label={`Delete ${src.name}`}
                    onClick={() => void api.deleteSource(src.id).then(refresh)}
                    className="rounded border border-[#252D38] bg-[#151B23] p-1.5 text-[#F87171] hover:border-[#F87171]/50"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </AppShell>
  );
}
