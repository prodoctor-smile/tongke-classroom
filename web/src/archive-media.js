import { groupPath } from "./capture-api.js";
import { button, empty, h, list, stack, toolbar } from "./ui.js";

export function offsetLabel(value) {
  const seconds = Math.floor(value / 1000);
  const ms = value % 1000;
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") + "." + String(ms).padStart(3, "0");
}

function offsetFor(chunks, offset) {
  const first = chunks[0].start_ms;
  let end = first;
  for (const chunk of chunks) {
    if (chunk.start_ms !== end) break;
    if (offset >= chunk.start_ms && offset < chunk.end_ms) return (offset - first) / 1000;
    end = chunk.end_ms;
  }
  return null;
}

export function archiveMedia(session, group, chunks, signal) {
  const complete = group.upload_status === "complete" && chunks.length && chunks.length === group.final_sequence + 1;
  if (!complete) {
    const files = list(chunks, item => toolbar(offsetLabel(item.start_ms) + " – " + offsetLabel(item.end_ms),
      h("a", { href: "/api/v1/files/" + item.file_id + "/content?download=1" }, "下载原始分片")), "");
    return {
      node: stack(empty(chunks.length ? "录制有缺片或末片尚未确认，暂不能完整回放。" : "本组尚无已保存的媒体。"),
        chunks.length ? h("details", {}, h("summary", {}, "已保存的原始分片"), files) : null),
      locate: () => null,
    };
  }

  const url = "/api/v1" + groupPath(session.id, group.group_id) + "/recording";
  const media = h(session.mode === "audiovisual" ? "video" : "audio", { controls: true, preload: "none" });
  const message = h("p", { role: "status" });
  let seek;
  let wait;
  function applyOffset() {
    if (seek == null || media.readyState < 1) return;
    if (Number.isFinite(media.duration) && seek >= media.duration) {
      message.textContent = "此段超出浏览器可定位的播放范围。";
      seek = undefined;
      clearTimeout(wait);
      return;
    }
    if (media.seekable.length && ![...Array(media.seekable.length).keys()].some(index =>
      seek >= media.seekable.start(index) && seek <= media.seekable.end(index))) return;
    try {
      media.currentTime = seek;
      seek = undefined;
      clearTimeout(wait);
    } catch {
      message.textContent = "当前浏览器无法按此时间点定位。";
    }
  }
  for (const event of ["loadedmetadata", "canplay", "progress"]) media.addEventListener(event, applyOffset);
  media.addEventListener("error", () => { message.textContent = "浏览器无法播放此录制，可下载媒体后查看。"; });
  function play(offset) {
    seek = offset;
    message.textContent = offset == null ? "正在打开本组录制。" : "正在定位对应录制片段。";
    clearTimeout(wait);
    if (seek != null) wait = setTimeout(() => {
      seek = undefined;
      message.textContent = "浏览器暂时无法定位此段，可尝试直接播放或下载。";
    }, 5000);
    if (!media.getAttribute("src")) media.src = url;
    applyOffset();
    media.play().then(() => {
      if (seek == null) message.textContent = "";
    }).catch(() => {
      if (!signal.aborted) message.textContent = "无法开始播放。可以使用播放器控件重试。";
    });
  }
  media.addEventListener("seeked", () => { if (seek == null) message.textContent = ""; });
  signal.addEventListener("abort", () => {
    clearTimeout(wait);
    media.pause();
    media.removeAttribute("src");
    media.load();
  }, { once: true });
  return {
    node: stack(toolbar(button("播放本组录制", () => play()),
      h("a", { className: "btn", href: url + "?download=1" }, "下载本组录制")), media, message),
    locate(offset) {
      const position = offsetFor(chunks, offset);
      return position == null ? null : () => play(position);
    },
  };
}
