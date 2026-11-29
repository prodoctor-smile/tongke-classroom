import { api } from "./api.js";
import { button, bytes, choice, details, empty, field, form, h, input, list, note, pair, panel, stack, tag, toolbar } from "./ui.js";

const named = (name, label, value = "") => field(label, input(name, { value, maxLength: 80 }));
const login = () => field("登录名", input("login", { maxLength: 40, pattern: "[A-Za-z0-9._\\-]+", autocomplete: "off" }));
const quota = (key, label, value, max) => field(label, input(key, { type: "number", min: 0, max, step: 1, value }));
const bytesPerGB = 1e9;
const teacherFields = entry => [
  quota("student_limit", "学生账号额度", entry.student_limit, 1000),
  field("存储额度（GB）", input("storage_limit_gb", {
    type: "number", min: 0, max: 1e15 / bytesPerGB, step: "any",
    value: entry.storage_limit_bytes / bytesPerGB,
  })),
];
const quotaData = data => ({
  student_limit: Number(data.get("student_limit")),
  storage_limit_bytes: Math.round(Number(data.get("storage_limit_gb")) * bytesPerGB),
});
const request = (resource, method, data) => api(resource, { method, data });
const section = (title, ...nodes) => panel(h("h2", {}, title), nodes);

function credential(target, item, password) {
  target.replaceChildren(h("section", { className: "notice", role: "status" },
    h("h3", {}, "初始登录凭证"),
    h("p", {}, "账号 ", h("code", {}, item.login)),
    h("p", {}, "临时密码 ", h("code", {}, password)),
    h("p", {}, "请交给账号本人。首次登录时需设置新密码。"),
    button("已记录，关闭", () => target.replaceChildren())));
}

export async function accounts(ctx) {
  const [limits, entries] = await Promise.all([api("/admin/teacher-limit", { signal: ctx.signal }), ctx.all("/admin/teachers")]);
  const result = h("div");
  const credentials = h("div");
  const summary = h("p");
  const limitBase = "/admin/teacher-limit";

  function renderList(items) {
    result.replaceChildren(list(items, teacher => {
      const url = "/admin/teachers/" + teacher.id;
      const active = input("active", { type: "checkbox", required: false, checked: teacher.active });
      return stack(toolbar(h("strong", {}, teacher.display_name), tag(teacher.active ? "启用" : "停用", !teacher.active)),
        h("small", {}, teacher.login + " · 学生 " + teacher.student_count + " / " + teacher.student_limit +
          " · 存储 " + bytes(teacher.storage_used_bytes) + " / " + bytes(teacher.storage_limit_bytes) +
          " · 预留 " + bytes(teacher.storage_reserved_bytes)),
        details("管理账号", form([
          h("label", {}, active, " 启用账号"),
          h("div", { className: "grid" }, teacherFields(teacher)),
        ], async data => {
          if (teacher.active && !data.has("active") && !window.confirm("停用后，该教师当前会话将失效。确认停用？")) return;
          await request(url, "PATCH", { ...quotaData(data), active: data.has("active") });
          await refresh();
        }, "保存账号设置")));
    }, "还没有教师账号。"));
  }
  function renderSummary(limit) {
    summary.textContent = "教师账号 " + limit.teacher_count + " / " + limit.teacher_limit + "（含停用账号）";
  }
  async function refresh() {
    const [updated, items] = await Promise.all([api(limitBase, { signal: ctx.signal }), ctx.all("/admin/teachers")]);
    renderSummary(updated);
    renderList(items);
  }
  renderSummary(limits);
  renderList(entries);
  const create = form([
    h("div", { className: "grid" }, login(), named("display_name", "教师姓名")),
    h("div", { className: "grid" }, teacherFields({ student_limit: 40, storage_limit_bytes: 5e9 })),
  ], async data => {
    const created = await request("/admin/teachers", "POST", {
      login: data.get("login"), display_name: data.get("display_name"), ...quotaData(data),
    });
    credential(credentials, created.teacher, created.temporary_password);
    create.reset();
    try { await refresh(); } catch { return "教师已开户，列表刷新失败。请记录临时密码后重试加载。"; }
  }, "创建教师");
  return stack(section("平台教师额度", summary, form([
    quota("teacher_limit", "平台教师总量上限", limits.teacher_limit, 10000),
  ], async data => {
    const saved = await request(limitBase, "PATCH", { teacher_limit: Number(data.get("teacher_limit")) });
    renderSummary(saved);
    return "平台教师额度已保存。";
  }, "保存额度")), section("教师开户", credentials, create), section("教师账号", result,
    toolbar(button("刷新列表", () => ctx.reload()))));
}

export async function classrooms(ctx) {
  const createClass = details("创建班级", form([named("name", "班级名称")], async data => {
    const { classroom } = await request("/classes", "POST", { name: data.get("name") });
    await ctx.reloadClasses(classroom.id);
  }, "创建班级"));
  if (!ctx.classroom) return section("班级工作区", empty("还没有可访问的班级。可以创建班级，或接受其他教师的邀请。"),
    createClass, toolbar(ctx.link("invites", "查看教师邀请")));

  const room = ctx.classroom;
  const base = "/classes/" + room.id;
  const owner = room.membership === "owner";
  const [groups, students, teachers] = await Promise.all([
    ctx.all(base + "/groups"), ctx.all(base + "/students"), ctx.all(base + "/teachers"),
  ]);
  const groupNames = new Map(groups.map(group => [group.id, group.name]));
  const credentials = h("div");
  const roster = h("div");
  function renderRoster(items) {
    roster.replaceChildren(items.length ? h("div", { className: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["姓名", "账号", "小组", "状态"].map(text => h("th", { scope: "col" }, text)))),
      h("tbody", {}, items.map(student => h("tr", {}, [
        student.display_name, student.login, groupNames.get(student.group_id), student.active ? "启用" : "停用",
      ].map(value => h("td", {}, value))))))) : empty("班级还没有学生。"));
  }
  renderRoster(students);
  const createStudent = form([
    h("div", { className: "grid" }, login(), named("display_name", "学生姓名")),
    field("所在小组", choice("group_id", groups.map(pair), "", "选择小组")),
  ], async data => {
    const created = await request(base + "/students", "POST", Object.fromEntries(data));
    credential(credentials, created.student, created.temporary_password);
    createStudent.reset();
    try { renderRoster(await ctx.all(base + "/students")); }
    catch { return "学生已开户，名单刷新失败。请记录临时密码后重试加载。"; }
  }, "创建学生");
  return stack(section(room.name, toolbar(tag(owner ? "建班教师" : "协作教师"), ctx.link("invites", "教师邀请")),
    createClass, list(teachers, teacher => toolbar(h("strong", {}, teacher.display_name),
      tag(teacher.membership === "owner" ? "建班教师" : "协作教师"),
      !teacher.active && tag("停用", true)), "暂无教师。")),
  section("小组", list(groups, group => h("strong", {}, group.name), "还没有小组。"),
    owner && details("添加小组", form([named("name", "小组名称")], async data => {
      await request(base + "/groups", "POST", { name: data.get("name") });
      ctx.reload();
    }, "添加小组"))),
  section("学生名单", credentials, roster, owner && (groups.length ? details("学生开户", createStudent) : note("添加小组后即可创建学生。"))));
}

export async function invitations(ctx) {
  const room = ctx.classroom;
  const owner = room?.membership === "owner";
  const base = owner ? "/classes/" + room.id : "";
  const [received, sent, candidates] = await Promise.all([
    ctx.all("/classes/invitations"),
    owner ? ctx.all(base + "/invitations") : [],
    owner ? ctx.all(base + "/invite-candidates") : [],
  ]);
  const names = new Map(candidates.map(item => [item.id, item.display_name]));
  if (owner) for (const item of await ctx.all(base + "/teachers")) names.set(item.id, item.display_name);
  return stack(section("收到的邀请", list(received, item => stack(
    toolbar(h("strong", {}, item.class_name), tag(item.status === "pending" ? "待接受" : "已接受")),
    item.status === "pending" && form([], async () => {
      await request("/classes/invitations/" + item.id + "/accept", "POST");
      await ctx.reloadClasses(item.class_id);
    }, "接受邀请")), "暂无教师邀请。")),
  owner && section("邀请教师 · " + room.name,
    candidates.length ? form([
      field("已有教师账号", choice("teacher_id", candidates.map(item => [item.id, item.display_name + " · " + item.login]), "", "选择教师")),
    ], async data => {
      await request(base + "/invitations", "POST", { teacher_id: data.get("teacher_id") });
      ctx.reload();
    }, "发送邀请") : empty("暂无可邀请的教师。"),
    list(sent, item => toolbar(names.get(item.teacher_id) || "教师账号已不可用",
      tag(item.status === "pending" ? "已发出" : "已接受")), "暂无发出的邀请。")));
}
