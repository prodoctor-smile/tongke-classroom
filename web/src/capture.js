import { api } from "./api.js";
import { devices, errors, modes, remaining, serverClock, states, uploads } from "./capture-api.js";
import { draft } from "./drafts.js";
import { groups, listTasks, noClass, section, track } from "./learning.js";
import { button, checks, choice, empty, field, form, h, input, localStamp, note, pair, reactTo, stack, stamp, tag, toolbar, utc, values } from "./ui.js";

export { classroomNotice } from "./student-capture.js";

function scheduleForm(ctx, tasks, classGroups) {
  const stored = draft(ctx.user.id, "classroom-schedule", ctx.classroom.id);
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const initial = stored.load() ?? {
    task: "", mode: "audio", groups: [], auto: false,
    start: localStamp(Date.now() + 5 * 60000), end: localStamp(Date.now() + 45 * 60000),
  };
  const task = choice("lesson_task", [["", "不关联项目"], ...tasks.map(pair)], initial.task);
  task.required = false;
  const groupOptions = h("div", {});
  const drawGroups = selected => {
    const allowed = tasks.find(item => item.id === task.value)?.group_ids;
    const options = classGroups.filter(item => !allowed?.length || allowed.includes(item.id));
    groupOptions.replaceChildren(...(options.length ? [checks("参与小组（未选时使用所有适用小组）", "lesson_groups", options.map(pair), selected)] : []));
  };
  drawGroups(initial.groups);
  const editor = form([
    field("关联任务（选填）", task),
    field("采集方式", choice("lesson_mode", [["audio", modes.audio], ["audiovisual", modes.audiovisual]], initial.mode)),
    h("div", { className: "grid" },
      field("上课时间", input("lesson_start", { type: "datetime-local", step: 1, value: initial.start })),
      field("下课时间", input("lesson_end", { type: "datetime-local", step: 1, value: initial.end }))),
    h("label", {}, input("lesson_auto", { type: "checkbox", required: false, checked: initial.auto }), " 到上课时间自动开始"),
    groupOptions,
    empty("排课时区 " + timezone + "。学生点击授权后，设备才可录制。实时视频预览暂不可用。"),
  ], async data => {
    const { session } = await api("/sessions", { method: "POST", data: {
      class_id: ctx.classroom.id, task_id: data.get("lesson_task") || null,
      scheduled_start_at: utc(data.get("lesson_start")), scheduled_end_at: utc(data.get("lesson_end")),
      time_zone: timezone, mode: data.get("lesson_mode"), group_ids: data.getAll("lesson_groups"), auto_start: data.has("lesson_auto"),
    } });
    stored.clear();
    if (!ctx.signal.aborted) location.hash = ctx.href("capture", undefined, { session: session.id });
  }, "保存课堂安排");
  task.addEventListener("change", () => drawGroups(values(editor).getAll("lesson_groups")));
  return track(editor, () => {
    const data = values(editor);
    stored.save({ task: task.value, mode: data.get("lesson_mode"), groups: data.getAll("lesson_groups"),
      start: data.get("lesson_start"), end: data.get("lesson_end"), auto: data.has("lesson_auto") });
  });
}

function sessionMonitor(ctx, initial, labels) {
  const controls = h("div", {});
  const groupTable = h("div", {});
  const summary = h("div", { className: "stack" });
  const messages = h("div", {});
  const timerText = h("small", { "aria-hidden": "true" });
  let snapshot = initial;
  let clock = serverClock(snapshot.server_now);
  let lastControls;
  let lastGroups;
  let request;
  let poll;
  const tick = () => {
    const session = snapshot.session;
    timerText.textContent = ["scheduled", "running"].includes(session.status) ? remaining(session, clock) : "";
  };
  const action = (key, label, confirm) => form([], async () => {
    if (confirm && !window.confirm(confirm)) return;
    const response = await api("/sessions/" + snapshot.session.id + "/" + key, { method: "POST" });
    if (!ctx.signal.aborted) apply(response);
  }, label);

  function apply(next) {
    snapshot = next;
    clock = serverClock(next.server_now);
    const session = next.session;
    const phase = session.status;
    if (lastControls !== phase) {
      lastControls = phase;
      summary.replaceChildren(stack(toolbar(tag(states[phase] ?? phase), tag(modes[session.mode] ?? session.mode, true),
          session.auto_start && tag("预约自动开始", true)),
        empty("预约 " + stamp(session.scheduled_start_at) + " 至 " + stamp(session.scheduled_end_at) + " · " + session.time_zone),
        session.started_at && empty("实际开始 " + stamp(session.started_at)),
        session.ended_at && empty("实际结束 " + stamp(session.ended_at)),
        session.mode === "preview" && note("实时视频预览暂不可用。"),
        session.can_manage ? null : empty("本节由同班其他教师创建。")));
      controls.replaceChildren(toolbar(
        session.can_manage && phase === "scheduled" && action("start", "开始课堂"),
        session.can_manage && phase === "scheduled" && action("cancel", "取消预约", "确认取消这条课堂安排？"),
        session.can_manage && phase === "running" && action("end", "提前结束课堂", "确认现在结束课堂采集？"),
        session.can_manage && session.started_at && ctx.link("archives", "打开本节文字档案", undefined, { session: session.id }),
      ));
    }
    const signature = JSON.stringify(session.group_statuses);
    if (lastGroups !== signature) {
      lastGroups = signature;
      const columns = ["小组", "设备", "上传", "已收分片", "缺片", "最近联系"];
      groupTable.replaceChildren(h("div", { className: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, columns.map(text => h("th", { scope: "col" }, text)))),
        h("tbody", {}, session.group_statuses.map(group => h("tr", {},
          h("th", { scope: "row" }, labels.get(group.group_id) ?? "已分配小组"),
          h("td", {}, devices[group.device_status], group.error_code && h("small", {}, " · " + (errors[group.error_code] ?? group.error_code))),
          h("td", {}, uploads[group.upload_status]), h("td", {}, String(group.received_count)),
          h("td", {}, group.missing_count == null ? "—" : String(group.missing_count)),
          h("td", {}, stamp(group.updated_at), group.connection_stale && h("small", {}, " · 联系超时"))))))));
    }
    tick();
  }

  async function refresh() {
    if (ctx.signal.aborted || request) return;
    clearTimeout(poll);
    request = true;
    const previous = snapshot;
    try {
      const next = await api("/sessions/" + snapshot.session.id, { signal: ctx.signal });
      if (!ctx.signal.aborted && snapshot === previous) apply(next);
      if (!ctx.signal.aborted) messages.replaceChildren();
    } catch (error) {
      if (!ctx.signal.aborted) messages.replaceChildren(note(error.message, true));
    } finally {
      request = false;
      if (!ctx.signal.aborted) poll = setTimeout(refresh, 4000);
    }
  }

  apply(initial);
  poll = setTimeout(refresh, 4000);
  const ticker = setInterval(tick, 1000);
  ctx.signal.addEventListener("abort", () => { clearTimeout(poll); clearInterval(ticker); }, { once: true });
  return stack(summary, toolbar(timerText, button("刷新课堂状态", refresh)), messages, controls, groupTable);
}

export async function capture(ctx) {
  if (!ctx.classroom) return noClass();
  const [allTasks, classGroups, sessions] = await Promise.all([
    listTasks(ctx), groups(ctx), ctx.all("/sessions", { class_id: ctx.classroom.id }),
  ]);
  const tasks = allTasks.filter(task => task.status === "published" && task.author_id === ctx.user.id);
  const taskNames = new Map(allTasks.map(task => [task.id, task.title]));
  const groupNames = new Map(classGroups.map(group => pair(group)));
  const ordered = [...sessions].reverse();
  const selected = ordered.find(item => item.id === ctx.session) ?? ordered.find(item => item.status === "running") ?? ordered[0];
  const picker = selected && field("课堂会话", reactTo(choice("classroom_session", ordered.map(item => [
    item.id, (taskNames.get(item.task_id) ?? "未关联任务") + " · " + stamp(item.scheduled_start_at),
  ]), selected.id), id => { location.hash = ctx.href("capture", undefined, { session: id }); }));
  const initial = selected && await api("/sessions/" + selected.id, { signal: ctx.signal });
  return stack(section("安排课堂", classGroups.length ? scheduleForm(ctx, tasks, classGroups) : empty("先在班级中创建小组。")),
    section("课堂控制与小组状态", picker, initial ? sessionMonitor(ctx, initial, groupNames) :
      toolbar(empty("暂无课堂安排。"), button("刷新课堂列表", ctx.reload))));
}
