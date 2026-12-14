/**
 * Versioned real-time contracts matching `vision/contracts/schemas.py`.
 */

export type TimeBase = "file_pts" | "live_relative" | "arrival";

export type SourceLifecycleState =
  | "idle"
  | "connecting"
  | "connected"
  | "starting"
  | "running"
  | "processing"
  | "paused"
  | "reconnecting"
  | "degraded"
  | "disconnected"
  | "failed"
  | "stopped";

export type EventType =
  | "object_appeared"
  | "object_visibility_lost"
  | "object_entered_zone"
  | "object_exited_zone"
  | "object_crossed_line"
  | "object_count_changed"
  | "object_stationary"
  | "object_movement_resumed"
  | "scene_activity_changed"
  | "stream_disconnected"
  | "stream_recovered"
  | "coverage_interrupted";

export type CoverageStatus = "covered" | "interrupted" | "degraded";

export interface Detection {
  class_id: number;
  label: string;
  confidence: number;
  xyxy: [number, number, number, number];
  track_id: string | null;
}

export interface PredictionMessage {
  v: 1;
  type: "prediction";
  stream_id: string;
  session_id: string;
  frame_id: number;
  source_us: number;
  time_base: TimeBase;
  processed_at: string;
  inference_ms: number;
  processing_ms: number;
  worker_age_ms: number;
  width: number;
  height: number;
  rotation_applied_deg: 0 | 90 | 180 | 270;
  model_id: string;
  model_version: string;
  device: string;
  config_revision: number;
  objects: Detection[];
}

export interface TemporalEventContract {
  v: 1;
  type: "event";
  event_id: string;
  stream_id: string;
  session_id: string;
  track_id: string | null;
  event_type: EventType;
  object_class: string;
  first_observed_us: number;
  last_observed_us: number;
  confirmation_us: number;
  committed_at: string;
  hit_count: number;
  confidence_mean: number;
  confidence_max: number;
  rule_revision: number;
  model_id: string;
  model_version: string;
  geometry_id: string | null;
  geometry_name: string | null;
  coverage_status: CoverageStatus;
  gap_flag: boolean;
  reason: string;
  idempotency_key: string;
}

export interface StreamHealthContract {
  v: 1;
  type: "status" | "metrics" | "heartbeat" | "coverage_gap";
  stream_id: string;
  session_id: string;
  state: SourceLifecycleState;
  timestamp: string;
  input_fps: number;
  inference_fps: number;
  inference_ms: number;
  dropped_frames: number;
  skipped_frames: number;
  active_tracks: number;
  queue_depth: number;
  message: string;
}

export interface NormalizedPoint {
  x: number;
  y: number;
}

export interface ZoneConfig {
  id: string;
  name: string;
  points: NormalizedPoint[];
  classes: string[];
  min_dwell_ms: number;
}

export interface LineConfig {
  id: string;
  name: string;
  start: NormalizedPoint;
  end: NormalizedPoint;
  direction: "any" | "in" | "out";
  classes: string[];
}
