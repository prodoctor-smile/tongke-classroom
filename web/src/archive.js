import { api, path } from "./api.js";
import { importEditor, speakerEntry, transcriptEntry } from "./archive-editors.js";
import { archiveMedia } from "./archive-media.js";
import { groupPath, modes, states } from "./capture-api.js";
import { groups, listTasks, noClass, section } from "./learning.js";
import { button, choice, details, empty, field, form, h, input, list, note, reactTo, stack, stamp, tag, toolbar } from "./ui.js";

const pageSize = 30;

function groupArchive(ctx, session, group) {
  const scope = { session_id: session.id, group_id: group.group_id };
  const base = groupPath(session.id, group.group_id);
  const recording = h("div", { className: "stack" });
  const results = h("div", { className: "stack" });
  const speakers = h("div", { className: "stack" });
  const query = input("archive_query", { required: false, maxLength: 200 });
  const speaker = choice("archive_speaker_filter", [["", "所有说话人"]], "");
  speaker.required = false;
  const bookmarks = h("div", { className: "toolbar" });
  let controller;
  let playback;
  let filter = {};
  let offset = 0;
  let request = 0;

  async function refresh() {
    const version = ++request;
    try {
      const [page, links, candidates] = await Promise.all([
        api(path("/transcripts", { ...scope, ...filter, limit: pageSize, offset }), { signal: ctx.signal }),
        ctx.all("/transcripts/speaker-links/" + session.id + "/" + group.group_id),
        ctx.all("/transcripts/speaker-candidates/" + session.id + "/" + group.group_id),
      ]);
      if (ctx.signal.aborted || version !== request) return;
      speaker.replaceChildren(h("option", { value: "" }, "所有说话人"),
        ...links.map(item => h("option", { value: item.speaker_key }, item.speaker_key)));
      speaker.value = filter.speaker_key ?? "";
      speakers.replaceChildren(list(links, item => speakerEntry(ctx, scope, item, candidates, refresh), "请先保存带说话人标记的文字段。"));
      results.replaceChildren(toolbar(tag(page.archive_status === "not_imported" ? "尚未录入文字" : "已有课堂文字"),
        tag(page.media_available ? "有已保存媒体" : "未保存媒体", true), h("small", {}, "匹配 " + page.total + " 段")),
      list(page.items, entry => transcriptEntry(ctx, entry, offset => playback?.locate(offset), refresh),
        page.archive_status === "not_imported" ? "本组暂无已录入的文字。" : "没有符合筛选条件的文字。"));
      const pages = [
        offset > 0 ? button("上一页", () => { offset -= pageSize; refresh(); }) : null,
        page.offset + page.items.length < page.total ? button("下一页", () => { offset += pageSize; refresh(); }) : null,
      ].filter(Boolean);
      bookmarks.replaceChildren(...pages);
    } catch (error) {
      if (!ctx.signal.aborted && version === request) results.replaceChildren(note(error.message, true), button("重试读取文字", refresh));
    }
  }

  async function refreshMedia() {
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;
    try {
      const data = await api(path(base + "/segments", { limit: 100 }), { signal });
      const chunks = data.total > data.items.length ? await ctx.all(base + "/segments") : data.items;
      if (signal.aborted || ctx.signal.aborted) return;
      playback = archiveMedia(session, data.group_status, chunks, signal);
      recording.replaceChildren(playback.node);
    } catch (error) {
      if (!signal.aborted && !ctx.signal.aborted) {
        playback = undefined;
        recording.replaceChildren(note(error.message, true), button("重试读取媒体", async () => {
          await refreshMedia();
          await refresh();
        }));
      }
    }
  }

  ctx.signal.addEventListener("abort", () => controller?.abort(), { once: true });
  const reload = button("读取最新档案", async () => { await refreshMedia(); await refresh(); });
  const search = form([h("div", { className: "grid" }, field("检索文字", query), field("按说话人筛选", speaker))],
    async data => {
      filter = { q: String(data.get("archive_query")).trim(), speaker_key: data.get("archive_speaker_filter") || undefined };
      offset = 0;
      await refresh();
    }, "搜索文字");
  const history = details("关联说话人", speakers);
  const editor = details("录入文字", importEditor(ctx, scope, refresh));
  const exports = ["csv", "json"].map(format => h("a", {
    className: "btn", href: "/api/v1" + path("/transcripts/export", { ...scope, format }),
  }, "导出文字 " + format.toUpperCase()));
  return {
    node: stack(section("课堂录制", recording), section("文字检索与校对", toolbar(reload, exports),
      search, results, bookmarks, history, editor)),
    async load() { await refreshMedia(); await refresh(); },
  };
}

export async function archive(ctx) {
  if (!ctx.classroom) return noClass();
  const [sessions, groupRows, tasks] = await Promise.all([
    ctx.all("/sessions", { class_id: ctx.classroom.id }), groups(ctx), listTasks(ctx),
  ]);
  const labels = new Map(groupRows.map(item => [item.id, item.name]));
  const taskLabels = new Map(tasks.map(item => [item.id, item.title]));
  const own = sessions.filter(item => item.can_manage && item.started_at).reverse();
  const selected = own.find(item => item.id === ctx.session) ?? own[0];
  if (!selected) return section("课堂档案", empty("暂无由你创建并已开始的课堂。"), ctx.link("capture", "前往课堂采集"));
  const { session } = await api("/sessions/" + selected.id, { signal: ctx.signal });
  const classGroups = session.group_statuses;
  const selectedGroup = classGroups.find(item => item.group_id === ctx.group) ?? classGroups[0];
  const goto = (id, group) => { location.hash = ctx.href("archives", undefined, { session: id, group }); };
  const picker = choice("archive_session", own.map(item => [
    item.id, (taskLabels.get(item.task_id) ?? "未关联任务") + " · " + stamp(item.started_at),
  ]), selected.id);
  const selectGroup = choice("archive_group", classGroups.map(item => [
    item.group_id, labels.get(item.group_id) ?? "已分配小组",
  ]), selectedGroup?.group_id);
  const header = section("选择课堂与小组", h("div", { className: "grid" },
    field("档案课堂", reactTo(picker, id => goto(id))), field("档案小组", reactTo(selectGroup, id => goto(session.id, id)))),
    toolbar(tag(states[session.status]), tag(modes[session.mode], true),
      empty("课堂实际开始 " + stamp(session.started_at))));
  if (!selectedGroup) return stack(header, section("小组档案", empty("本节没有可查看的小组。")));
  const group = groupArchive(ctx, session, selectedGroup);
  await group.load();
  return stack(header, group.node);
}
