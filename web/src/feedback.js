import { draft } from "./drafts.js";
import { noClass, section, send, students, track } from "./learning.js";
import { area, checks, choice, details, empty, field, form, h, list, pair, paragraph, stack, stamp, tag, toolbar, values } from "./ui.js";

function sharingPicker(recipients, initial = {}) {
  const mode = choice("sharing", [["private", "仅自己可见"], ["selected_teachers", "分享给指定教师"]], initial.sharing ?? "private");
  const names = h("div", { hidden: mode.value !== "selected_teachers" },
    checks("接收教师", "recipient_teacher_ids", recipients.map(pair), initial.recipient_teacher_ids ?? []) ||
      empty("目前没有可选的接收教师。"));
  mode.addEventListener("change", () => { names.hidden = mode.value !== "selected_teachers"; });
  return stack(field("可见范围", mode), names);
}

function sharing(data, validate = true) {
  const scope = data.get("sharing");
  const recipients = scope === "selected_teachers" ? data.getAll("recipient_teacher_ids") : [];
  if (validate && scope === "selected_teachers" && !recipients.length) throw new Error("请至少选择一位接收教师。");
  return { sharing: scope, recipient_teacher_ids: recipients };
}

function followUps(entry, names) {
  return entry.follow_ups.length ? stack(h("h3", {}, "教师跟进"), list(entry.follow_ups, item =>
    stack(toolbar(h("strong", {}, names.get(item.teacher_id) ?? "已记录教师"), h("small", {}, stamp(item.created_at))),
      paragraph(item.text)), "")) : null;
}

function studentView(ctx, entries, recipients) {
  const names = new Map(recipients.map(pair));
  const stored = draft(ctx.user.id, "feedback", ctx.classroom.id);
  const initial = stored.load() ?? {};
  const create = form([
    field("反馈内容", area("text", initial.text ?? "")), sharingPicker(recipients, initial),
  ], async data => {
    await send("/feedback", "POST", { class_id: ctx.classroom.id, text: data.get("text"), ...sharing(data) });
    stored.clear();
    ctx.reload();
  }, "保存反馈");
  track(create, () => {
    const data = values(create);
    stored.save({ text: data.get("text"), ...sharing(data, false) });
  });
  return stack(section("新增反馈", empty("可记录任务困难、分工合作或学习状态。个人反馈独立于成绩。"), create),
    section("我的反馈", list([...entries].reverse(), entry => {
      const id = "/feedback/" + entry.id;
      const edit = draft(ctx.user.id, "feedback-sharing", ctx.classroom.id, entry.id);
      const change = form([sharingPicker(recipients, edit.load() ?? entry)], async data => {
        await send(id, "PATCH", sharing(data));
        edit.clear();
        ctx.reload();
      }, "保存分享范围");
      track(change, () => edit.save(sharing(values(change), false)));
      return stack(toolbar(tag(entry.sharing === "private" ? "仅自己可见" : "已定向分享"),
        h("small", {}, stamp(entry.created_at))),
        entry.recipient_teacher_ids.length ? empty("接收教师 " + entry.recipient_teacher_ids.map(id => names.get(id) ?? "教师账号已不可用").join("、")) : null,
        paragraph(entry.text), followUps(entry, names), details("调整分享范围", change));
    }, "暂无个人反馈。")));
}

function teacherView(ctx, entries, members) {
  const names = new Map(members.map(pair));
  return section("发给我的反馈", list([...entries].reverse(), entry => {
    const stored = draft(ctx.user.id, "followup", ctx.classroom.id, entry.id);
    const text = area("follow_up", stored.load() ?? "");
    const reply = form([field("跟进情况", text)], async data => {
      await send("/feedback/" + entry.id, "PATCH", { follow_up: data.get("follow_up") });
      stored.clear();
      ctx.reload();
    }, "保存跟进");
    return stack(toolbar(h("strong", {}, names.get(entry.student_id) ?? "学生"),
      h("small", {}, stamp(entry.created_at))), paragraph(entry.text),
      followUps(entry, new Map([[ctx.user.id, ctx.user.display_name]])),
      details("记录跟进", track(reply, () => stored.save(text.value))));
  }, "暂无定向分享给你的反馈。"));
}

export async function feedback(ctx) {
  if (!ctx.classroom) return noClass();
  const params = { class_id: ctx.classroom.id };
  const isStudent = ctx.user.role === "student";
  const [entries, people] = await Promise.all([
    ctx.all("/feedback", params), isStudent ? ctx.all("/feedback/recipients", params) : students(ctx),
  ]);
  return isStudent ? studentView(ctx, entries, people) : teacherView(ctx, entries, people);
}
