import { useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { api, type SessionDiagnostics } from "@/lib/api";

export function Diagnostics({ sessionId }: { sessionId: string }) {
  const [sample, setSample] = useState<SessionDiagnostics | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const data = await api.getSession(sessionId, controller.signal);
        if (controller.signal.aborted) return;
        setSample(data.diagnostics);
        setUnavailable(false);
      } catch {
        if (!controller.signal.aborted) setUnavailable(true);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 1500);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [sessionId]);
  const stale = sample?.last_result_ms_ago != null && sample.last_result_ms_ago > 3000;
  const warning = unavailable ? "Diagnostics unavailable" : !sample ? "Waiting for worker" :
    !sample.worker_alive ? "Worker stopped" : sample.lost_events ? "History incomplete" :
    stale ? "No recent predictions" : sample.failed_inferences ? "Inference failure" : "";
  return (
    <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 text-xs">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold uppercase tracking-wider text-[#94A3B8]">
          <Activity size={14}/>Diagnostics
        </h2>
        {sample && !warning && <span className="text-[#34D399]">Worker online</span>}
      </div>
      {warning && <p className="mt-3 text-[#FBBF24]" role="status">{warning}</p>}
      {sample && !unavailable && <>
        <dl className="mt-3 divide-y divide-[#252D38]">
          {[
            ["Input / effective FPS", sample.input_fps.toFixed(1) + " / " + sample.effective_fps.toFixed(1)],
            ["Inference p50 / p95", Math.round(sample.inference_p50_ms) + " / " + Math.round(sample.inference_p95_ms) + " ms"],
            ["Worker age p95", Math.round(sample.worker_p95_ms) + " ms"],
            ["Pending / peak", sample.queue_depth + " / " + sample.queue_high_water],
            ["Completed", sample.completed_frames],
            ["Skipped / replaced", sample.skipped_frames + " / " + sample.dropped_frames],
            ["Failed inferences", sample.failed_inferences],
            ["Write retries / lost events", sample.persistence_retries + " / " + sample.lost_events],
          ].map(([label, value]) => (
            <div key={label} className="flex items-baseline justify-between gap-2 py-2">
              <dt className="text-[#94A3B8]">{label}</dt>
              <dd className="whitespace-nowrap font-mono-telemetry">{value}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-2 text-[11px] leading-relaxed text-[#94A3B8]">
          Timings cover the latest {sample.window_samples} results. Worker age excludes camera capture and display.
        </p>
      </>}
    </section>
  );
}
