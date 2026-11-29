import { all, api } from "./api.js";
import { groupPath } from "./capture-api.js";
import { getBatch, getChunks, putBatch, removeBatch, removeChunk } from "./capture-store.js";

const mediaType = value => value.toLowerCase().split(";", 1)[0].trim();
const formatMatches = (chunk, item) => chunk.sequence === item.sequence && chunk.start === item.start_ms
  && chunk.end === item.end_ms && chunk.blob.size === item.size_bytes && mediaType(chunk.blob.type) === item.content_type;

export function announce(batch, device, upload, signal, final) {
  return api(groupPath(batch.session, batch.group) + "/status", { method: "PUT", signal, data: {
    device_status: device, upload_status: upload, recorder_id: batch.recorder,
    error_code: batch.error ?? null, ...(final == null ? {} : { final_sequence: final }),
  } });
}

async function upload(base, batch, chunk, signal) {
  const { segment } = await api(base + "/segments/" + chunk.sequence, {
    method: "PUT", raw: chunk.blob, signal, headers: {
      "Content-Type": chunk.blob.type, "X-Start-Ms": String(chunk.start), "X-End-Ms": String(chunk.end),
      "X-Recorder-Id": batch.recorder,
    },
  });
  return segment;
}

export async function transfer(batch, snapshot, signal, accepted) {
  const { session } = snapshot;
  const group = session.group_statuses.find(item => item.group_id === batch.group);
  if (!group) throw new Error("此会话没有本组的采集状态。");
  if (!group.recording_started_at) {
    if (batch.phase === "stopped") await removeBatch(batch.id);
    return;
  }

  const base = groupPath(batch.session, batch.group);
  accepted ??= new Map((await all(base + "/segments", {}, signal)).map(item => [item.sequence, item]));
  const stopped = batch.phase === "stopped";
  const end = session.ended_at ? Date.parse(session.ended_at) - Date.parse(session.started_at) : Infinity;
  const chunks = await getChunks(batch.id);
  const cutoff = chunks.find(chunk => !accepted.has(chunk.sequence) && chunk.end > end)?.sequence ?? Infinity;
  const suffix = cutoff !== Infinity;
  const final = group.final_sequence ?? (Math.min(batch.next, cutoff) - 1);
  const error = suffix ? "OUTSIDE_CAPTURE_WINDOW" : batch.error ?? (final < 0 ? "NO_MEDIA" : null);

  if (stopped && group.final_sequence == null) {
    await announce({ ...batch, error }, error && final < 0 ? "failed" : "stopped",
      final >= 0 ? "uploading" : "failed", signal, final >= 0 ? final : null);
  }
  for (const chunk of chunks) {
    if (chunk.sequence >= cutoff && !accepted.has(chunk.sequence)) continue;
    const saved = accepted.get(chunk.sequence) ?? await upload(base, batch, chunk, signal);
    if (!formatMatches(chunk, saved)) throw new Error("服务器分片回执与本机数据不一致。");
    accepted.set(saved.sequence, saved);
    await removeChunk(batch.id, chunk.sequence);
  }
  if (stopped && accepted.size === final + 1) {
    if (suffix) await putBatch({ ...batch, error, finalized: true });
    else await removeBatch(batch.id);
  }
  return accepted;
}

export async function restore(batch, snapshot, signal) {
  // Re-read after locking: another tab may have finished since the batch list was read.
  const latest = await getBatch(batch.id);
  if (!latest || latest.finalized) return;
  batch = latest;
  if (batch.phase === "recording" || batch.phase === "starting") {
    batch = { ...batch, phase: "stopped", error: "RECORDING_INTERRUPTED" };
    await putBatch(batch);
  }
  if (batch.phase === "stopped" && batch.permitDenied) {
    await removeBatch(batch.id);
  } else if (batch.phase === "stopped") {
    try { await transfer(batch, snapshot, signal); }
    catch (error) {
      if (error.details?.reason !== "SUPPLEMENT_CLOSED") throw error;
      await putBatch({ ...batch, error: "SUPPLEMENT_EXPIRED", finalized: true });
    }
  } else if (snapshot.session.status !== "running" && snapshot.session.status !== "scheduled") await removeBatch(batch.id);
}
