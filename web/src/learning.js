import { api } from "./api.js";
import { button, choice, empty, field, h, pair, panel, reactTo, stack, stamp, tag, toolbar } from "./ui.js";

export const stages = [
  ["design", "方案设计"], ["implementation", "制作实施"], ["iteration", "测试改进"], ["presentation", "成果展示"],
];
export const stageName = stage => stages.find(([id]) => id === stage)?.[1] ?? stage;
export const section = (title, ...content) => panel(h("h2", {}, title), content);
export const noClass = () => panel(empty("暂无可用班级。"));
export const listTasks = ctx => ctx.all("/tasks", { class_id: ctx.classroom.id });
export const groups = ctx => ctx.all("/classes/" + ctx.classroom.id + "/groups");
export const students = ctx => ctx.all("/classes/" + ctx.classroom.id + "/students");
export const send = (resource, method, data, headers) => api(resource, { method, data, headers });

export function selectTask(ctx, view, tasks) {
  const selected = tasks.find(item => item.id === ctx.task) ?? tasks[0];
  const picker = tasks.length ? field("项目任务", reactTo(choice("task", tasks.map(pair), selected.id), taskId => {
    location.hash = ctx.href(view, taskId);
  })) : null;
  return { selected, picker };
}

export function rubric(task) {
  return h("div", { className: "note stack" }, h("strong", {}, "评分标准"),
    toolbar(task.rubric.dimensions.map(item => tag(item.name + " · " + item.max_score + " 分"))));
}

export function publish(text, confirmation, action) {
  const status = h("small", { role: "status" });
  return toolbar(button(text, async event => {
    if (!window.confirm(confirmation)) return;
    const target = event.currentTarget;
    target.disabled = true;
    status.textContent = "正在发布…";
    status.className = "muted";
    try { await action(); status.textContent = "已发布。"; }
    catch (error) {
      status.className = "error";
      status.textContent = error.message;
    } finally { target.disabled = false; }
  }, true), status);
}

export function track(form, save) {
  form.addEventListener("input", save);
  form.addEventListener("change", save);
  return form;
}

export async function submissionVersions(ctx, id) {
  const { versions } = await api("/submissions/" + id, { signal: ctx.signal });
  return versions.map((version, index) => ({ ...version, number: index + 1 })).reverse();
}

export function versionLabel(version) {
  return "第 " + version.number + " 版 · " + stageName(version.stage) + " · " + stamp(version.created_at);
}

export function contributionContent(entry) {
  return stack(toolbar(tag(stageName(entry.stage)), tag(entry.confirmed ? "教师已确认" : "待教师确认", !entry.confirmed),
    h("small", {}, "发生于 " + stamp(entry.occurred_at))), h("p", { className: "prose" }, entry.text));
}
