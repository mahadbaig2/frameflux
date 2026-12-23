"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  Activity,
  ArrowRight,
  Database,
  HardDrive,
  MonitorPlay,
  Radio,
  Search,
  Video,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import {
  api,
  type ApiEvent,
  type ApiMetrics,
  type ApiReadiness,
  type ApiSource,
} from "@/lib/api";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function OverviewPage() {
  const [metrics, setMetrics] = useState<ApiMetrics | null>(null);
  const [ready, setReady] = useState<ApiReadiness | null>(null);
  const [sources, setSources] = useState<ApiSource[]>([]);
  const [events, setEvents] = useState<ApiEvent[]>([]);
  const [error, setError] = useState<string>("");

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const [m, r, s, e] = await Promise.all([
          api.getMetrics().catch(() => null),
          api.getReadiness(),
          api.listSources(),
          api.listEvents({ limit: 8 }),
        ]);
        if (!active) return;
        setMetrics(m);
        setReady(r);
        setSources(s);
        setEvents(e);
        setError("");
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Backend unavailable");
        }
      }
    }
    void load();
    const id = setInterval(load, 4000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, []);

  return (
    <AppShell
      title="Platform Overview"
      subtitle="Real-time video intelligence control plane & telemetry"
      actions={
        <>
          <Link
            href="/monitor"
            className="inline-flex items-center gap-2 rounded-md bg-[#2DD4BF] px-3 py-1.5 text-xs font-semibold text-[#090C10] hover:opacity-90"
          >
            <MonitorPlay size={14} />
            Open Live Monitor
          </Link>
          <Link
            href="/streams"
            className="inline-flex items-center gap-2 rounded-md border border-[#252D38] bg-[#151B23] px-3 py-1.5 text-xs font-medium text-[#F0F4F8] hover:border-[#2DD4BF]/50"
          >
            <Radio size={14} />
            Manage Sources
          </Link>
        </>
      }
    >
      {error && (
        <div
          role="alert"
          className="mb-4 rounded-md border border-[#F87171]/40 bg-[#F87171]/10 px-3.5 py-2.5 text-xs text-[#F87171]"
        >
          API connection warning: {error}. Ensure the FastAPI backend is running on port 8123.
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-[#252D38] bg-[#10151B] p-4">
          <div className="flex items-center justify-between text-xs text-[#94A3B8]">
            <span>Active Sessions</span>
            <Video size={15} className="text-[#2DD4BF]" />
          </div>
          <div className="mt-2 font-mono-telemetry text-2xl font-semibold text-[#F0F4F8]">
            {metrics ? metrics.active_sessions : "—"}
          </div>
          <div className="mt-1 text-[11px] text-[#64748B]">
            {sources.length} registered source(s)
          </div>
        </div>

        <div className="rounded-lg border border-[#252D38] bg-[#10151B] p-4">
          <div className="flex items-center justify-between text-xs text-[#94A3B8]">
            <span>Persisted Events</span>
            <Activity size={15} className="text-[#34D399]" />
          </div>
          <div className="mt-2 font-mono-telemetry text-2xl font-semibold text-[#F0F4F8]">
            {metrics ? metrics.total_events : "—"}
          </div>
          <div className="mt-1 text-[11px] text-[#64748B]">
            Idempotent temporal transitions
          </div>
        </div>

        <div className="rounded-lg border border-[#252D38] bg-[#10151B] p-4">
          <div className="flex items-center justify-between text-xs text-[#94A3B8]">
            <span>Visual Evidence</span>
            <HardDrive size={15} className="text-[#60A5FA]" />
          </div>
          <div className="mt-2 font-mono-telemetry text-2xl font-semibold text-[#F0F4F8]">
            {metrics ? metrics.total_evidence : "—"}
          </div>
          <div className="mt-1 font-mono-telemetry text-[11px] text-[#64748B]">
            {metrics ? formatBytes(metrics.evidence_storage_bytes) : "0 B"} used
          </div>
        </div>

        <div className="rounded-lg border border-[#252D38] bg-[#10151B] p-4">
          <div className="flex items-center justify-between text-xs text-[#94A3B8]">
            <span>System Readiness</span>
            <Database size={15} className="text-[#2DD4BF]" />
          </div>
          <div className="mt-2 font-mono-telemetry text-lg font-semibold uppercase text-[#34D399]">
            {ready ? ready.status : "CHECKING"}
          </div>
          <div className="mt-1 font-mono-telemetry text-[11px] text-[#64748B]">
            {ready ? `DB: ${ready.database} · Detector: ${ready.mobilenet_ssd}` : "—"}
          </div>
        </div>
      </div>

      {/* Main Two-Column Content */}
      <div className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* Recent Events */}
        <section className="lg:col-span-2 rounded-lg border border-[#252D38] bg-[#10151B]">
          <div className="flex items-center justify-between border-b border-[#252D38] px-4 py-3">
            <h2 className="text-sm font-medium text-[#F0F4F8]">Recent Temporal Events</h2>
            <Link
              href="/events"
              className="inline-flex items-center gap-1 text-xs text-[#2DD4BF] hover:underline"
            >
              View all <ArrowRight size={13} />
            </Link>
          </div>
          <div className="divide-y divide-[#252D38]">
            {events.length === 0 ? (
              <div className="px-4 py-8 text-center text-xs text-[#94A3B8]">
                No events recorded yet. Open Live Monitor to analyze the demo clip or a live stream.
              </div>
            ) : (
              events.map((ev) => (
                <div
                  key={ev.id}
                  className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="rounded bg-[#151B23] px-2 py-0.5 font-mono-telemetry text-[11px] text-[#2DD4BF] border border-[#252D38]">
                      {ev.event_type}
                    </span>
                    <span className="font-medium capitalize text-[#F0F4F8]">
                      {ev.object_class}
                      {ev.track_id ? ` #${ev.track_id}` : ""}
                    </span>
                    {ev.geometry_name && (
                      <span className="text-[#94A3B8]">({ev.geometry_name})</span>
                    )}
                  </div>
                  <div className="flex items-center gap-4 font-mono-telemetry text-[#94A3B8]">
                    <span>{Math.round(ev.confidence_max * 100)}%</span>
                    <span>{(ev.confirmation_us / 1_000_000).toFixed(1)}s</span>
                    <span className="max-w-[140px] truncate text-[#64748B]">
                      {ev.source_name}
                    </span>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Active Streams & Quick Actions */}
        <section className="rounded-lg border border-[#252D38] bg-[#10151B]">
          <div className="border-b border-[#252D38] px-4 py-3">
            <h2 className="text-sm font-medium text-[#F0F4F8]">Active Processing</h2>
          </div>
          <div className="p-4 space-y-3">
            {metrics && metrics.sessions.length > 0 ? (
              metrics.sessions.map((s) => (
                <div
                  key={s.session_id}
                  className="rounded-md border border-[#252D38] bg-[#151B23] p-3 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-[#F0F4F8] truncate">
                      {s.source_name}
                    </span>
                    <span className="rounded bg-[#34D399]/15 px-1.5 py-0.5 font-mono-telemetry text-[10px] text-[#34D399]">
                      {s.state}
                    </span>
                  </div>
                  <div className="mt-2 grid grid-cols-3 gap-2 font-mono-telemetry text-[11px] text-[#94A3B8]">
                    <div>FPS: {s.inference_fps.toFixed(1)}</div>
                    <div>Lat: {s.inference_ms.toFixed(0)}ms</div>
                    <div>Drop: {s.dropped_frames}</div>
                  </div>
                </div>
              ))
            ) : (
              <p className="text-xs text-[#94A3B8]">
                No active inference sessions. Start monitoring from Live Monitor.
              </p>
            )}

            <div className="pt-2 border-t border-[#252D38] space-y-2">
              <div className="text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                Quick Workflows
              </div>
              <Link
                href="/monitor"
                className="flex items-center justify-between rounded-md border border-[#252D38] bg-[#151B23] px-3 py-2 text-xs hover:border-[#2DD4BF]/50"
              >
                <span>Analyze Demo / File / Webcam</span>
                <MonitorPlay size={14} className="text-[#2DD4BF]" />
              </Link>
              <Link
                href="/search"
                className="flex items-center justify-between rounded-md border border-[#252D38] bg-[#151B23] px-3 py-2 text-xs hover:border-[#2DD4BF]/50"
              >
                <span>Search Visual Memory</span>
                <Search size={14} className="text-[#60A5FA]" />
              </Link>
            </div>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
