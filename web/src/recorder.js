import { makeKey } from "./api.js";
import { serverClock } from "./capture-api.js";
import { acquireCapture, getBatch, putBatch, putChunk } from "./capture-store.js";
import { announce } from "./capture-transfer.js";

const sliceMs = 2000;
const deadlineMargin = 120;
const maxBytes = 16 * 1024 * 1024;

export const batchId = (owner, session, group) => [owner, session, group].join(":");

function mediaOptions(mode) {
  if (!navigator.mediaDevices?.getUserMedia || !globalThis.MediaRecorder || !window.isSecureContext) {
    throw new Error("设备采集需要 HTTPS 或 localhost，并且浏览器须支持录制。");
  }
  const types = mode === "audio" ? ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"] :
    ["video/webm;codecs=vp8,opus", "video/webm", "video/mp4"];
  const mimeType = types.find(type => MediaRecorder.isTypeSupported(type));
  if (!mimeType) throw new Error("当前浏览器没有本课堂可用的录制格式。");
  return { mimeType, audioBitsPerSecond: 128000, ...(mode === "audiovisual" ? { videoBitsPerSecond: 1000000 } : {}) };
}

export async function authorizeDevice(owner, classroom, session, change, signal) {
  const options = mediaOptions(session.mode);
  const id = batchId(owner, session.id, classroom.group_id);
  const release = await acquireCapture(id);
  let stream;
  try {
    const stored = await getBatch(id);
    if (stored && stored.phase !== "ready") throw new Error("此设备已有本节录制，请等待本机分片补传。");
    const batch = stored ?? {
      id, owner, classId: classroom.id, session: session.id, group: classroom.group_id,
      recorder: makeKey(), phase: "ready", next: 0, lastEnd: 0,
    };
    await putBatch(batch);
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: session.mode === "audiovisual" });
      if (!stream.getAudioTracks().some(track => track.readyState === "live") ||
          (session.mode === "audiovisual" && !stream.getVideoTracks().some(track => track.readyState === "live"))) {
        throw new Error("未取得本节所需的设备轨道。");
      }
    } catch (error) {
      const denied = error.name === "NotAllowedError" || error.name === "SecurityError";
      await announce({ ...batch, error: denied ? "PERMISSION_DENIED" : "NO_DEVICE" },
        denied ? "denied" : "failed", "idle", signal).catch(() => {});
      throw new Error(denied ? "浏览器拒绝了设备权限。请检查站点权限后重试。" : "没有可用的设备或本节所需轨道。");
    }
    if (signal.aborted) throw signal.reason;
    await announce(batch, "ready", "idle", signal);
    return new Recording(batch, stream, options, release, change, signal);
  } catch (error) {
    stream?.getTracks().forEach(track => track.stop());
    release();
    throw error;
  }
}

class Recording {
  constructor(batch, stream, options, release, change, signal) {
    Object.assign(this, { batch, stream, options, release, change, signal });
    this.writes = Promise.resolve();
    this.heartbeat = 0;
    for (const track of this.stream.getTracks()) {
      track.addEventListener("ended", () => this.stop("TRACK_ENDED"));
    }
  }

  async sync(snapshot) {
    if (this.stopping) return;
    const session = snapshot.session;
    if (session.status !== "scheduled" && session.status !== "running") {
      this.stop();
      return;
    }
    this.deadline = Date.parse(session.scheduled_end_at);
    const clock = serverClock(snapshot.server_now);
    clearTimeout(this.timer);
    const timeLeft = this.deadline - clock() - deadlineMargin;
    if (timeLeft <= 0) {
      this.stop();
      return;
    }
    this.timer = setTimeout(() => this.stop(), timeLeft);
    if (session.status !== "running") return;
    if (!this.recorder) await this.start(session);
    else if (performance.now() - this.heartbeat >= 12000) {
      await announce(this.batch, "recording", "uploading", this.signal);
      this.heartbeat = performance.now();
    }
  }

  async start(session) {
    this.batch = { ...this.batch, phase: "starting" };
    await putBatch(this.batch);
    if (this.stopping) return;
    let permit;
    try { permit = await announce(this.batch, "recording", "idle", this.signal); }
    catch (error) {
      if (error.status >= 400 && error.status < 500) {
        this.batch = { ...this.batch, permitDenied: true };
        this.stop(error.details?.reason ?? "RECORDER_ERROR");
      }
      throw error;
    }
    this.heartbeat = performance.now();
    if (this.stopping) return;
    this.clock = serverClock(permit.server_now);
    this.origin = Date.parse(session.started_at);
    if (this.deadline - this.clock() <= deadlineMargin) {
      this.stop();
      return;
    }
    try {
      const recorder = new MediaRecorder(this.stream, this.options);
      this.recorder = recorder;
      recorder.addEventListener("dataavailable", event => this.collect(event.data));
      recorder.addEventListener("stop", () => this.finish(), { once: true });
      recorder.addEventListener("error", () => this.stop("RECORDER_ERROR"));
      this.batch = { ...this.batch, phase: "recording",
        lastEnd: Math.max(Date.parse(permit.group_status.recording_started_at), this.clock()) - this.origin };
      recorder.start(sliceMs);
      this.change();
    } catch (error) {
      this.recorder = undefined;
      this.stop("RECORDER_ERROR");
      throw error;
    }
  }

  collect(blob) {
    if (!blob.size || this.error === "STORAGE_WRITE_FAILED") return;
    const end = this.stopOffset ?? Math.floor(this.clock() - this.origin);
    if (end > this.deadline - this.origin) {
      this.stop("OUTSIDE_CAPTURE_WINDOW");
      return;
    }
    if (blob.size > maxBytes) {
      this.stop("RECORDER_ERROR");
      return;
    }
    const data = blob.type ? blob : new Blob([blob], { type: this.recorder.mimeType });
    this.writes = this.writes.then(async () => {
      if (this.error === "STORAGE_WRITE_FAILED") return;
      const start = Math.ceil(this.batch.lastEnd);
      if (end <= start) return;
      const sequence = this.batch.next;
      const next = { ...this.batch, next: sequence + 1, lastEnd: end };
      await putChunk(next, { batch: next.id, sequence, start, end, blob: data });
      this.batch = next;
      this.change();
    }).catch(() => { this.stop("STORAGE_WRITE_FAILED"); });
  }

  stop(error) {
    this.error ||= error;
    if (this.stopping) return;
    this.stopping = true;
    clearTimeout(this.timer);
    this.stopOffset = this.clock ? Math.floor(this.clock() - this.origin) : undefined;
    if (this.recorder && this.recorder.state !== "inactive") this.recorder.stop();
    else if (!this.recorder || this.batch.phase !== "recording") void this.finish();
    this.stream.getTracks().forEach(track => track.stop());
    this.change();
  }

  async finish() {
    if (this.finished) return;
    this.finished = true;
    try {
      await this.writes;
      this.batch = { ...this.batch, phase: "stopped", error: this.error };
      await putBatch(this.batch);
    } catch {
      this.error = "STORAGE_WRITE_FAILED";
    } finally {
      this.release();
      this.change(true, this.error);
    }
  }
}
