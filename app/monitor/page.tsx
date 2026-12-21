"use client";

import { MissingLiveKit, publishVideo } from "../../lib/livekit";
import { authFetch } from "@/lib/api";
import { Diagnostics } from "./Diagnostics";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Camera,
  Eye,
  EyeOff,
  Maximize,
  Monitor,
  PanelRightClose,
  PanelRightOpen,
  Pause,
  Pentagon,
  Play,
  RotateCcw,
  Save,
  Slash,
  Square,
  Trash2,
  Upload,
} from "lucide-react";
import { AppShell } from "@/components/layout/AppShell";
import { api, type ApiEvent, type ApiModelInfo, type ApiSource } from "@/lib/api";
import type { Detection, LineConfig, NormalizedPoint, ZoneConfig } from "@/types/contracts";

type SourceMode =
  | { kind: "demo"; name: string; url: string }
  | { kind: "file"; uploadId: string; name: string; url: string }
  | { kind: "webcam"; name: string; stream: MediaStream }
  | { kind: "screen"; name: string; stream: MediaStream };

const DEMO_SOURCE: SourceMode = { kind: "demo", name: "City traffic (Demo)", url: "/demo.mp4" };

function formatClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

function classColor(label: string): string {
  if (label === "car" || label === "bus" || label === "truck") return "#2DD4BF";
  if (label === "person") return "#FBBF24";
  if (label === "bicycle" || label === "motorbike") return "#60A5FA";
  return "#34D399";
}

export default function LiveMonitorPage() {
  const previous = useRef<string | undefined>(undefined);
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [sourceMode, setSourceMode] = useState<SourceMode>(DEMO_SOURCE);
  const [registeredSource, setRegisteredSource] = useState<ApiSource | null>(null);
  const [transport, setTransport] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [analyzing, setAnalyzing] = useState(true);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(0);
  const [aspectRatio, setAspectRatio] = useState(16 / 9);

  // Settings
  const [models, setModels] = useState<ApiModelInfo[]>([]);
  const [modelId, setModelId] = useState("");
  useEffect(() => {
    let active = true;
    api.listModels().then(items => { if (active) setModels(items); }).catch(() => {});
    return () => { active = false; };
  }, []);
  const [threshold, setThreshold] = useState(55);
  const [sampleRate, setSampleRate] = useState(5);
  const [showOverlays, setShowOverlays] = useState(true);
  const [saveEvidence, setSaveEvidence] = useState(false);
  const [classFilter, setClassFilter] = useState("");
  const [panelOpen, setPanelOpen] = useState(true);

  // Live predictions & telemetry
  const [detections, setDetections] = useState<Detection[]>([]);
  const detectionsRef = useRef<Detection[]>([]);
  const [liveEvents, setLiveEvents] = useState<ApiEvent[]>([]);
  const [telemetry, setTelemetry] = useState({ ms: 0, fps: 0, dropped: 0 });
  const [statusMsg, setStatusMsg] = useState("");

  // Zone & Line geometry editor state
  const [zones, setZones] = useState<ZoneConfig[]>([]);
  const [lines, setLines] = useState<LineConfig[]>([]);
  const [drawMode, setDrawMode] = useState<"none" | "zone" | "line">("none");
  const [draftPoints, setDraftPoints] = useState<NormalizedPoint[]>([]);
  const [savingGeom, setSavingGeom] = useState(false);

  // Load default registered source & persisted zones/lines
  useEffect(() => {
    let active = true;
    api
      .listSources()
      .then(async (list) => {
        if (!active) return;
        const primary = list.find((row) => row.source_type === sourceMode.kind && row.name === sourceMode.name)
          ?? await api.createSource({ name: sourceMode.name, source_type: sourceMode.kind });
        if (!active) return;
        setRegisteredSource(primary);
        const cfg = primary.config || {};
        setZones(Array.isArray(cfg.zones) ? cfg.zones as ZoneConfig[] : []);
        setLines(Array.isArray(cfg.lines) ? cfg.lines as LineConfig[] : []);
      })
      .catch(() => { if (active) setStatusMsg("Could not register this input."); });
    return () => { active = false; };
  }, [sourceMode]);

  // Draw Canvas overlays (detections + zones + lines + draft geometry)
  const redrawCanvas = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;

    const dpr = window.devicePixelRatio || 1;
    const targetW = Math.round(rect.width * dpr);
    const targetH = Math.round(rect.height * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, rect.width, rect.height);

    const w = rect.width;
    const h = rect.height;

    // 1. Saved polygon zones
    for (const z of zones) {
      if (z.points.length < 3) continue;
      ctx.beginPath();
      z.points.forEach((p, idx) => {
        if (idx === 0) ctx.moveTo(p.x * w, p.y * h);
        else ctx.lineTo(p.x * w, p.y * h);
      });
      ctx.closePath();
      ctx.fillStyle = "rgba(45, 212, 191, 0.12)";
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = "#2DD4BF";
      ctx.stroke();
      ctx.fillStyle = "#2DD4BF";
      ctx.font = "600 11px monospace";
      ctx.fillText(z.name, z.points[0].x * w + 4, z.points[0].y * h + 14);
    }

    // 2. Saved counting lines
    for (const ln of lines) {
      ctx.beginPath();
      ctx.moveTo(ln.start.x * w, ln.start.y * h);
      ctx.lineTo(ln.end.x * w, ln.end.y * h);
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#FBBF24";
      ctx.stroke();
      ctx.fillStyle = "#FBBF24";
      ctx.font = "600 11px monospace";
      ctx.fillText(ln.name, ln.start.x * w + 4, ln.start.y * h - 6);
    }

    // 3. Draft geometry
    if (draftPoints.length > 0) {
      ctx.beginPath();
      draftPoints.forEach((p, idx) => {
        if (idx === 0) ctx.moveTo(p.x * w, p.y * h);
        else ctx.lineTo(p.x * w, p.y * h);
      });
      ctx.lineWidth = 2;
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = "#60A5FA";
      ctx.stroke();
      ctx.setLineDash([]);
      for (const p of draftPoints) {
        ctx.beginPath();
        ctx.arc(p.x * w, p.y * h, 4, 0, Math.PI * 2);
        ctx.fillStyle = "#60A5FA";
        ctx.fill();
      }
    }

    // 4. Detection bounding boxes
    if (!showOverlays) return;
    const filterTerm = classFilter.trim().toLowerCase();
    for (const det of detectionsRef.current) {
      if (filterTerm && !det.label.toLowerCase().includes(filterTerm)) continue;
      const [x1n, y1n, x2n, y2n] = det.xyxy;
      const x = x1n * w;
      const y = y1n * h;
      const bw = (x2n - x1n) * w;
      const bh = (y2n - y1n) * h;
      const col = classColor(det.label);

      ctx.strokeStyle = col;
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, bw, bh);
      ctx.fillStyle = `${col}18`;
      ctx.fillRect(x, y, bw, bh);

      const tag = `${det.label} ${det.track_id ? `#${det.track_id}` : ""} ${Math.round(det.confidence * 100)}%`;
      ctx.font = "600 11px monospace";
      const textW = ctx.measureText(tag).width + 8;
      const labelY = y > 18 ? y - 18 : y;
      ctx.fillStyle = col;
      ctx.fillRect(x, labelY, textW, 18);
      ctx.fillStyle = "#090C10";
      ctx.fillText(tag, x + 4, labelY + 13);
    }
  }, [zones, lines, draftPoints, showOverlays, classFilter]);

  useEffect(() => {
    redrawCanvas();
  }, [detections, redrawCanvas]);

  useEffect(() => {
    const onResize = () => redrawCanvas();
    window.addEventListener("resize", onResize);
    document.addEventListener("fullscreenchange", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      document.removeEventListener("fullscreenchange", onResize);
    };
  }, [redrawCanvas]);

  // Attach media source to <video>
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    setDetections([]);
    detectionsRef.current = [];
    setPosition(0);
    previous.current = undefined;
    setTelemetry({ ms: 0, fps: 0, dropped: 0 });
    setStatusMsg("");

    if (sourceMode.kind === "webcam" || sourceMode.kind === "screen") {
      v.srcObject = sourceMode.stream;
      const track = sourceMode.stream.getVideoTracks()[0];
      if (track) {
        track.onended = () => {
          setStatusMsg(`${sourceMode.name} ended.`);
          setSourceMode(DEMO_SOURCE);
        };
      }
    } else {
      v.srcObject = null;
      v.src = sourceMode.url;
    }

    v.play().catch((err) => {
      if (err?.name !== "AbortError") {
        setStatusMsg("Press Play to start media.");
      }
    });

    return () => {
      if (sourceMode.kind === "webcam" || sourceMode.kind === "screen") {
        sourceMode.stream.getTracks().forEach((t) => t.stop());
      }
      v.pause();
      v.srcObject = null;
      v.removeAttribute("src");
      v.load();
    };
  }, [sourceMode]);

  const [epoch, setEpoch] = useState(0);
  const lifecycle = useRef(Promise.resolve());

  useEffect(() => {
    const v = videoRef.current;
    if (!v || !playing || !analyzing || !registeredSource ||
        registeredSource.source_type !== sourceMode.kind || registeredSource.name !== sourceMode.name) return;
    const live = sourceMode.kind === "webcam" || sourceMode.kind === "screen";
    const stop = new AbortController();
    let interrupt = () => {};
    const reset = () => {
      detectionsRef.current = [];
      setDetections([]);
      setTransport("");
      setSessionId(null);
      setTelemetry({ ms: 0, fps: 0, dropped: 0 });
    };
    const leave = () => { stop.abort(); interrupt(); };
    window.addEventListener("pagehide", leave);

    lifecycle.current = lifecycle.current.then(async () => {
      let since = 0;
      let attempt = 0;
      while (!stop.signal.aborted) {
        const connection = new AbortController();
        const { signal } = connection;
        let sid: string | undefined;
        let socket: WebSocket | undefined;
        let timer: number | undefined;
        let expiry: number | undefined;
        let watchdog: number | undefined;
        let lastFrame = 0;
        const completions: number[] = [];
        let lastMessage = performance.now();
        const disconnected = new Promise<void>((resolve) => {
          interrupt = () => { connection.abort(); resolve(); };
        });
        try {
          const started = await api.startSession(registeredSource.id, {
            model_id: modelId || undefined, threshold: threshold / 100, fps: sampleRate, save_evidence: saveEvidence,
            time_base: live ? "live_relative" : "file_pts",
            predecessor_id: previous.current, zones, lines,
          });
          sid = started.session_id;
          previous.current = sid;
          if (stop.signal.aborted) return;
          setSessionId(sid);
          const track = live ? await publishVideo(sid, sourceMode.stream, sourceMode.kind === "screen", interrupt, signal) : undefined;
          signal.throwIfAborted();
          const url = new URL(started.ws_path, window.location.href);
          url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
          if (["localhost", "127.0.0.1"].includes(url.hostname)) url.host = process.env.NEXT_PUBLIC_FRAMEFLUX_WS_HOST ?? "127.0.0.1:8123";
          const ws = new WebSocket(url);
          socket = ws;
          const opening = window.setTimeout(interrupt, 10000);
          signal.addEventListener("abort", () => window.clearTimeout(opening), { once: true });
          ws.onclose = interrupt;
          ws.onerror = interrupt;
          await new Promise<void>((resolve, reject) => {
            ws.onopen = () => resolve();
            signal.addEventListener("abort", () => reject(new Error("Metadata disconnected")), { once: true });
          });
          window.clearTimeout(opening);
          ws.onmessage = (event) => {
            if (signal.aborted) return;
            const msg = JSON.parse(event.data);
            if (msg.session_id !== sid) return;
            if (msg.state === "failed") { interrupt(); return; }
            if (msg.type === "event") {
              void api.listEvents({ limit: 10, session_id: sid }).then(setLiveEvents).catch(() => {});
            }
            if (v.seeking || v.paused || msg.type !== "prediction" || msg.frame_id <= lastFrame) return;
            lastFrame = msg.frame_id;
            const now = performance.now();
            lastMessage = now;
            since = attempt = 0;
            setStatusMsg("");
            setTransport(live ? "LiveKit video" : "File decoder");
            completions.push(now);
            if (completions.length > 16) completions.shift();
            setTelemetry({
              ms: msg.processing_ms,
              fps: (completions.length - 1) * 1000 / Math.max(1, now - completions[0]),
              dropped: msg.dropped_frames ?? 0,
            });
            const age = live ? msg.worker_age_ms : Math.abs(v.currentTime * 1000 - msg.source_us / 1000);
            const budget = live ? 500 : 250;
            const objects: Detection[] = age <= budget ? msg.objects : [];
            detectionsRef.current = objects;
            setDetections(objects);
            window.clearTimeout(expiry);
            expiry = window.setTimeout(() => {
              detectionsRef.current = [];
              setDetections([]);
            }, Math.max(0, budget - age));
          };
          const attached = await authFetch(`/api/v1/sessions/${sid}/media`, {
            method: "POST", signal, headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              kind: live ? "live" : sourceMode.kind, track_sid: track,
              upload_id: sourceMode.kind === "file" ? sourceMode.uploadId : undefined,
            }),
          });
          if (!attached.ok) throw new Error("Media input unavailable");
          lastMessage = performance.now();
          if (!live) {
            const tick = () => {
              if (!v.seeking && !v.paused && ws.readyState === WebSocket.OPEN && !ws.bufferedAmount)
                ws.send(JSON.stringify({ position: v.currentTime }));
            };
            tick();
            timer = window.setInterval(tick, 1000 / sampleRate);
          }
          watchdog = window.setInterval(() => {
            if (performance.now() - lastMessage > 8000) interrupt();
            else if (ws.readyState === WebSocket.OPEN) ws.send("ping");
          }, 1500);
          await disconnected;
        } catch (error) {
          if (!stop.signal.aborted && error instanceof Error) setStatusMsg(error.message);
          if (error instanceof MissingLiveKit) return;
        } finally {
          connection.abort();
          window.clearInterval(watchdog);
          window.clearInterval(timer);
          window.clearTimeout(expiry);
          reset();
          if (sid) await api.stopSession(sid).catch(() => {});
          socket?.close();
        }
        if (stop.signal.aborted) return;
        since ||= Date.now();
        const delay = Math.min(8000, 1000 * 2 ** attempt++) * (0.9 + Math.random() * 0.2);
        if (Date.now() - since + delay > 30000) {
          setStatusMsg("Analysis disconnected. Toggle inference to retry.");
          return;
        }
        setStatusMsg("Analysis interrupted. Reconnecting with a fresh session…");
        await new Promise<void>((resolve) => {
          const timeout = window.setTimeout(resolve, delay);
          interrupt = () => { window.clearTimeout(timeout); resolve(); };
        });
      }
    });
    return () => {
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, [playing, analyzing, registeredSource, sourceMode, modelId, threshold, sampleRate, saveEvidence, zones, lines, epoch]);
  async function startWebcam() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } }, audio: false });
      setSourceMode({ kind: "webcam", name: "Webcam", stream });
    } catch {
      setStatusMsg("Camera permission denied or unavailable. Use localhost or HTTPS.");
    }
  }

  async function startScreenShare() {
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } }, audio: false });
      setSourceMode({ kind: "screen", name: "Screen share", stream });
    } catch {
      setStatusMsg("Screen share cancelled or unavailable.");
    }
  }

  function handleCanvasClick(e: React.MouseEvent<HTMLCanvasElement>) {
    if (drawMode === "none") return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    const y = Math.min(1, Math.max(0, (e.clientY - rect.top) / rect.height));
    const pt = { x: Number(x.toFixed(4)), y: Number(y.toFixed(4)) };

    if (drawMode === "line") {
      if (draftPoints.length === 0) {
        setDraftPoints([pt]);
      } else {
        const newLine: LineConfig = {
          id: `line-${Date.now()}`,
          name: `Line ${lines.length + 1}`,
          start: draftPoints[0],
          end: pt,
          direction: "any",
          classes: [],
        };
        setLines((prev) => [...prev, newLine]);
        setDraftPoints([]);
        setDrawMode("none");
      }
    } else if (drawMode === "zone") {
      setDraftPoints((prev) => [...prev, pt]);
    }
  }

  function finishZone() {
    if (draftPoints.length < 3) {
      setStatusMsg("A polygon zone requires at least 3 points.");
      return;
    }
    const newZone: ZoneConfig = {
      id: `zone-${Date.now()}`,
      name: `Zone ${zones.length + 1}`,
      points: draftPoints,
      classes: [],
      min_dwell_ms: 0,
    };
    setZones((prev) => [...prev, newZone]);
    setDraftPoints([]);
    setDrawMode("none");
  }

  async function saveGeometry() {
    if (!registeredSource) return;
    setSavingGeom(true);
    try {
      const updated = await api.updateSource(registeredSource.id, {
        expected_revision: registeredSource.config_revision,
        config: { zones, lines },
      });
      setRegisteredSource(updated);
      setStatusMsg(`Saved ${zones.length} zone(s) and ${lines.length} line(s) (rev ${updated.config_revision}).`);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save geometry");
    } finally {
      setSavingGeom(false);
    }
  }

  const filteredDetections = detections.filter(
    (d) => !classFilter.trim() || d.label.toLowerCase().includes(classFilter.trim().toLowerCase()),
  );

  return (
    <AppShell
      title="Live Monitor"
      subtitle={sourceMode.name}
      actions={
        <>
          {sourceMode.kind !== "demo" && (
            <button
              type="button"
              onClick={() => setSourceMode(DEMO_SOURCE)}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs hover:border-[#2DD4BF]/50"
            >
              <RotateCcw size={14} /> Demo
            </button>
          )}
          <input
            ref={fileInputRef}
            type="file"
            accept="video/mp4"
            hidden
            onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              if (f.size > 100 * 1024 * 1024) {
                setStatusMsg("File exceeds 100 MB.");
                return;
              }
              if (!window.confirm("Upload " + f.name + " (" + (f.size / 1048576).toFixed(1) +
                  " MiB) to the local server? Access expires in one hour. Expired files are removed on the next upload.")) return;
              const data = new FormData();
              data.append("file", f);
              setStatusMsg("Checking MP4. Local file access expires after one hour.");
              try {
                const response = await authFetch("/api/v1/uploads", { method: "POST", body: data });
                if (!response.ok) throw new Error((await response.json()).detail);
                const { upload_id } = await response.json();
                setSourceMode({ kind: "file", name: f.name.slice(0, 160), uploadId: upload_id,
                  url: "/api/v1/uploads/" + upload_id });
              } catch (error) {
                setStatusMsg(error instanceof Error ? error.message : "Upload failed");
              }
            }}
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs hover:border-[#2DD4BF]/50"
          >
            <Upload size={14} /> Open Video
          </button>
          <button
            type="button"
            onClick={startScreenShare}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs hover:border-[#2DD4BF]/50"
          >
            <Monitor size={14} /> Screen
          </button>
          <button
            type="button"
            onClick={() =>
              sourceMode.kind === "webcam" ? setSourceMode(DEMO_SOURCE) : void startWebcam()
            }
            className="inline-flex items-center gap-1.5 rounded-md bg-[#2DD4BF] px-3 py-1.5 text-xs font-semibold text-[#090C10] hover:opacity-90"
          >
            {sourceMode.kind === "webcam" ? <Square size={14} /> : <Camera size={14} />}
            {sourceMode.kind === "webcam" ? "Stop Camera" : "Webcam"}
          </button>
          <button
            type="button"
            onClick={() => setPanelOpen((p) => !p)}
            aria-label="Toggle telemetry sidebar"
            className="inline-flex items-center gap-1.5 rounded-md border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs"
          >
            {panelOpen ? <PanelRightClose size={14} /> : <PanelRightOpen size={14} />}
          </button>
        </>
      }
    >
      {statusMsg && (
        <div
          role="status"
          className="mb-3 rounded-md border border-[#FBBF24]/40 bg-[#FBBF24]/10 px-3 py-2 text-xs text-[#FBBF24]"
        >
          {statusMsg}
        </div>
      )}

      <div className={`grid grid-cols-1 gap-4 ${panelOpen ? "lg:grid-cols-4" : ""}`}>
        {/* Video Viewport */}
        <div className={`${panelOpen ? "lg:col-span-3" : ""} space-y-3`}>
          <div className="rounded-lg border border-[#252D38] bg-[#10151B] overflow-hidden">
            {/* Geometry & Analysis Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#252D38] px-3 py-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setAnalyzing((a) => !a)}
                  className={`rounded px-2.5 py-1 font-medium ${
                    analyzing
                      ? "bg-[#34D399]/15 text-[#34D399] border border-[#34D399]/40"
                      : "bg-[#151B23] text-[#94A3B8] border border-[#252D38]"
                  }`}
                >
                  {analyzing ? "Inference: ON" : "Inference: PAUSED"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setDrawMode((m) => (m === "zone" ? "none" : "zone"));
                    setDraftPoints([]);
                  }}
                  className={`inline-flex items-center gap-1 rounded px-2 py-1 border ${
                    drawMode === "zone"
                      ? "border-[#2DD4BF] text-[#2DD4BF] bg-[#2DD4BF]/10"
                      : "border-[#252D38] bg-[#151B23] text-[#94A3B8]"
                  }`}
                >
                  <Pentagon size={13} /> Draw Zone
                </button>
                {drawMode === "zone" && draftPoints.length >= 3 && (
                  <button
                    type="button"
                    onClick={finishZone}
                    className="rounded bg-[#2DD4BF] px-2 py-1 font-semibold text-[#090C10]"
                  >
                    Finish Zone ({draftPoints.length})
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setDrawMode((m) => (m === "line" ? "none" : "line"));
                    setDraftPoints([]);
                  }}
                  className={`inline-flex items-center gap-1 rounded px-2 py-1 border ${
                    drawMode === "line"
                      ? "border-[#FBBF24] text-[#FBBF24] bg-[#FBBF24]/10"
                      : "border-[#252D38] bg-[#151B23] text-[#94A3B8]"
                  }`}
                >
                  <Slash size={13} /> Draw Line
                </button>
                {(zones.length > 0 || lines.length > 0) && (
                  <>
                    <button
                      type="button"
                      disabled={savingGeom}
                      onClick={() => void saveGeometry()}
                      className="inline-flex items-center gap-1 rounded border border-[#252D38] bg-[#151B23] px-2 py-1 text-[#2DD4BF]"
                    >
                      <Save size={13} /> Save
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setZones([]);
                        setLines([]);
                        setDraftPoints([]);
                      }}
                      className="inline-flex items-center gap-1 rounded border border-[#252D38] bg-[#151B23] px-2 py-1 text-[#F87171]"
                    >
                      <Trash2 size={13} /> Clear
                    </button>
                  </>
                )}
              </div>
              <div className="font-mono-telemetry text-[11px] text-[#94A3B8]">
                {sessionId ? `Session ${sessionId.slice(0, 8)} | ${transport || "Connecting"}` : "Standby"}
              </div>
            </div>

            {/* Video + Canvas Container */}
            <div
              ref={containerRef}
              className="relative flex aspect-video items-center justify-center bg-[#05070A]"
            >
              <div
                className="relative max-h-full max-w-full"
                style={{ aspectRatio }}
              >
                <video
                  ref={videoRef}
                  muted
                  playsInline
                  className="block h-full w-full"
                  onPlay={() => setPlaying(true)}
                  onSeeking={() => {
                    detectionsRef.current = [];
                    setDetections([]);
                  }}
                  onSeeked={() => setEpoch((n) => n + 1)}
                  onPause={() => setPlaying(false)}
                  onTimeUpdate={(e) => setPosition(e.currentTarget.currentTime)}
                  onLoadedMetadata={(e) => {
                    setDuration(e.currentTarget.duration || 0);
                    if (e.currentTarget.videoWidth && e.currentTarget.videoHeight) {
                      setAspectRatio(e.currentTarget.videoWidth / e.currentTarget.videoHeight);
                    }
                  }}
                  onEnded={() => {
                    detectionsRef.current = [];
                    setDetections([]);
                    if (sourceMode.kind === "demo" && videoRef.current) {
                      videoRef.current.currentTime = 0;
                      void videoRef.current.play();
                    }
                  }}
                />
                <canvas
                  ref={canvasRef}
                  onClick={handleCanvasClick}
                  className={`absolute inset-0 h-full w-full ${
                    drawMode !== "none" ? "cursor-crosshair" : "pointer-events-none"
                  }`}
                />
              </div>

              {/* Playback Overlay Controls */}
              <div className="absolute inset-x-0 bottom-0 flex items-center gap-3 bg-gradient-to-t from-black/90 via-black/50 to-transparent px-4 py-2.5 text-xs">
                {sourceMode.kind !== "webcam" && sourceMode.kind !== "screen" && (
                  <button
                    type="button"
                    aria-label={playing ? "Pause" : "Play"}
                    onClick={() => {
                      const v = videoRef.current;
                      if (!v) return;
                      if (playing) v.pause();
                      else void v.play();
                    }}
                    className="rounded p-1 text-white hover:text-[#2DD4BF]"
                  >
                    {playing ? <Pause size={16} /> : <Play size={16} />}
                  </button>
                )}
                <span className="font-mono-telemetry text-[11px] text-white/90">
                  {formatClock(position)}
                  {sourceMode.kind !== "webcam" && sourceMode.kind !== "screen"
                    ? ` / ${formatClock(duration)}`
                    : ""}
                </span>
                {sourceMode.kind !== "webcam" && sourceMode.kind !== "screen" ? (
                  <input
                    type="range"
                    aria-label="Playback position"
                    min={0}
                    max={duration || 1}
                    step={0.1}
                    value={position}
                    onChange={(e) => {
                      const t = Number(e.target.value);
                      if (videoRef.current) videoRef.current.currentTime = t;
                      setPosition(t);
                    }}
                    className="flex-1 accent-[#2DD4BF]"
                  />
                ) : (
                  <div className="flex-1" />
                )}
                <button
                  type="button"
                  aria-label="Toggle detection overlays"
                  onClick={() => setShowOverlays((s) => !s)}
                  className="rounded p-1 text-white hover:text-[#2DD4BF]"
                >
                  {showOverlays ? <Eye size={16} /> : <EyeOff size={16} />}
                </button>
                <button
                  type="button"
                  aria-label="Fullscreen"
                  onClick={() => {
                    if (document.fullscreenElement) void document.exitFullscreen();
                    else void containerRef.current?.requestFullscreen();
                  }}
                  className="rounded p-1 text-white hover:text-[#2DD4BF]"
                >
                  <Maximize size={16} />
                </button>
              </div>
            </div>

            {/* Telemetry Strip */}
            <div className="grid grid-cols-4 divide-x divide-[#252D38] border-t border-[#252D38] bg-[#10151B]">
              <div className="p-3">
                <div className="text-[11px] text-[#94A3B8]">Active Tracks</div>
                <div className="mt-0.5 font-mono-telemetry text-lg font-semibold">
                  {filteredDetections.length}
                </div>
              </div>
              <div className="p-3">
                <div className="text-[11px] text-[#94A3B8]">Inference FPS</div>
                <div className="mt-0.5 font-mono-telemetry text-lg font-semibold text-[#2DD4BF]">
                  {playing && analyzing ? telemetry.fps.toFixed(1) : "—"}
                </div>
              </div>
              <div className="p-3">
                <div className="text-[11px] text-[#94A3B8]">Processing</div>
                <div className="mt-0.5 font-mono-telemetry text-lg font-semibold">
                  {telemetry.ms ? `${telemetry.ms} ms` : "—"}
                </div>
              </div>
              <div className="p-3">
                <div className="text-[11px] text-[#94A3B8]">Zones / Lines</div>
                <div className="mt-0.5 font-mono-telemetry text-lg font-semibold">
                  {zones.length} / {lines.length}
                </div>
              </div>
            </div>
          </div>

          {/* Live Event Timeline */}
          <section className="rounded-lg border border-[#252D38] bg-[#10151B]">
            <div className="flex items-center justify-between border-b border-[#252D38] px-4 py-2.5">
              <div className="flex items-center gap-2 text-xs font-medium">
                <Activity size={14} className="text-[#2DD4BF]" />
                <span>Recent Confirmed Events</span>
              </div>
              <span className="font-mono-telemetry text-[11px] text-[#64748B]">
                {liveEvents.length} shown
              </span>
            </div>
            <div className="divide-y divide-[#252D38] max-h-56 overflow-y-auto">
              {liveEvents.length === 0 ? (
                <div className="px-4 py-6 text-center text-xs text-[#94A3B8]">
                  Confirmed temporal transitions will appear here during playback.
                </div>
              ) : (
                liveEvents.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between px-4 py-2 text-xs"
                  >
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-[#151B23] px-1.5 py-0.5 font-mono-telemetry text-[10px] text-[#2DD4BF]">
                        {ev.event_type}
                      </span>
                      <span className="capitalize text-[#F0F4F8]">
                        {ev.object_class} {ev.track_id ? `#${ev.track_id}` : ""}
                      </span>
                    </div>
                    <div className="font-mono-telemetry text-[11px] text-[#94A3B8]">
                      {Math.round(ev.confidence_max * 100)}% · {(ev.confirmation_us / 1_000_000).toFixed(1)}s
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>
        </div>

        {/* Right Telemetry & Settings Sidebar */}
        {panelOpen && (
          <aside className="space-y-4">
            {sessionId && <Diagnostics key={sessionId} sessionId={sessionId} />}
            <section className="rounded-lg border border-[#252D38] bg-[#10151B] p-4 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                  Inference Controls
                </h2>
                <span className="rounded bg-[#151B23] px-2 py-0.5 font-mono-telemetry text-[10px] text-[#2DD4BF] border border-[#252D38]">
                  CPU
                </span>
              </div>

              <label className="grid gap-1 text-xs text-[#94A3B8]">
                Detector
                <select value={modelId} onChange={(event) => setModelId(event.target.value)}
                  className="w-full rounded border border-[#334155] bg-[#151B23] p-2 text-[#F0F4F8]">
                  <option value="">Source default</option>
                  {models.map((model) => <option key={model.id} value={model.id} disabled={!model.available}>
                    {model.name}{model.available ? "" : " · unavailable"}
                  </option>)}
                </select>
              </label>
              <div>
                <div className="flex justify-between text-xs mb-1">
                  <span className="text-[#94A3B8]">Confidence</span>
                  <span className="font-mono-telemetry text-[#2DD4BF]">{threshold}%</span>
                </div>
                <input
                  type="range"
                  min={5}
                  max={95}
                  aria-label="Confidence threshold"
                  value={threshold}
                  onChange={(e) => setThreshold(Number(e.target.value))}
                  className="w-full accent-[#2DD4BF]"
                />
              </div>

              <div>
                <div className="flex justify-between text-xs mb-1">
                  <span className="text-[#94A3B8]">Sample Rate</span>
                  <span className="font-mono-telemetry text-[#2DD4BF]">{sampleRate} FPS</span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={15}
                  aria-label="Sample rate"
                  value={sampleRate}
                  onChange={(e) => setSampleRate(Number(e.target.value))}
                  className="w-full accent-[#2DD4BF]"
                />
              </div>

              <div>
                <label className="block text-xs text-[#94A3B8] mb-1">Class Filter</label>
                <input
                  type="text"
                  placeholder="e.g. car, person"
                  value={classFilter}
                  onChange={(e) => setClassFilter(e.target.value)}
                  className="w-full rounded border border-[#252D38] bg-[#151B23] px-2.5 py-1.5 text-xs text-[#F0F4F8] placeholder-[#64748B]"
                />
              </div>

              <label className="flex items-center justify-between text-xs text-[#94A3B8] cursor-pointer">
                <span>Save Keyframe Evidence</span>
                <input
                  type="checkbox"
                  checked={saveEvidence}
                  onChange={(e) => setSaveEvidence(e.target.checked)}
                  className="accent-[#2DD4BF]"
                />
              </label>
            </section>

            <section className="rounded-lg border border-[#252D38] bg-[#10151B]">
              <div className="flex items-center justify-between border-b border-[#252D38] px-4 py-2.5">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                  Active Objects
                </h2>
                <span className="font-mono-telemetry text-xs text-[#2DD4BF]">
                  {filteredDetections.length}
                </span>
              </div>
              <div className="divide-y divide-[#252D38] max-h-72 overflow-y-auto">
                {filteredDetections.length === 0 ? (
                  <div className="px-4 py-6 text-center text-xs text-[#64748B]">
                    No active tracks
                  </div>
                ) : (
                  filteredDetections.map((det, idx) => (
                    <div
                      key={`${det.track_id ?? "untracked"}-${det.class_id}-${idx}`}
                      className="flex items-center justify-between px-4 py-2 text-xs"
                    >
                      <div className="flex items-center gap-2">
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{ backgroundColor: classColor(det.label) }}
                        />
                        <span className="capitalize text-[#F0F4F8]">{det.label}</span>
                        {det.track_id && (
                          <span className="font-mono-telemetry text-[#64748B]">
                            #{det.track_id}
                          </span>
                        )}
                      </div>
                      <span className="font-mono-telemetry text-[#94A3B8]">
                        {Math.round(det.confidence * 100)}%
                      </span>
                    </div>
                  ))
                )}
              </div>
            </section>
          </aside>
        )}
      </div>
    </AppShell>
  );
}
