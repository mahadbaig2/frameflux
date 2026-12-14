"use client";
import { useEffect, useState, useRef } from "react";
import {
  Activity,
  Video,
  Upload,
  ScanLine,
  Settings2,
  Maximize,
  Pause,
  Play,
  History,
  Eye,
  EyeOff,
  ArrowDownLeft,
  ArrowUpRight,
  CarFront,
  PersonStanding,
  Box,
  Bus,
  MonitorPlay,
  Trash2,
  Download,
  RotateCcw,
  Square,
  Layers,
} from "lucide-react";
type Track = { id: number; label: string; confidence: number; box: number[] };
type Entry = Omit<Track, "box"> & {
  track: number;
  offset: number;
  source: string;
  created: number;
  session: string;
  kind: string;
};
type Source = { name: string; url?: string; stream?: MediaStream };
const demo = { name: "City traffic", url: "/demo.mp4" };
const clock = (s: number) =>
  [Math.floor(s / 60), Math.floor(s % 60)]
    .map((x) => String(x).padStart(2, "0"))
    .join(":");
const color = (label: string) =>
  label === "car" ? "#59f1be" : label === "person" ? "#ffe36c" : "#7cd4ff";
function SymbolIcon({ label }: { label: string }) {
  const Icon =
    label === "car"
      ? CarFront
      : label === "person"
        ? PersonStanding
        : label === "bus"
          ? Bus
          : Box;
  return <Icon size={18} />;
}
export default function Home() {
  const video = useRef<HTMLVideoElement>(null),
    picker = useRef<HTMLInputElement>(null);
  const [ratio, setRatio] = useState(16 / 9);
  const [src, setSrc] = useState<Source>(demo),
    [playing, play] = useState(false),
    [pos, seek] = useState(0),
    [duration, lengthOf] = useState(0);
  const [items, tracks] = useState<Track[]>([]),
    [events, history] = useState<Entry[]>([]),
    [archive, show] = useState(false);
  const [rate, hz] = useState(5),
    [threshold, min] = useState(55),
    [boxes, overlay] = useState(true),
    [session, reset] = useState("");
  const [stats, metrics] = useState({ ms: 0, fps: 0 }),
    [online, health] = useState(false),
    [message, notify] = useState(""),
    [filter, search] = useState("");
  const [cameraBusy, waiting] = useState(false);
  async function refresh() {
    try {
      const r = await fetch("/vision/events", { cache: "no-store" });
      if (!r.ok) throw Error();
      history(await r.json());
      health(true);
    } catch {
      health(false);
    }
  }
  useEffect(() => {
    const timer = setInterval(refresh, 5000);
    const initial = setTimeout(refresh, 0);
    return () => {
      clearTimeout(initial);
      clearInterval(timer);
    };
  }, []);
  async function camera() {
    waiting(true);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: true,
        audio: false,
      });
      setSrc({ name: "Webcam", stream });
    } catch {
      notify(
        "Camera unavailable. Check permissions and use localhost or HTTPS, then retry.",
      );
    } finally {
      waiting(false);
    }
  }
  useEffect(() => {
    const v = video.current!;
    const stream = src.stream;
    let retry: number;
    const init = window.setTimeout(() => {
      reset(crypto.randomUUID());
      tracks([]);
      seek(0);
      lengthOf(v.duration || 0);
      notify("");
      metrics({ fps: 0, ms: 0 });
    }, 0);
    v.srcObject = stream ?? null;
    if (stream) {
      const track = stream.getVideoTracks()[0];
      track.onended = () => {
        notify("Camera disconnected. Retrying…");
        retry = window.setTimeout(camera, 2000);
      };
    } else if (src.url) v.src = src.url;

    if (!v.closest("[hidden]") && (stream || src.url))
      v.play().catch((e) => {
        if (e.name !== "AbortError")
          notify(
            "Playback unavailable. Press play or select a browser-compatible video.",
          );
      });
    return () => {
      clearTimeout(init);
      clearTimeout(retry);
      stream?.getTracks().forEach((t) => t.stop());
      v.pause();
      v.srcObject = null;
      v.removeAttribute("src");
      v.load();
      if (src.url?.startsWith("blob:")) URL.revokeObjectURL(src.url);
    };
  }, [src]);
  useEffect(() => {
    if (!playing || !session || archive) return;
    const v = video.current!,
      canvas = document.createElement("canvas"),
      ctx = canvas.getContext("2d")!;
    const controller = new AbortController();
    let timer: number,
      expiry: number,
      last = -1,
      previous = 0;
    async function sample() {
      if (controller.signal.aborted) return;
      const start = performance.now(),
        t = v.currentTime;
      try {
        if (v.readyState < 2 || v.seeking || t <= last) return;
        last = t;
        const scale = Math.min(1, 640 / Math.max(v.videoWidth, v.videoHeight));
        canvas.width = Math.max(1, v.videoWidth * scale);
        canvas.height = Math.max(1, v.videoHeight * scale);
        ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
        const body = await new Promise<Blob | null>((done) =>
          canvas.toBlob(done, "image/jpeg", 0.82),
        );
        if (!body || controller.signal.aborted) return;
        const query = new URLSearchParams({
          session,
          source: src.name,
          t: String(t),
          threshold: String(threshold / 100),
        });
        const response = await fetch("/vision/frame?" + query, {
          method: "POST",
          body,
          signal: AbortSignal.any([
            controller.signal,
            AbortSignal.timeout(4000),
          ]),
        });
        if (response.status === 409) return;
        if (!response.ok) throw Error();
        const result = await response.json();
        if (controller.signal.aborted) return;
        const now = performance.now();
        health(true);
        metrics({
          ms: result.ms,
          fps: previous ? Math.min(rate, 1000 / (now - previous)) : 0,
        });
        previous = now;
        clearTimeout(expiry);
        const budget = src.stream ? 500 : 300;
        const age = (v.currentTime - t) * 1000;
        tracks(age < budget ? result.objects : []);
        expiry = window.setTimeout(() => tracks([]), Math.max(0, budget - age));
        if (result.changed) void refresh();
      } catch {
        if (!controller.signal.aborted) {
          health(false);
          tracks([]);
          metrics({ ms: 0, fps: 0 });
        }
      } finally {
        if (!controller.signal.aborted)
          timer = window.setTimeout(
            sample,
            Math.max(20, 1000 / rate - (performance.now() - start)),
          );
      }
    }
    void sample();
    return () => {
      controller.abort();
      clearTimeout(timer);
      clearTimeout(expiry);
    };
  }, [playing, session, src, rate, threshold, archive]);
  function openArchive() {
    if (cameraBusy) return;
    video.current?.pause();
    if (src.stream) setSrc(demo);
    show(true);
  }
  function jump(t: number) {
    const v = video.current!;
    v.currentTime = t;
    seek(t);
    reset(crypto.randomUUID());
    tracks([]);
  }
  const selected = events.filter(
    (e) =>
      (archive || e.session === session) &&
      [e.source, e.label, e.kind]
        .join(" ")
        .toLowerCase()
        .includes(filter.toLowerCase()),
  );
  const data = archive ? selected : selected.slice(0, 8);
  return (
    <>
      <header>
        <div className="wrap bar">
          <strong className="brand">
            <span className="logo">
              <Layers />
            </span>
            FrameFlux
          </strong>
          <nav>
            {["Monitor", "Event history"].map((x, i) => (
              <button
                key={x}
                className={archive === !!i ? "chosen" : ""}
                onClick={() => {
                  if (i) openArchive();
                  else show(false);
                  search("");
                }}
              >
                {i ? <History /> : <MonitorPlay />}
                {x}
              </button>
            ))}
          </nav>
          <span className="status">
            <i className={online ? "" : "off"} />
            {online ? "Engine online" : "Connecting…"}
          </span>
        </div>
      </header>
      <main className="wrap">
        <div hidden={archive}>
          <div className="heading">
            <div>
              <small>LIVE WORKSPACE</small>
              <h1>Stream monitor</h1>
            </div>
            <div className="actions">
              {src !== demo && (
                <button onClick={() => setSrc(demo)}>
                  <RotateCcw />
                  Demo
                </button>
              )}
              <input
                type="file"
                accept="video/*"
                ref={picker}
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f)
                    setSrc({
                      name: f.name.slice(0, 180),
                      url: URL.createObjectURL(f),
                    });
                  e.target.value = "";
                }}
              />
              <button onClick={() => picker.current?.click()}>
                <Upload />
                Open video
              </button>
              <button
                disabled={cameraBusy}
                className="primary"
                onClick={() => (src.stream ? setSrc(demo) : camera())}
              >
                {src.stream ? <Square /> : <Video />}
                {src.stream
                  ? "Stop camera"
                  : cameraBusy
                    ? "Connecting…"
                    : "Use webcam"}
              </button>
            </div>
          </div>
          {message && <p role="alert">{message}</p>}
          <div className="grid">
            <section className="viewer">
              <div className="row">
                <h2>
                  <ScanLine />
                  {src.name}
                </h2>
                <span className="badge">
                  {src === demo
                    ? "Demo video"
                    : src.stream
                      ? "Camera"
                      : "Local file"}
                </span>
              </div>
              <div className="screen">
                <div
                  className="picture"
                  style={{
                    aspectRatio: ratio,
                    height: "min(100cqh, " + 100 / ratio + "cqw)",
                  }}
                >
                  <video
                    ref={video}
                    muted
                    playsInline
                    onPlay={() => play(true)}
                    onPause={() => play(false)}
                    onTimeUpdate={(e) => seek(e.currentTarget.currentTime)}
                    onLoadedMetadata={(e) => {
                      lengthOf(e.currentTarget.duration);
                      setRatio(
                        e.currentTarget.videoWidth /
                          e.currentTarget.videoHeight,
                      );
                    }}
                    onEnded={() => {
                      tracks([]);
                      if (src === demo) {
                        jump(0);
                        void video.current?.play();
                      }
                    }}
                  />
                  {boxes &&
                    items.map((o) => {
                      const [x, y, r, b] = o.box;
                      return (
                        <div
                          key={o.id}
                          className="bound"
                          style={{
                            color: color(o.label),
                            left: x * 100 + "%",
                            top: y * 100 + "%",
                            width: (r - x) * 100 + "%",
                            height: (b - y) * 100 + "%",
                          }}
                        >
                          <b
                            style={{
                              background: color(o.label),
                              top: y < 0.08 ? 0 : -19,
                            }}
                          >
                            {o.label} {o.id} · {Math.round(o.confidence * 100)}%
                          </b>
                        </div>
                      );
                    })}
                </div>
                <div className="controls">
                  {!src.stream && (
                    <button
                      title={playing ? "Pause" : "Play"}
                      onClick={() => {
                        const v = video.current!;
                        if (playing) v.pause();
                        else {
                          if (v.ended) jump(0);
                          void v.play();
                        }
                      }}
                    >
                      {playing ? <Pause /> : <Play />}
                    </button>
                  )}
                  <span>
                    {clock(pos)}
                    {!src.stream && " / " + clock(duration || 0)}
                  </span>
                  {src.stream ? (
                    <div style={{ flex: 1 }} />
                  ) : (
                    <input
                      type="range"
                      aria-label="Playback position"
                      value={pos}
                      max={duration || 1}
                      step=".1"
                      onChange={(e) => jump(+e.target.value)}
                    />
                  )}
                  <button
                    title="Toggle overlays"
                    aria-pressed={boxes}
                    onClick={() => overlay(!boxes)}
                  >
                    {boxes ? <Eye /> : <EyeOff />}
                  </button>
                  <button
                    title="Fullscreen"
                    onClick={(e) =>
                      document.fullscreenElement
                        ? document.exitFullscreen()
                        : e.currentTarget
                            .closest(".screen")
                            ?.requestFullscreen()
                    }
                  >
                    <Maximize />
                  </button>
                </div>
              </div>
              <div className="metrics">
                {[
                  ["Active tracks", items.length],
                  ["Inference FPS", playing ? stats.fps.toFixed(1) : "—"],
                  ["Processing", stats.ms ? stats.ms + " ms" : "—"],
                ].map(([label, n]) => (
                  <div key={label}>
                    <small>{label}</small>
                    <strong>{n}</strong>
                  </div>
                ))}
              </div>
            </section>
            <aside>
              <section>
                <div className="row">
                  <h2>
                    <Settings2 />
                    Inference
                  </h2>
                  <span className="badge">CPU</span>
                </div>
                <div className="settings">
                  <div>
                    MobileNet SSD <span>+ ByteTrack</span>
                  </div>
                  {[
                    ["Confidence", threshold, 30, 95, "%"],
                    ["Sample rate", rate, 1, 10, " FPS"],
                  ].map(([name, val, lo, hi, unit], i) => (
                    <label key={name}>
                      {name}
                      <b>
                        {val}
                        {unit}
                      </b>
                      <input
                        type="range"
                        min={lo}
                        max={hi}
                        value={val}
                        onChange={(e) => (i ? hz : min)(+e.target.value)}
                      />
                    </label>
                  ))}
                </div>
              </section>
              <section className="active">
                <div className="row">
                  <h2>
                    <ScanLine />
                    Tracked objects
                  </h2>
                  <span className="badge">{items.length}</span>
                </div>
                <div className="objects">
                  {items.map((o) => (
                    <div key={o.id}>
                      <SymbolIcon label={o.label} />
                      {o.label} <em>#{o.id}</em>
                      <b>{Math.round(o.confidence * 100)}%</b>
                    </div>
                  ))}
                  {!items.length && <p>No active tracks</p>}
                </div>
              </section>
            </aside>
          </div>
        </div>
        {archive && (
          <div className="heading">
            <div>
              <small>LOCAL STORAGE</small>
              <h1>Event history</h1>
            </div>
            <div className="actions">
              <a
                download="frameflux.json"
                href={
                  "data:application/json," +
                  encodeURIComponent(JSON.stringify(selected))
                }
              >
                <Download />
                Export JSON
              </a>
              <button
                onClick={async () => {
                  if (confirm("Delete all saved events?")) {
                    await fetch("/vision/events", { method: "DELETE" });
                    void refresh();
                  }
                }}
              >
                <Trash2 />
                Clear all
              </button>
            </div>
          </div>
        )}
        <section className="timeline">
          <div className="row">
            <h2>
              <Activity />
              {archive ? "Saved events" : "Event timeline"}
            </h2>
            {archive ? (
              <input
                placeholder="Filter events"
                aria-label="Filter events"
                value={filter}
                onChange={(e) => search(e.target.value)}
              />
            ) : (
              <button onClick={openArchive}>View history →</button>
            )}
          </div>
          {data.map((e) => (
            <div className="event" key={e.id}>
              <span>
                {e.kind === "Appeared" ? <ArrowDownLeft /> : <ArrowUpRight />}
                {e.kind}
              </span>
              <span>
                {e.label} #{e.track}
              </span>
              <em>{Math.round(e.confidence * 100)}%</em>
              <em>{e.source}</em>
              {archive && (
                <em>{new Date(e.created * 1000).toLocaleString()}</em>
              )}
              <button
                disabled={
                  !!src.stream ||
                  !(
                    e.session === session ||
                    (src === demo && e.source === demo.name)
                  )
                }
                onClick={() => {
                  show(false);
                  jump(e.offset);
                  window.scrollTo(0, 0);
                }}
              >
                {clock(e.offset)}
              </button>
            </div>
          ))}
          {!data.length && (
            <p>
              {archive
                ? "No matching events"
                : "Confirmed appearances and visibility changes will appear here."}
            </p>
          )}
        </section>
        <footer>
          Frames are processed by the connected Python server. Only the latest
          500 event records are stored.
        </footer>
      </main>
    </>
  );
}
