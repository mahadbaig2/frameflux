import type { Room } from "livekit-client";
import { authFetch } from "@/lib/api";

// Publish a clone so ending an analysis session never stops the local preview.
export class MissingLiveKit extends Error {}

export async function publishVideo(id: string, stream: MediaStream, screen: boolean,
                                   interrupted: () => void, signal: AbortSignal) {
  const response = await authFetch(`/api/v1/sessions/${id}/grant`, { method: "POST", signal });
  if (!response.ok) throw new Error("LiveKit grant failed");
  const grant = await response.json();
  if (!grant.livekit_enabled) throw new MissingLiveKit("Configure LiveKit to analyze camera or screen video.");
  const sdk = await import("livekit-client");
  signal.throwIfAborted();
  const room: Room = new sdk.Room({ disconnectOnPageLeave: true });
  const track = stream.getVideoTracks()[0].clone();
  const close = () => {
    room.removeAllListeners();
    track.stop();
    void room.disconnect();
  };
  signal.addEventListener("abort", close, { once: true });
  try {
    await room.connect(grant.url, grant.token, { autoSubscribe: false, maxRetries: 0 });
    signal.throwIfAborted();
    room.on(sdk.RoomEvent.Disconnected, interrupted);
    room.on(sdk.RoomEvent.Reconnecting, interrupted);
    room.on(sdk.RoomEvent.LocalTrackUnpublished, interrupted);
    const publication = await room.localParticipant.publishTrack(track, {
      source: screen ? sdk.Track.Source.ScreenShare : sdk.Track.Source.Camera,
      simulcast: false,
      videoCodec: "vp8",
    });
    return publication.trackSid;
  } catch (error) {
    close();
    throw error;
  }
}
