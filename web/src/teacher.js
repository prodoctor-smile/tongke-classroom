import { api, path } from "./api.js";
import { draft } from "./drafts.js";
import { fileLinks } from "./files.js";
import { contributionContent, groups, listTasks, noClass, publish, section, selectTask, send, stageName, students, submissionVersions, track, versionLabel } from "./learning.js";
import { area, button, choice, details, empty, field, form, h, input, list, note, pair, paragraph, reactTo, stack, stamp, tag, toolbar, values } from "./ui.js";

export { projects } from "./projects.js";

function ownsPublished(ctx, task) {
  return task.author_id === ctx.user.id && task.status === "published";
}

function contributionControl(submissionId, entry) {
  const record = h("div", {}, contributionContent(entry));
  const label = status => status ? "撤销确认" : "确认此贡献";
  let current = entry;
  const action = form([], async () => {
    const { contribution } = await send("/submissions/" + submissionId + "/contributions/" + current.id, "PATCH",
      { confirmed: !current.confirmed });
    current = contribution;
    record.replaceChildren(contributionContent(current));
    action.querySelector('button[type="submit"]').textContent = label(current.confirmed);
  }, label(current.confirmed));
  return stack(record, action);
}

async function workCard(ctx, submission) {
  const versions = await submissionVersions(ctx, submission.id);
  const cards = await Promise.all(versions.map(async version => details(versionLabel(version),
    h("strong", {}, version.title), paragraph(version.text), await fileLinks(ctx, version.file_ids),
    version.contributions.length ? stack(h("h3", {}, "本版贡献"),
      list(version.contributions, entry => contributionControl(submission.id, entry), "")) : empty("本版没有贡献记录。"))));
  const card = details("查看作品 · " + submission.title, cards);
  card.open = ctx.submission === submission.id;
  return card;
}

function scoreEditor(ctx, task, student, assessment) {
  const resource = "/assessments/" + task.id + "/" + student.id;
  const dimensions = task.rubric.dimensions;
  const stored = draft(ctx.user.id, "score", ctx.classroom.id, task.id, student.id, task.rubric_version_id);
  const previous = assessment?.rubric_version_id === task.rubric_version_id ? assessment : null;
  const initial = stored.load() ?? {
    scores: Object.fromEntries((previous?.scores ?? []).map(item => [item.dimension_id, item.score])),
    comment: previous?.comment ?? "",
  };
  const numberMap = data => Object.fromEntries(dimensions.map(item => [item.id, data.get(item.id)]));
  const publishZone = h("div");
  const status = h("div");
  let serverRecord = previous;
  function paintState(dirty) {
    const state = serverRecord?.status;
    const total = serverRecord ? " · " + serverRecord.total_score + " 分" : "";
    status.replaceChildren(tag((state === "published" ? "已发布" : state === "draft" ? "服务器草稿" : "待评分") + total, state !== "published"),
      dirty && h("small", {}, " 表单有待保存的修改"));
    publishZone.replaceChildren(state === "draft" && !dirty ? publish("确认发布成绩",
      "确认发布最终成绩？学生随后可以查看本人的成绩和评语。", async () => {
        const controls = [...editor.elements].filter(control => !control.disabled);
        controls.forEach(control => { control.disabled = true; });
        try {
          const result = await send(resource + "/publish", "POST");
          serverRecord = result.assessment;
          paintState(false);
        } finally {
          controls.forEach(control => { control.disabled = false; });
        }
      }) : "");
  }
  const editor = form([
    h("div", { className: "grid" }, dimensions.map(item => field(item.name + "（满分 " + item.max_score + "）",
      input(item.id, { type: "number", min: 0, max: item.max_score, step: "any", value: initial.scores[item.id] ?? "" })))),
    field("教师评价", area("comment", initial.comment, { required: false })),
  ], async data => {
    const result = await send(resource, "PUT", {
      rubric_version_id: task.rubric_version_id,
      scores: dimensions.map(item => ({ dimension_id: item.id, score: Number(data.get(item.id)) })),
      comment: data.get("comment"),
    });
    stored.clear();
    serverRecord = result.assessment;
    paintState(false);
    return "评分草稿已保存。";
  }, "保存评分草稿");
  track(editor, () => {
    const data = values(editor);
    stored.save({ scores: numberMap(data), comment: data.get("comment") });
    paintState(true);
  });
  paintState(Boolean(stored.load()));
  return section(student.display_name + " · 人工评分", status,
    assessment && !previous && note("此记录使用旧评分标准。请按当前维度重新录入并保存。"),
    editor, publishZone);
}

function guidance(ctx, task, student) {
  const stored = draft(ctx.user.id, "guidance", ctx.classroom.id, task.id, student.id);
  const text = area("text", stored.load() ?? "");
  const node = form([field("针对该学生的指导", text)], async data => {
    const { guidance } = await send("/tasks/" + task.id + "/guidance", "POST", {
      student_id: student.id, group_id: null, text: data.get("text"),
    });
    stored.clear();
    text.value = "";
    return "已发送 · " + stamp(guidance.created_at);
  }, "发送个人指导");
  return section("教师指导", track(node, () => stored.save(text.value)));
}

function groupGuidance(ctx, task, classGroups) {
  const targets = classGroups.filter(item => !task.group_ids.length || task.group_ids.includes(item.id));
  if (!targets.length) return null;
  const stored = draft(ctx.user.id, "group-guidance", ctx.classroom.id, task.id);
  const previous = stored.load();
  const target = choice("group", targets.map(pair), previous?.group ?? "", "选择分配到任务的小组");
  const text = area("text", previous?.text ?? "");
  const node = form([field("接收小组", target), field("小组指导", text)], async data => {
    const { guidance } = await send("/tasks/" + task.id + "/guidance", "POST", {
      student_id: null, group_id: data.get("group"), text: data.get("text"),
    });
    stored.clear();
    text.value = "";
    return "已发送 · " + stamp(guidance.created_at);
  }, "发送小组指导");
  return section("小组指导", track(node, () => stored.save({ group: target.value, text: text.value })));
}

export async function grading(ctx) {
  if (!ctx.classroom) return noClass();
  const [tasks, members, classGroups] = await Promise.all([listTasks(ctx), students(ctx), groups(ctx)]);
  const { selected: task, picker } = selectTask(ctx, "grading", tasks.filter(item => ownsPublished(ctx, item)));
  if (!task) return section("已发布任务", empty("发布本人的任务后即可批阅。"));
  const eligible = members.filter(student => (student.active || student.id === ctx.student) &&
    (!task.group_ids.length || task.group_ids.includes(student.group_id)));
  if (!eligible.length) return section("选择任务与学生", picker, empty("任务暂无可评分学生。"));
  const body = h("div", { className: "stack" });
  const saved = draft(ctx.user.id, "score-selection", ctx.classroom.id, task.id);
  const initial = eligible.find(student => student.id === ctx.student)
    ?? eligible.find(student => student.id === saved.load()) ?? eligible[0];
  let version = 0;
  async function show(student) {
    const current = ++version;
    saved.save(student.id);
    body.replaceChildren(h("p", { role: "status" }, "正在读取材料与评分…"));
    try {
      const [works, scores] = await Promise.all([
        ctx.all("/submissions", { task_id: task.id, student_id: student.id }),
        ctx.all("/assessments", { task_id: task.id, student_id: student.id }),
      ]);
      const cards = await Promise.all(works.map(item => workCard(ctx, item)));
      if (current === version && !ctx.signal.aborted) body.replaceChildren(section("本人提交与版本", cards.length ? cards : empty("该学生尚未提交作品。")),
        scoreEditor(ctx, task, student, scores[0]), guidance(ctx, task, student));
    } catch (error) {
      if (current === version && !ctx.signal.aborted) body.replaceChildren(section("读取失败", note(error.message, true), button("重试", () => show(student))));
    }
  }
  const pickStudent = reactTo(choice("student", eligible.map(pair), initial.id), id => show(eligible.find(student => student.id === id)));
  await show(initial);
  return stack(section("选择任务与学生", h("div", { className: "grid" }, picker, field("学生", pickStudent))),
    body, groupGuidance(ctx, task, classGroups));
}

function newestFirst(left, right) {
  return Date.parse(right.updated_at) - Date.parse(left.updated_at) || right.id.localeCompare(left.id);
}

function gradingLink(ctx, task, work) {
  return ctx.link("grading", "查看提交与版本", task.id, { student: work.student_id, submission: work.id });
}

function groupProgress(ctx, task, assignedGroups, members, work) {
  const latestByStudent = new Map();
  for (const item of work) {
    if (!latestByStudent.has(item.student_id)) latestByStudent.set(item.student_id, item);
  }
  const membersByGroup = new Map(assignedGroups.map(group => [group.id, []]));
  for (const member of members) membersByGroup.get(member.group_id)?.push(member);

  const cards = assignedGroups.map(group => {
    const roster = membersByGroup.get(group.id);
    const submitted = roster.map(member => latestByStudent.get(member.id)).filter(Boolean);
    const latest = submitted.sort(newestFirst)[0];
    const columns = ["成员", "最近提交阶段", "最新提交时间", "提交来源"];
    const table = h("div", { className: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, columns.map(text => h("th", { scope: "col" }, text)))),
      h("tbody", {}, roster.map(member => {
        const item = latestByStudent.get(member.id);
        return h("tr", {}, h("th", { scope: "row" }, member.display_name, !member.active && "（停用）"),
          h("td", {}, item ? tag(stageName(item.stage)) : tag("未提交", true)),
          h("td", {}, stamp(item?.updated_at)),
          h("td", {}, item ? stack(h("strong", {}, item.title), gradingLink(ctx, task, item)) : "—"));
      }))));
    return section(group.name, toolbar(tag("已提交 " + submitted.length + " 人"),
      tag("未提交 " + (roster.length - submitted.length) + " 人", true)),
    latest ? empty("本组最近提交阶段 " + stageName(latest.stage) + " · " + stamp(latest.updated_at))
      : empty(roster.length ? "本组暂无提交记录。" : "本组暂无成员。"),
    roster.length ? table : null);
  });
  return stack(h("header", { className: "page-head" }, h("h2", {}, "小组进度"),
    empty("按任务分配的小组展示。小组和成员的阶段均来自各自最近一次提交。")), cards.length ? cards : empty("暂无分配小组。"));
}

export async function reports(ctx) {
  if (!ctx.classroom) return noClass();
  const [tasks, members, classGroups] = await Promise.all([listTasks(ctx), students(ctx), groups(ctx)]);
  const names = new Map(members.map(item => [item.id, item.display_name]));
  const { selected: task, picker } = selectTask(ctx, "reports", tasks.filter(item => ownsPublished(ctx, item)));
  if (!task) return section("课堂汇总", empty("暂无可汇总的已发布任务。"));
  const params = { class_id: ctx.classroom.id, task_id: task.id };
  const { report } = await api(path("/reports", params), { signal: ctx.signal });
  const assignedGroups = classGroups.filter(group => !task.group_ids.length || task.group_ids.includes(group.id));
  const assignedIds = new Set(assignedGroups.map(group => group.id));
  const assignedMembers = new Set(members.filter(member => assignedIds.has(member.group_id)).map(member => member.id));
  const newestWork = [...report.submissions].sort(newestFirst);
  return stack(section("课堂汇总", picker, toolbar(tag(report.submissions.length + " 份提交"),
    tag(report.assessments.length + " 条已发布成绩"), h("small", {}, "生成于 " + stamp(report.generated_at)),
    h("a", { className: "btn", href: "/api/v1" + path("/reports/export", { ...params, format: "csv" }) }, "下载 CSV"))),
  groupProgress(ctx, task, assignedGroups, members, newestWork),
  section("提交记录", list(newestWork, item => toolbar(h("strong", {}, item.title),
    names.get(item.student_id), tag(stageName(item.stage)), h("small", {}, stamp(item.updated_at)),
    assignedMembers.has(item.student_id) && gradingLink(ctx, task, item)), "没有提交记录。")),
  section("已发布成绩", list(report.assessments, item => toolbar(h("strong", {}, names.get(item.student_id)),
    tag(item.total_score + " 分"), h("small", {}, item.comment)), "暂无已发布成绩。")));
}
