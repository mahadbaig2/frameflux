"use client";

import { useEffect, useState } from "react";
import { AppShell } from "@/components/layout/AppShell";
import { api, type ApiMetrics, type ApiReadiness } from "@/lib/api";

export default function SettingsPage() {
  const [ready, setReady] = useState<ApiReadiness | null>(null);
  const [metrics, setMetrics] = useState<ApiMetrics | null>(null);

  useEffect(() => {
    void Promise.all([api.getReadiness(), api.getMetrics()])
      .then(([r, m]) => {
        setReady(r);
        setMetrics(m);
      })
      .catch(() => {});
  }, []);

  return (
    <AppShell
      title="Settings & Diagnostics"
      subtitle="Runtime readiness, privacy defaults, and storage quotas"
    >
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-2.5 text-xs">
          <h2 className="text-sm font-medium text-[#F0F4F8]">Service Readiness</h2>
          <div className="flex justify-between py-1 border-b border-[#252D38]">
            <span className="text-[#94A3B8]">Overall Status</span>
            <span className="font-mono-telemetry text-[#34D399]">{ready?.status ?? "—"}</span>
          </div>
          <div className="flex justify-between py-1 border-b border-[#252D38]">
            <span className="text-[#94A3B8]">Database</span>
            <span className="font-mono-telemetry">{ready?.database ?? "—"}</span>
          </div>
          <div className="flex justify-between py-1 border-b border-[#252D38]">
            <span className="text-[#94A3B8]">MobileNet SSD Baseline</span>
            <span className="font-mono-telemetry">{ready?.mobilenet_ssd ?? "—"}</span>
          </div>
          <div className="flex justify-between py-1">
            <span className="text-[#94A3B8]">Media Transport</span>
            <span className="font-mono-telemetry">{ready?.livekit ?? "—"}</span>
          </div>
        </section>

        <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-2.5 text-xs">
          <h2 className="text-sm font-medium text-[#F0F4F8]">Privacy & Storage Defaults</h2>
          <div className="flex justify-between py-1 border-b border-[#252D38]">
            <span className="text-[#94A3B8]">Audio Capture</span>
            <span className="font-mono-telemetry text-[#34D399]">Disabled by default</span>
          </div>
          <div className="flex justify-between py-1 border-b border-[#252D38]">
            <span className="text-[#94A3B8]">Continuous Recording</span>
            <span className="font-mono-telemetry text-[#34D399]">Disabled by default</span>
          </div>
          <div className="flex justify-between py-1 border-b border-[#252D38]">
            <span className="text-[#94A3B8]">Evidence Used / Quota</span>
            <span className="font-mono-telemetry">
              {metrics
                ? `${(metrics.evidence_storage_bytes / (1024 * 1024)).toFixed(2)} MB / ${(metrics.evidence_quota_bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`
                : "—"}
            </span>
          </div>
          <div className="flex justify-between py-1">
            <span className="text-[#94A3B8]">External Model APIs</span>
            <span className="font-mono-telemetry">None required (Local-first)</span>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
