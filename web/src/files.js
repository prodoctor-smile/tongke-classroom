import { api, makeKey, path } from "./api.js";
import { button, bytes, field, h, input, list, stack, toolbar } from "./ui.js";

const shelves = new Map();
const resource = id => "/files/" + encodeURIComponent(id);
const url = id => "/api/v1" + resource(id) + "/content";

function links(file) {
  return toolbar(h("strong", {}, file.name), file.size_bytes !== undefined && h("small", {}, bytes(file.size_bytes)),
    h("a", { href: url(file.id), target: "_blank", rel: "noopener" }, "在线浏览"),
    h("a", { href: url(file.id) + "?download=1" }, "下载"));
}

async function metadata(ids, signal) {
  return Promise.all(ids.map(async id => {
    try { return (await api(resource(id), { signal })).file; }
    catch { return { id, name: "附件暂不可用" }; }
  }));
}

export async function fileLinks(ctx, ids) {
  const entries = await metadata(ids, ctx.signal);
  return ids.length ? list(entries, links, "") : null;
}

function closeShelf(key, state) {
  state.abort.abort();
  state.listeners.clear();
  if (shelves.get(key) === state) shelves.delete(key);
}

export function clearFileShelves(owner) {
  for (const [key, state] of shelves) {
    if (!owner || state.owner === owner) closeShelf(key, state);
  }
}

export async function fileShelf(ctx, purpose, stored, initial) {
  const key = stored.key;
  let state = shelves.get(key);
  if (!state) {
    const abort = new AbortController();
    state = { owner: ctx.user.id, abort, attached: [], queued: [], listeners: new Set() };
    state.loading = metadata(initial.files, abort.signal).then(entries => { state.attached = entries; });
    shelves.set(key, state);
  }
  await state.loading;

  const output = h("div", { className: "stack" });
  const pick = input("attachments", { type: "file", required: false, multiple: true });
  const getIds = () => state.attached.map(file => file.id);
  const notice = h("small", { role: "status" });
  function refresh() {
    for (const draw of state.listeners) draw();
  }
  function saveFiles() {
    if (!state.abort.signal.aborted) stored.save({ ...(stored.load() ?? initial), files: getIds() });
  }
  function draw() {
    output.replaceChildren(list([...state.attached, ...state.queued], entry => {
      if (entry.id) return toolbar(links(entry), button("移除附件", () => {
        state.attached = state.attached.filter(file => file !== entry);
        if (state.lastUploaded === entry.name) state.lastUploaded = undefined;
        saveFiles();
        refresh();
      }));
      return toolbar(h("strong", {}, entry.file.name), h("small", {}, bytes(entry.file.size)),
        h("span", { className: entry.error ? "error" : "muted", role: "status" },
          entry.busy ? "上传中…" : entry.error || "等待上传"),
        !entry.busy && button(entry.error ? "重试上传" : "上传", () => send(entry)),
        !entry.busy && button("移除待上传文件", () => {
          state.queued = state.queued.filter(file => file !== entry);
          refresh();
        }));
    }, "尚未添加附件。"));
    notice.textContent = state.lastUploaded ? state.lastUploaded + " 已上传。" : "";
  }
  async function send(entry) {
    if (entry.busy) return;
    entry.busy = true;
    entry.error = "";
    refresh();
    try {
      const { file } = await api(path("/files", { class_id: ctx.classroom.id, purpose }), {
        method: "POST", raw: entry.file, signal: state.abort.signal, headers: {
          "Content-Type": entry.file.type || "application/octet-stream",
          "X-File-Name": encodeURIComponent(entry.file.name),
          "Idempotency-Key": entry.key,
        },
      });
      state.attached.push(file);
      state.queued = state.queued.filter(item => item !== entry);
      state.lastUploaded = file.name;
      saveFiles();
    } catch (error) {
      if (error.name !== "AbortError") entry.error = error.message;
    } finally { entry.busy = false; refresh(); }
  }
  pick.addEventListener("change", () => {
    state.queued.push(...[...pick.files].map(file => ({ file, key: makeKey(), busy: false, error: "" })));
    pick.value = "";
    refresh();
  });
  if (!ctx.signal.aborted) {
    state.listeners.add(draw);
    ctx.signal.addEventListener("abort", () => state.listeners.delete(draw), { once: true });
  }
  draw();
  return {
    node: stack(field("添加附件", pick), h("small", {}, "请先上传所选文件。刷新后保留已上传的附件，待上传文件需重新选择。"),
      output, notice),
    ids: getIds,
    ready() {
      if (state.queued.length) throw new Error("请完成或移除所有待上传文件。");
      return getIds();
    },
    discard() { closeShelf(key, state); },
  };
}
