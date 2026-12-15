import { useEffect, useRef, useState } from "react";
import { X, AlertTriangle } from "lucide-react";
import type { ApiEvent } from "@/lib/api";

export const label = (text: string) => text.replaceAll("_", " ");

export function playbackStatus(event: ApiEvent) {
  switch (event.playback?.status) {
    case "available": return "Review video";
    case "expired": return "File expired";
    case "missing": return "File missing";
    case "not_recorded": return "Live · not recorded";
    default: return "No linked media";
  }
}

export function Review({ event, close }: { event: ApiEvent; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [failed, setFailed] = useState(false);
  const media = event.playback;
  const at = event.confirmation_us / 1e6;
  const start = event.first_observed_us / 1e6;
  const last = event.last_observed_us / 1e6;
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  return (
    <dialog ref={dialog} aria-labelledby="review-title" onCancel={close}
      className="m-auto w-[min(94vw,720px)] max-h-[92dvh] overflow-y-auto rounded-xl border border-[#334155] bg-[#10151B] text-[#F0F4F8] shadow-2xl backdrop:bg-black/75">
      <header className="flex items-center justify-between gap-3 p-4">
        <div className="min-w-0">
          <h2 id="review-title" className="font-semibold capitalize">
            {event.object_class} {event.track_id && "#" + event.track_id} · {label(event.event_type).replace("object ", "")}
          </h2>
          <p className="truncate text-xs text-[#94A3B8]">{event.source_name} · {event.committed_at && new Date(event.committed_at).toLocaleString()}</p>
        </div>
        <button onClick={close} aria-label="Close review" className="rounded border border-[#334155] p-2 hover:text-[#2DD4BF]"><X size={16}/></button>
      </header>
      {media?.url && !failed ? (
        <video aria-label="Event playback" className="w-full max-h-[48dvh] bg-black" controls playsInline muted
          src={media.url} preload="auto" onError={() => setFailed(true)}
          onLoadedMetadata={(e) => {
            const video = e.currentTarget;
            video.currentTime = Math.max(0, Math.min(at, video.duration - 0.04));
          }} />
      ) : (
        <div className="bg-[#090C10] p-6 text-center text-sm text-[#94A3B8]">
          {failed ? "Playback unavailable. The file may have expired." : playbackStatus(event)}
        </div>
      )}
      <section className="space-y-4 p-4 text-xs">
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          {[
            ["First observed", start.toFixed(2) + " s"],
            ["Last observed", last.toFixed(2) + " s"],
            ["Confirmed", at.toFixed(2) + " s"],
            ["Peak confidence", Math.round(event.confidence_max * 100) + "%"],
            ["Coverage", label(event.coverage_status)],
            ["Observations", event.hit_count],
            ["Detector", event.model_id],
            ["Settings revision", event.config_revision ?? "Unknown"],
            ["Sample rate / threshold", media?.fps && media.threshold ? media.fps + " Hz / " + Math.round(media.threshold*100) + "%" : "Unknown"],
          ].map(([key, value]) => (
            <div key={key}><dt className="text-[#94A3B8]">{key}</dt><dd className="mt-1 font-mono-telemetry">{value}</dd></div>
          ))}
        </dl>
        {(event.gap_flag || event.session_status === "interrupted") && (
          <p className="flex gap-2 text-[#FBBF24]"><AlertTriangle size={15}/>Coverage was interrupted. The object may still have been present.</p>
        )}
        <p className="break-words text-[#94A3B8]">{label(event.reason || event.event_type)} · Session {event.session_id.slice(0,8)} · {label(event.termination_reason || event.session_status || "unknown")}</p>
        {media?.expires_at && <p>File access expires {new Date(media.expires_at).toLocaleString()}</p>}
      </section>
    </dialog>
  );
}
