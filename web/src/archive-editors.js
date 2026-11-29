import { api, makeKey } from "./api.js";
import { offsetLabel } from "./archive-media.js";
import { draft } from "./drafts.js";
import { track } from "./learning.js";
import { area, button, choice, details, empty, field, form, h, input, list, note, pair, paragraph, stack, stamp, tag, toolbar, values } from "./ui.js";

const offsetFields = (start, end) => h("div", { className: "grid" },
  field("开始时间（毫秒）", input("start_ms", { type: "number", min: 0, step: 1, max: 86400000, value: start })),
  field("结束时间（毫秒）", input("end_ms", { type: "number", min: 1, step: 1, max: 86400000, value: end })));
const offsets = data => ({ start_ms: Number(data.get("start_ms")), end_ms: Number(data.get("end_ms")) });

function history(ctx, url, render) {
  const content = h("div");
  let loading = false;
  async function load() {
    if (loading) return;
    loading = true;
    content.replaceChildren(empty("正在读取修订历史…"));
    try {
      const records = await ctx.all(url);
      if (!ctx.signal.aborted) content.replaceChildren(list(records, item => stack(
        toolbar(tag("修订 " + item.revision, true), h("small", {}, stamp(item.changed_at) + " · 操作者 " + item.changed_by)),
        render(item)), "暂无修订记录。"));
    } catch (error) {
      if (!ctx.signal.aborted) content.replaceChildren(note(error.message, true), button("重试历史", load));
    } finally { loading = false; }
  }
  const node = details("修订历史", content);
  node.addEventListener("toggle", () => { if (node.open) load(); });
  return node;
}

export function importEditor(ctx, scope, refresh) {
  const local = draft(ctx.user.id, "transcript-import", scope.session_id, scope.group_id);
  const replay = draft(ctx.user.id, "transcript-import-replay", scope.session_id, scope.group_id);
  const initial = local.load() ?? { source: "manual", speaker_key: "", start_ms: "", end_ms: "", text: "" };
  const editor = form([
    field("文字来源", choice("archive_source", [["manual", "人工录入"], ["sample", "示例素材"]], initial.source)),
    field("说话人标记", input("archive_speaker", { maxLength: 80, value: initial.speaker_key })),
    offsetFields(initial.start_ms, initial.end_ms),
    field("课堂文字", area("archive_text", initial.text, { maxLength: 8000 })),
  ], async data => {
    const payload = { ...scope, source: data.get("archive_source"), segments: [{
      speaker_key: String(data.get("archive_speaker")).trim(), ...offsets(data), text: data.get("archive_text"),
    }] };
    const serialized = JSON.stringify(payload);
    const prior = replay.load();
    const key = serialized === prior?.serialized ? prior.key : makeKey();
    replay.save({ serialized, key });
    await api("/transcripts/import", { method: "POST", data: payload, headers: { "Idempotency-Key": key } });
    replay.clear();
    local.clear();
    editor.reset();
    editor.elements.archive_source.value = "manual";
    editor.elements.archive_speaker.value = "";
    editor.elements.start_ms.value = "";
    editor.elements.end_ms.value = "";
    editor.elements.archive_text.value = "";
    await refresh();
    return "文字段已保存。";
  }, "保存文字段");
  return track(editor, () => {
    const data = values(editor);
    local.save({ source: data.get("archive_source"), speaker_key: data.get("archive_speaker"),
      start_ms: data.get("start_ms"), end_ms: data.get("end_ms"), text: data.get("archive_text") });
  });
}

function rebaseNotice(expected, revision, label, adopt) {
  return expected === revision ? null : stack(
    note("服务器上的" + label + "已更新。请核对最新内容后选择是否沿用本机草稿。", true),
    toolbar(button("按最新修订继续编辑", adopt)));
}

function revisionEditor(ctx, entry, refresh) {
  const local = draft(ctx.user.id, "transcript-edit", entry.id);
  const initial = local.load() ?? entry;
  let revision = initial.revision;
  const warning = h("div");
  const sync = () => {
    const data = values(editor);
    local.save({ revision, start_ms: data.get("start_ms"), end_ms: data.get("end_ms"), text: data.get("text") });
  };
  const editor = form([
    warning, offsetFields(initial.start_ms, initial.end_ms),
    field("校对文字", area("text", initial.text, { maxLength: 8000 })),
  ], async data => {
    if (revision !== entry.revision) throw new Error("请先核对并选择最新修订。");
    await api("/transcripts/" + entry.id, { method: "PATCH", data: { revision, ...offsets(data), text: data.get("text") } });
    local.clear();
    await refresh();
  }, "保存校对");
  const rebase = rebaseNotice(revision, entry.revision, "文字", () => {
    revision = entry.revision;
    sync();
    warning.replaceChildren();
  });
  if (rebase) warning.append(rebase);
  return track(editor, sync);
}

export function transcriptEntry(ctx, entry, locate, refresh) {
  const play = locate(entry.start_ms);
  const revisions = history(ctx, "/transcripts/" + entry.id + "/history", item => stack(
    item.previous && paragraph("原文字 " + item.previous.text),
    paragraph("保存文字 " + item.current.text),
    empty("保存起止 " + offsetLabel(item.current.start_ms) + " – " + offsetLabel(item.current.end_ms))));
  return stack(toolbar(tag(entry.source === "sample" ? "示例素材" : "人工录入"),
    tag(entry.speaker_display_name ?? (entry.speaker_key + "（待关联）"), !entry.speaker_display_name),
    h("small", {}, offsetLabel(entry.start_ms) + " – " + offsetLabel(entry.end_ms) + " · 修订 " + entry.revision)),
    paragraph(entry.text), play ? toolbar(button("从此段播放", play)) : empty("此段暂不可定位回放。"),
    details("校对此段", revisionEditor(ctx, entry, refresh)), revisions);
}

export function speakerEntry(ctx, scope, entry, candidates, refresh) {
  const url = "/transcripts/speaker-links/" + scope.session_id + "/" + scope.group_id + "/" + encodeURIComponent(entry.speaker_key);
  const local = draft(ctx.user.id, "speaker-link", scope.session_id, scope.group_id, entry.speaker_key);
  const initial = local.load() ?? entry;
  let revision = initial.revision;
  const names = new Map(candidates.map(pair));
  const describe = id => names.get(id) ?? "未关联";
  const picker = choice("speaker_student", [["", "待关联"], ...candidates.map(pair)], initial.student_id ?? "");
  picker.required = false;
  const warning = h("div");
  const sync = () => local.save({ revision, student_id: picker.value || null });
  const editor = form([warning, field("关联本节本组学生", picker)], async data => {
    if (revision !== entry.revision) throw new Error("请先核对并选择最新修订。");
    await api(url, { method: "PUT", data: { student_id: data.get("speaker_student") || null, revision } });
    local.clear();
    await refresh();
  }, "保存说话人关联");
  const rebase = rebaseNotice(revision, entry.revision, "关联", () => {
    revision = entry.revision;
    sync();
    warning.replaceChildren();
  });
  if (rebase) warning.append(rebase);
  return details(entry.speaker_key + " · " + describe(entry.student_id), track(editor, sync),
    history(ctx, url + "/history", item => paragraph(describe(item.previous_student_id) + " → " + describe(item.student_id))));
}
