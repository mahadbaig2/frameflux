/**
 * Typed API client for FrameFlux Control Plane (/api/v1).
 */

export interface ApiSource {
  id: string;
  owner_id: string;
  name: string;
  source_type: "demo" | "file" | "webcam" | "screen" | "rtsp" | "rtmp";
  uri: string | null;
  status: string;
  config_revision: number;
  config: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

export interface SessionDiagnostics {
  input_fps: number;
  effective_fps: number;
  target_fps: number;
  inference_p50_ms: number;
  inference_p95_ms: number;
  worker_p95_ms: number;
  window_samples: number;
  queue_depth: number;
  queue_high_water: number;
  in_flight: boolean;
  failed_inferences: number;
  persistence_retries: number;
  lost_events: number;
  completed_frames: number;
  skipped_frames: number;
  dropped_frames: number;
  worker_alive: boolean;
  last_result_ms_ago: number | null;
}

export interface ApiEvent {
  playback?: {
    status: "available" | "expired" | "missing" | "not_recorded" | "unknown";
    url?: string;
    kind?: string;
    fps?: number;
    threshold?: number;
    expires_at?: string;
  };
  session_status?: string;
  termination_reason?: string;
  config_revision?: number;
  id: string;
  stream_id: string;
  session_id: string;
  source_name: string;
  track_id: string | null;
  event_type: string;
  object_class: string;
  first_observed_us: number;
  last_observed_us: number;
  confirmation_us: number;
  committed_at: string | null;
  hit_count: number;
  confidence_mean: number;
  confidence_max: number;
  rule_revision: number;
  model_id: string;
  model_version: string;
  geometry_id: string | null;
  geometry_name: string | null;
  coverage_status: string;
  gap_flag: boolean;
  reason: string;
  idempotency_key: string;
}

export interface ApiReadiness {
  status: string;
  database: string;
  mobilenet_ssd: string;
  livekit: string;
}

export interface ApiMetrics {
  active_sessions: number;
  sessions: Array<{
    session_id: string;
    stream_id: string;
    source_name: string;
    state: string;
    model_id: string;
    inference_fps: number;
    inference_ms: number;
    dropped_frames: number;
    skipped_frames: number;
    completed_frames: number;
    active_tracks: number;
    queue_depth: number;
  }>;
  total_sources: number;
  total_events: number;
  total_evidence: number;
  evidence_storage_bytes: number;
  evidence_quota_bytes: number;
}

export interface ApiEvidenceItem {
  id: string;
  event_id: string;
  kind: string;
  mime_type: string;
  size_bytes: number;
  width: number;
  height: number;
  caption: string;
  sha256: string;
  created_at: string | null;
  expires_at: string | null;
  source_name: string;
  object_class: string;
  event_type: string;
  confidence_max: number;
  offset_s: number;
  file_url: string;
}

export interface ApiModelInfo {
  id: string;
  name: string;
  device: string;
  license: string;
  available: boolean;
  reason: string;
}

export interface ApiPipelinePreset {
  id: string;
  name: string;
  description: string;
  revision: number;
  config: Record<string, unknown>;
  created_at: string | null;
}

export interface ApiAutomationRule {
  id: string;
  name: string;
  enabled: boolean;
  event_type: string;
  object_class: string | null;
  action_type: string;
  destination: string | null;
  cooldown_sec: number;
  delivery_count: number;
  last_status: string;
}

export interface ApiPrincipal {
  user_id: string;
  username: string;
  role: "admin" | "operator" | "investigator";
  is_admin: boolean;
  permitted_source_ids: string[] | null;
  expires_at: string | null;
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

let authEpoch = 0;

export async function authFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const requestEpoch = authEpoch;
  const method = (init?.method ?? "GET").toUpperCase();
  const headers = new Headers(init?.headers);
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = readCookie("ff_csrf");
    if (csrf && !headers.has("X-CSRF-Token")) {
      headers.set("X-CSRF-Token", csrf);
    }
  }
  const res = await fetch(input, {
    credentials: "include",
    ...init,
    headers,
  });
  if (res.status === 401 && requestEpoch === authEpoch && typeof window !== "undefined") {
    const urlStr = typeof input === "string" ? input : input.toString();
    if (!urlStr.includes("/auth/login")) {
      window.dispatchEvent(new Event("frameflux:unauthorized"));
    }
  }
  return res;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authFetch(`/api/v1${path}`, {
    cache: "no-store",
    ...init,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `HTTP ${res.status}`);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  getMe: () => request<ApiPrincipal>("/auth/me"),
  login: async (username: string, password: string) => {
    const data = await request<{ user: ApiPrincipal; expires_at: string }>("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    authEpoch += 1;
    return data;
  },
  logout: async () => {
    authEpoch += 1;
    return request<{ status: string }>("/auth/logout", { method: "POST" });
  },
  getReadiness: () => request<ApiReadiness>("/health/ready"),
  getMetrics: () => request<ApiMetrics>("/metrics"),
  listSources: () => request<ApiSource[]>("/sources"),
  createSource: (body: {
    name: string;
    source_type: ApiSource["source_type"];
    uri?: string;
    config?: Record<string, unknown>;
  }) =>
    request<ApiSource>("/sources", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateSource: (
    id: string,
    body: { name?: string; expected_revision: number; config: Record<string, unknown> },
  ) =>
    request<ApiSource>(`/sources/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteSource: (id: string) => request<void>(`/sources/${id}`, { method: "DELETE" }),
  startSession: (
    sourceId: string,
    body: {
      model_id?: string;
      threshold?: number;
      fps?: number;
      time_base?: string;
      predecessor_id?: string;
      save_evidence?: boolean;
      zones?: unknown[];
      lines?: unknown[];
    },
  ) =>
    request<{
      session_id: string;
      stream_id: string;
      status: string;
      model_id: string;
      model_version: string;
      ws_path: string;
    }>(`/sources/${sourceId}/sessions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  stopSession: (sessionId: string) =>
    request<{ session_id: string; status: string }>(`/sessions/${sessionId}`, {
      signal: AbortSignal.timeout(4000),
      keepalive: true,
      method: "DELETE",
    }),
  getSession: (id: string, signal?: AbortSignal) =>
    request<{diagnostics: SessionDiagnostics | null}>(`/sessions/${id}`, { signal }),
  listEvents: (params?: { q?: string; event_type?: string; limit?: number; offset?: number;
    stream_id?: string; session_id?: string; since?: string; until?: string }) => {
    const sp = new URLSearchParams();
    if (params?.q) sp.set("q", params.q);
    for (const key of ["offset", "stream_id", "session_id", "since", "until"] as const) {
      if (params?.[key]) sp.set(key, String(params[key]));
    }
    if (params?.event_type) sp.set("event_type", params.event_type);
    if (params?.limit) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return request<ApiEvent[]>(`/events${qs ? `?${qs}` : ""}`);
  },
  deleteEvent: (id: string) => request<void>(`/events/${id}`, { method: "DELETE" }),
  clearEvents: () => request<void>("/events", { method: "DELETE" }),
  listEvidence: () => request<ApiEvidenceItem[]>("/evidence"),
  deleteEvidence: (id: string) => request<void>(`/evidence/${id}`, { method: "DELETE" }),
  search: (body: { query: string; object_class?: string; event_type?: string; limit?: number }) =>
    request<{
      query: string;
      count: number;
      mode: string;
      results: Array<{
        event_id: string;
        session_id: string;
        source_name: string;
        event_type: string;
        object_class: string;
        track_id: string | null;
        confidence_max: number;
        offset_s: number;
        committed_at: string | null;
        coverage_status: string;
        evidence: Array<{ id: string; kind: string; caption: string; file_url: string }>;
      }>;
    }>("/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  askAssistant: (question: string) =>
    request<{
      answer: string;
      citations: Array<{
        event_id: string;
        source_name: string;
        object_class: string;
        event_type: string;
        offset_s: number;
        confidence_max: number;
        committed_at: string | null;
      }>;
      uncertainty: string;
      observations_count: number;
    }>("/assistant", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }),
  listModels: () => request<ApiModelInfo[]>("/models"),
  listPipelines: () => request<ApiPipelinePreset[]>("/pipelines"),
  createPipeline: (body: { name: string; description: string; config: Record<string, unknown> }) =>
    request<ApiPipelinePreset>("/pipelines", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listRules: () => request<ApiAutomationRule[]>("/rules"),
  createRule: (body: {
    name: string;
    event_type: string;
    object_class?: string;
    action_type: string;
    destination?: string;
    cooldown_sec: number;
  }) =>
    request<ApiAutomationRule>("/rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  toggleRule: (id: string, enabled: boolean) =>
    request<{ id: string; enabled: boolean }>(`/rules/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    }),
  deleteRule: (id: string) => request<void>(`/rules/${id}`, { method: "DELETE" }),
};
