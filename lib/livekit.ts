// A monitor sends one sampled JPEG at a time, preserving the source playback clock.
export async function connectMonitor(id: string) {
  const response = await fetch(`/api/v1/sessions/${id}/grant`, { method: "POST" });
  if (!response.ok) throw new Error("LiveKit grant failed");
  const grant = await response.json();
  if (!grant.livekit_enabled) return null;
  const { Room } = await import("livekit-client");
  const room = new Room();
  let pending: ((response: Response) => void) | undefined;
  let fail: (() => void) | undefined;
  room.registerTextStreamHandler("prediction", async (reader, sender) => {
    if (sender.identity === "worker") pending?.(new Response(await reader.readAll()));
  });
  function close() {
    fail?.();
    void room.disconnect();
  }
  try {
    await room.connect(grant.url, grant.token);
  } catch (error) {
    close();
    throw error;
  }
  return {
    close,
    async frame(blob: Blob, time: number) {
      let timer: number | undefined;
      try {
        return await new Promise<Response>((resolve, reject) => {
          pending = resolve;
          fail = () => reject(new Error("LiveKit frame delivery failed"));
          timer = window.setTimeout(fail, 10000);
          const file = new File([blob], `${time}.jpg`, { type: "image/jpeg" });
          void room.localParticipant.sendFile(file, {
            topic: "frame", destinationIdentities: ["worker"], compress: false,
          }).catch(reject);
        });
      } finally {
        window.clearTimeout(timer);
        pending = fail = undefined;
      }
    },
  };
}
