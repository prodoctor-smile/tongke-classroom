import { makeKey } from "./api.js";
import { draft } from "./drafts.js";
import { fileLinks, fileShelf } from "./files.js";
import { contributionContent, groups, listTasks, noClass, rubric, section, selectTask, send, stageName, stages, submissionVersions, track, versionLabel } from "./learning.js";
import { area, checks, choice, details, empty, field, form, h, input, list, localStamp, pair, paragraph, stamp, stack, tag, toolbar, utc, values } from "./ui.js";

export async function tasks(ctx) {
  if (!ctx.classroom) return noClass();
  const [items, homeGroup] = await Promise.all([listTasks(ctx), groups(ctx)]);
  const cards = await Promise.all(items.map(async task => {
    const guidance = await ctx.all("/tasks/" + task.id + "/guidance");
    return section(task.title, paragraph(task.description),
      toolbar(tag(task.group_ids.length ? homeGroup[0]?.name || "本组任务" : "全班任务"),
        h("small", {}, task.due_at ? "截止 " + stamp(task.due_at) : "无提交截止日期"),
        ctx.link("submissions", "提交本任务作业", task.id)),
      rubric(task), await fileLinks(ctx, task.material_file_ids),
      guidance.length ? stack(h("h3", {}, "教师指导"), list(guidance, item => stack(paragraph(item.text),
        h("small", {}, stamp(item.created_at))), "")) : null);
  }));
  return cards.length ? stack(cards) : section("班级任务", empty("暂无分配给你的任务。"));
}

async function submissionEditor(ctx, task, work, collaborators) {
  const stored = draft(ctx.user.id, "submission", ctx.classroom.id, task.id, work?.id ?? "new");
  const operation = draft(ctx.user.id, "submission-write", ctx.classroom.id, task.id, work?.id ?? "new");
  const initial = stored.load() ?? {
    title: work?.title ?? "", stage: work?.stage ?? stages[0][0], text: work?.text ?? "",
    files: work?.file_ids ?? [], contribution: "", collaboratorIds: [], time: localStamp(new Date()),
  };
  let editor;
  function persist() {
    if (!editor || editor.dataset.busy) return;
    const data = values(editor);
    stored.save({
      title: data.get("title"), stage: data.get("stage"), text: data.get("text"), files: shelf.ids(),
      contribution: data.get("contribution"), collaboratorIds: data.getAll("collaborators"), time: data.get("occurred"),
    });
  }
  const shelf = await fileShelf(ctx, "submission", stored, initial);
  editor = form([
    field("作业名称", input("title", { maxLength: 80, value: initial.title })),
    field("项目阶段", choice("stage", stages, initial.stage)),
    field("作业内容", area("text", initial.text)),
    shelf.node,
    h("fieldset", { className: "stack" }, h("legend", {}, "本次贡献（选填）"),
      field("贡献内容", area("contribution", initial.contribution, { required: false })),
      field("贡献时间", input("occurred", { type: "datetime-local", step: 1, value: initial.time, required: false })),
      checks("本组协作者", "collaborators", collaborators.map(pair), initial.collaboratorIds)),
  ], async data => {
    const stage = data.get("stage");
    const contribution = String(data.get("contribution")).trim();
    const chosen = data.getAll("collaborators");
    if (chosen.length && !contribution) throw new Error("选择协作者时，请填写贡献内容。");
    const time = utc(data.get("occurred"));
    if (contribution && !time) throw new Error("请填写贡献时间。");
    const payload = {
      title: data.get("title"), stage, text: data.get("text"), file_ids: shelf.ready(),
      contributions: contribution ? [{ stage, text: contribution, file_id: null, collaborator_ids: chosen, occurred_at: time }] : [],
    };
    const resource = work ? "/submissions/" + work.id + "/versions" : "/submissions";
    const body = work ? payload : { task_id: task.id, ...payload };
    const serialized = JSON.stringify(body);
    const pending = operation.load();
    const key = pending?.serialized === serialized ? pending.key : makeKey();
    operation.save({ serialized, key });
    await send(resource, "POST", body, { "Idempotency-Key": key });
    stored.clear();
    operation.clear();
    shelf.discard();
    ctx.reload();
  }, work ? "提交新版本" : "提交作业");
  return track(editor, persist);
}

async function workHistory(ctx, task, work, collaborators) {
  const versions = await submissionVersions(ctx, work.id);
  const history = await Promise.all(versions.map(async item => details(versionLabel(item),
    h("strong", {}, item.title), paragraph(item.text), await fileLinks(ctx, item.file_ids),
    item.contributions.length ? stack(h("h3", {}, "本版贡献"), list(item.contributions, contributionContent, "")) : empty("本版没有贡献记录。"))));
  const card = details(work.title + " · " + stamp(work.updated_at),
    h("h3", {}, "提交版本"), history,
    details("提交修改版", await submissionEditor(ctx, task, work, collaborators)));
  card.open = ctx.submission === work.id;
  return card;
}

export async function submissions(ctx) {
  if (!ctx.classroom) return noClass();
  const { selected: task, picker } = selectTask(ctx, "submissions", await listTasks(ctx));
  if (!task) return section("选择任务", empty("收到任务后可以在这里提交作业。"));
  const [works, collaborators] = await Promise.all([
    ctx.all("/submissions", { task_id: task.id }), ctx.all("/tasks/" + task.id + "/collaborators"),
  ]);
  const histories = await Promise.all([...works].reverse().map(work => workHistory(ctx, task, work, collaborators)));
  return stack(section("新作业", picker, await submissionEditor(ctx, task, null, collaborators)),
    section("我的提交记录", histories.length ? histories : empty("这个任务还没有提交记录。")));
}

async function ownWorkByTask(ctx, tasks) {
  return Promise.all(tasks.map(async task => ({ task, works: await ctx.all("/submissions", { task_id: task.id }) })));
}

async function publishedScores(ctx, tasks) {
  const taskIds = new Set(tasks.map(task => task.id));
  const scores = await ctx.all("/assessments", { student_id: ctx.user.id });
  return scores.filter(item => item.status === "published" && taskIds.has(item.task_id));
}

function scoreCards(items, scores) {
  const taskNames = new Map(items.map(item => [item.id, item]));
  return scores.map(item => {
    const task = taskNames.get(item.task_id);
    const dimensions = new Map(task.rubric.dimensions.map(entry => [entry.id, entry.name]));
    return stack(toolbar(h("strong", {}, task.title), tag(item.total_score + " 分"), h("small", {}, stamp(item.published_at))),
      toolbar(item.scores.map(entry => tag((dimensions.get(entry.dimension_id) ?? "评分维度") + " " + entry.score + " 分", true))),
      item.comment && paragraph(item.comment));
  });
}

export async function grades(ctx) {
  if (!ctx.classroom) return noClass();
  const tasks = await listTasks(ctx);
  const [evidence, scores] = await Promise.all([ownWorkByTask(ctx, tasks), publishedScores(ctx, tasks)]);
  const participated = new Set(evidence.flatMap(item => item.works.map(work => work.task_id))).size;
  const assessed = new Set(scores.map(score => score.task_id)).size;
  const cards = scoreCards(tasks, scores);
  return stack(section("项目统计", toolbar(tag("参与项目数 " + participated), tag("已评定项目数 " + assessed)),
    empty("有本人提交的项目计入参与，有本人已发布成绩的项目计入已评定。")),
    section("已发布成绩", cards.length ? list(cards, item => item, "") : empty("暂无已发布成绩。")));
}

export async function profile(ctx) {
  if (!ctx.classroom) return noClass();
  const tasks = await listTasks(ctx);
  const [scores, homeGroup, evidence] = await Promise.all([
    publishedScores(ctx, tasks), groups(ctx), ownWorkByTask(ctx, tasks),
  ]);
  const records = await Promise.all(evidence.filter(item => item.works.length).map(async ({ task, works }) => {
    const entries = await Promise.all(works.map(async work => {
      const versions = await submissionVersions(ctx, work.id);
      return stack(toolbar(h("strong", {}, work.title), tag(stageName(work.stage)),
        h("small", {}, stamp(work.updated_at)), ctx.link("submissions", "查看提交与版本", task.id, { submission: work.id })),
      versions.filter(version => version.contributions.length).map(version =>
        stack(h("small", {}, versionLabel(version)), list(version.contributions, contributionContent, ""))));
    }));
    return details(task.title, list(entries, entry => entry, ""));
  }));
  const cards = scoreCards(tasks, scores);
  return stack(section(ctx.user.display_name, h("p", {}, ctx.classroom.name + (homeGroup[0] ? " · " + homeGroup[0].name : ""))),
    section("过程与贡献记录", records.length ? records : empty("暂无个人过程记录。")),
    section("教师评价", cards.length ? list(cards, item => item, "") : empty("暂无已发布的教师评价。")));
}
