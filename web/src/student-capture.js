import { all, api } from "./api.js";
import { button, h, stamp, toolbar } from "./ui.js";
import { devices, errors, modes, remaining, serverClock, states, uploads } from "./capture-api.js";
import { countChunks, getBatches, lockName } from "./capture-store.js";
import { restore, transfer } from "./capture-transfer.js";
import { authorizeDevice } from "./recorder.js";

const snapshotFor = (id, signal) => api("/sessions/" + id, { signal });
const live = session => ["scheduled", "running"].includes(session?.status);

export function classroomNotice(target, classroom, user) {
  const lifetime = new AbortController();
  const { signal } = lifetime;
  const state = h("strong", { role: "status" });
  const detail = h("p");
  const clock = h("small", { "aria-hidden": "true" });
  const problem = h("p", { className: "error", role: "status", hidden: true });
  const queue = h("p", { role: "status", hidden: true });
  const retry = button("重试课堂状态与补传", () => schedule(0));
  const grant = button("授权本组采集设备", prepare, true);
  const stop = button("停止本机采集", () => {
    if (window.confirm("停止后将释放本机设备并补传此前的录制。本节本组只能录制一次，确认停止？")) active?.stop();
  });
  target.append(h("section", { className: "notice stack" }, toolbar(state, clock), detail,
    toolbar(grant, stop, retry), queue, problem));

  let active;
  let snapshot;
  let now;
  let polling = false;
  let queuedRefresh = false;
  let timer;
  let grantPending = false;
  let syncError = "";
  let deviceError = "";
  let pending = [];
  let unsupported = false;

  function setText(node, value) {
    if (node.textContent !== value) node.textContent = value;
  }
  function tick() {
    const session = snapshot?.session;
    setText(clock, live(session) && now ? remaining(session, now) : "");
  }
  function paint() {
    if (signal.aborted) return;
    const session = snapshot?.session;
    const status = session?.group_statuses?.find(item => item.group_id === classroom.group_id);
    const preview = session?.mode === "preview" || session?.recording_supported === false;
    const visible = Boolean(session || pending.length || syncError || deviceError);
    target.hidden = !visible;
    grant.hidden = !live(session) || preview || Boolean(active) || Boolean(status?.recording_started_at);
    grant.disabled = grantPending;
    stop.hidden = !active || active.stopping;
    retry.hidden = !pending.some(item => !item.record.finalized) && !syncError && !deviceError;
    setText(state, session ? states[session.status] ?? "课堂状态已更新" : "课堂采集");
    const activity = active && !active.stopping ? (active.recorder ? "本机正在录制" : "本机设备已授权，等待课堂开始")
      : active?.stopping ? "本机已停止采集，正在保存末片" : null;
    const facts = [modes[session?.mode], session?.status === "scheduled" && "上课 " + stamp(session.scheduled_start_at),
      activity || devices[status?.device_status], uploads[status?.upload_status],
      preview && "实时视频预览暂不可用", status?.error_code && (errors[status.error_code] ?? status.error_code)].filter(Boolean);
    setText(detail, facts.join(" · ") || "本组当前没有采集会话。");
    const error = [deviceError, syncError].filter(Boolean).join(" ");
    problem.hidden = !error;
    setText(problem, error);
    queue.hidden = !pending.length;
    setText(queue, pending.map(item => item.record.finalized
      ? (errors[item.record.error] ?? "分片无法补传") + "。本机保留 " + item.count + " 片。" 
      : "本机待补传 " + item.count + " 片" + (item.count ? "。重开此账号后也能继续补传。" : "。")).join(" "));
    tick();
  }

  function schedule(delay) {
    if (signal.aborted) return;
    clearTimeout(timer);
    if (polling) queuedRefresh = true;
    else timer = setTimeout(refresh, delay);
  }

  async function prepare() {
    if (!live(snapshot?.session) || grantPending || active) return;
    grantPending = true;
    deviceError = "";
    paint();
    try {
      active = await authorizeDevice(user.id, classroom, snapshot.session, (done, error) => {
        if (done) active = undefined;
        if (error) deviceError = errors[error] ?? error;
        paint();
        schedule(0);
      }, signal);
      if (signal.aborted) active.stop("RECORDING_INTERRUPTED");
    } catch (error) {
      if (!signal.aborted) deviceError = error.message;
    } finally {
      grantPending = false;
      paint();
      schedule(0);
    }
  }

  async function readQueue() {
    const records = (await getBatches(user.id)).filter(item => item.classId === classroom.id && item.group === classroom.group_id);
    pending = await Promise.all(records.filter(item => item.phase !== "ready").map(async record =>
      ({ record, count: await countChunks(record.id) })));
    return records;
  }

  async function refresh() {
    if (signal.aborted || polling) return;
    polling = true;
    try {
      let id = active?.batch.session;
      if (!id) {
        const records = (await all("/sessions", { class_id: classroom.id }, signal)).reverse();
        id = (records.find(item => item.status === "running") ?? records.find(item => item.status === "scheduled") ?? records[0])?.id;
      }
      snapshot = id ? await snapshotFor(id, signal) : undefined;
      unsupported = false;
      now = snapshot && serverClock(snapshot.server_now);
      syncError = "";
      if (active && snapshot) {
        const recorder = active;
        await recorder.sync(snapshot);
        if (recorder.recorder && !recorder.stopping && active === recorder) {
          recorder.accepted = await transfer(recorder.batch, snapshot, signal, recorder.accepted);
        }
      }
      if (navigator.locks && !grantPending) {
        for (const batch of await readQueue()) {
          if (batch.id === active?.batch.id || batch.finalized) continue;
          await navigator.locks.request(lockName(batch.id), { ifAvailable: true }, async lock => {
            if (!lock || signal.aborted) return;
            const fresh = snapshot?.session.id === batch.session ? snapshot : await snapshotFor(batch.session, signal);
            await restore(batch, fresh, signal);
          });
        }
      }
    } catch (error) {
      if (!signal.aborted) {
        if (active) {
          active.accepted = undefined;
          if (error.status === 403 || error.status === 404) active.stop("RECORDING_INTERRUPTED");
        }
        unsupported = error.status === 404 && !snapshot;
        syncError = unsupported ? "课堂采集服务未启用。" : error.message;
      }
    } finally {
      try { if (!signal.aborted) await readQueue(); } catch {
        if (!signal.aborted) deviceError ||= errors.STORAGE_UNAVAILABLE;
      }
      polling = false;
      paint();
      if (!signal.aborted && (!unsupported || queuedRefresh)) {
        const delay = queuedRefresh ? 150 : 2500;
        queuedRefresh = false;
        schedule(delay);
      }
    }
  }

  const resync = () => {
    if (active) active.accepted = undefined;
    unsupported = false;
    schedule(0);
  };
  const onVisible = () => { if (!document.hidden) resync(); };
  const onHide = () => active?.stop("RECORDING_INTERRUPTED");
  const ticker = setInterval(tick, 1000);
  window.addEventListener("online", resync);
  window.addEventListener("pagehide", onHide);
  document.addEventListener("visibilitychange", onVisible);
  schedule(0);
  return { dispose() {
    lifetime.abort();
    onHide();
    clearTimeout(timer);
    clearInterval(ticker);
    window.removeEventListener("online", resync);
    window.removeEventListener("pagehide", onHide);
    document.removeEventListener("visibilitychange", onVisible);
  } };
}
