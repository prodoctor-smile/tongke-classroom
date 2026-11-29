import { draft } from "./drafts.js";
import { fileLinks, fileShelf } from "./files.js";
import { groups, listTasks, noClass, publish, rubric, section, selectTask, send, track } from "./learning.js";
import { area, button, checks, empty, field, form, h, input, localStamp, pair, paragraph, stack, stamp, tag, toolbar, utc, values } from "./ui.js";

async function editor(ctx, task, classGroups) {
  const stored = draft(ctx.user.id, "task", ctx.classroom.id, task?.id ?? "new");
  const initial = stored.load() ?? {
    title: task?.title ?? "", description: task?.description ?? "",
    due: localStamp(task?.due_at), classGroups: task?.group_ids ?? [], files: task?.material_file_ids ?? [],
    dimensions: task?.rubric.dimensions ?? [{ name: "", max_score: 10 }],
  };
  let node;
  const rows = h("div", { className: "stack" });
  const readDimensions = () => [...rows.children].map(row => {
    const [name, max] = row.querySelectorAll("input");
    return { ...(row.dataset.dimensionId ? { id: row.dataset.dimensionId } : {}),
      name: name.value, max_score: max.value === "" ? "" : Number(max.value) };
  });
  function persist() {
    if (!node) return;
    const data = values(node);
    if (node.dataset.busy) return;
    stored.save({
      title: data.get("title"), description: data.get("description"), due: data.get("due"),
      classGroups: data.getAll("group_ids"), files: shelf.ids(), dimensions: readDimensions(),
    });
  }
  function addDimension(dimension) {
    if (rows.children.length >= 30) return;
    const row = toolbar(field("维度名称", input("dimension_name", { value: dimension.name, maxLength: 80 })),
      field("满分", input("dimension_max", { type: "number", min: 0, max: 10000, step: "any", value: dimension.max_score })),
      button("移除此维度", () => {
        if (rows.children.length <= 1) return;
        row.remove();
        persist();
      }));
    if (dimension.id) row.dataset.dimensionId = dimension.id;
    rows.append(row);
  }
  initial.dimensions.forEach(addDimension);
  const shelf = await fileShelf(ctx, "material", stored, initial);
  node = form([
    field("任务名称", input("title", { value: initial.title, maxLength: 80 })),
    field("任务说明与提交要求", area("description", initial.description)),
    field("截止时间", input("due", { value: initial.due, type: "datetime-local", step: 1, required: false })),
    checks("分配小组（未选择时分配全班）", "group_ids", classGroups.map(pair), initial.classGroups),
    h("fieldset", { className: "stack" }, h("legend", {}, "评分维度"), rows,
      toolbar(button("添加维度", () => { addDimension({ name: "", max_score: 10 }); persist(); }))),
    shelf.node,
  ], async data => {
    const dimensions = readDimensions();
    const payload = {
      title: String(data.get("title")).trim(), description: data.get("description"), due_at: utc(data.get("due")),
      group_ids: data.getAll("group_ids"), material_file_ids: shelf.ready(),
    };
    if (!task || JSON.stringify(dimensions) !== JSON.stringify(task.rubric.dimensions)) payload.rubric = { dimensions };
    const result = task ? await send("/tasks/" + task.id, "PATCH", payload)
      : await send("/tasks", "POST", { class_id: ctx.classroom.id, ...payload });
    stored.clear();
    shelf.discard();
    if (ctx.signal.aborted) return;
    const next = ctx.href("tasks", result.task.id);
    if (location.hash === next) ctx.reload();
    else location.hash = next;
  }, "保存任务草稿");
  return track(node, persist);
}

export async function projects(ctx) {
  if (!ctx.classroom) return noClass();
  const [tasks, classGroups] = await Promise.all([listTasks(ctx), groups(ctx)]);
  const { selected, picker } = selectTask(ctx, "tasks", tasks);
  const editable = selected?.status === "draft" && selected.author_id === ctx.user.id;
  return stack(section("新建任务", h("details", {}, h("summary", {}, "填写任务与评分维度"), await editor(ctx, null, classGroups))),
    section("班级任务", picker || empty("班级暂无任务。"),
      selected && stack(toolbar(h("h3", {}, selected.title), tag(selected.status === "published" ? "已发布" : "草稿", selected.status !== "published")),
        paragraph(selected.description), h("small", {}, "截止 " + stamp(selected.due_at)),
        empty("分配范围 " + (selected.group_ids.length ? classGroups.filter(group => selected.group_ids.includes(group.id)).map(group => group.name).join("、") : "全班")),
        rubric(selected), await fileLinks(ctx, selected.material_file_ids),
        editable && publish("发布任务", "确认发布此任务并锁定评分标准？", async () => {
          await send("/tasks/" + selected.id + "/publish", "POST");
          ctx.reload();
        }))),
    editable && section("编辑选中的草稿", await editor(ctx, selected, classGroups)));
}
