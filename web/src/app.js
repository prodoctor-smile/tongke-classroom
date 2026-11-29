import { api, all } from "./api.js";
import { clearDrafts, draft } from "./drafts.js";
import { clearFileShelves } from "./files.js";
import { button, choice, empty, field, form, h, input, note, panel, passwordField, reactTo, stack, tag, toolbar } from "./ui.js";
import { accounts, classrooms, invitations } from "./foundation.js";
import { projects, grading, reports } from "./teacher.js";
import { tasks, submissions, grades, profile } from "./student.js";
import { feedback } from "./feedback.js";
import { capture, classroomNotice } from "./capture.js";
import { archive } from "./archive.js";

const routes = {
  admin: { accounts: ["教师账号与额度", accounts] },
  teacher: {
    classes: ["班级成员", classrooms], invites: ["教师邀请", invitations], tasks: ["项目任务", projects],
    capture: ["课堂采集", capture], archives: ["课堂文字档案", archive], grading: ["人工评分", grading],
    feedback: ["学生反馈", feedback], reports: ["课堂报告", reports],
  },
  student: {
    tasks: ["我的任务", tasks], submissions: ["作业提交", submissions], grades: ["我的成绩", grades],
    profile: ["我的画像", profile], feedback: ["额外反馈", feedback],
  },
};
const descriptions = {
  accounts: "统一管理教师账号，查看学生与存储额度。",
  classes: "管理班级、小组与学生，让每个人进入自己的课堂。",
  invites: "邀请已有教师协作，或接受收到的班级邀请。",
  tasks: "从任务到成果，清楚记录项目学习的每一步。",
  capture: "安排课堂时间，查看各组的设备与采集状态。",
  archives: "按课堂和小组查阅录制、导入文字并校对档案。",
  grading: "依据评分标准批阅，确认发布后学生即可查看。",
  feedback: "认真记录与跟进，让每一次反馈得到回应。",
  reports: "汇总任务进度、个人提交与已发布的评价。",
  submissions: "保存你的思考、作品和每一次改进。",
  grades: "查看老师已发布的成绩与评价。",
  profile: "沿着过程记录，回看自己的成长。",
};
const routeIcons = {
  accounts: "M4 20v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2 M10 10a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M17 4h4m-2-2v4",
  classes: "M3 5h18v14H3z M8 5v14 M11 9h7m-7 5h5",
  invites: "M3 5h18v14H3z M3 6l9 7 9-7",
  tasks: "M5 3h14v18H5z M8 8h8m-8 4h8m-8 4h5",
  capture: "M9 3h6v12H9z M5 10v2a7 7 0 0 0 14 0v-2 M12 19v3m-4 0h8",
  archives: "M3 7h18v14H3z M2 3h20v4H2z M9 11h6",
  grading: "M4 4h10v16H4z M8 8h3m-3 4h3 M15 11l3 3 4-6",
  feedback: "M3 3h18v14H9l-6 4z M7 8h10m-10 4h6",
  reports: "M4 3v18h17 M9 17v-6m5 6V7m5 10V4",
  submissions: "M4 16v5h16v-5 M12 16V3m-5 5 5-5 5 5",
  grades: "M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z",
  profile: "M4 20v-5m5 5V9m5 11v-8m5 8V4",
};
function navIcon(page) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", routeIcons[page]);
  svg.append(path);
  return svg;
}
const roles = { admin: "管理员", teacher: "教师", student: "学生" };
const root = document.querySelector("#app");
let user;
let classes = [];
let classId;
let work;
let request;
let lesson;
let identityCheck = 0;

function brand() {
  return h("div", { className: "brand" }, h("span", { className: "mark", "aria-hidden": "true" }),
    h("div", {}, "同课", h("small", {}, "TONGKE")));
}

function loginLayout(...content) {
  document.title = "登录课堂工作台 · 同课";
  root.replaceChildren(h("main", { className: "login" },
    h("section", { className: "login-intro", "aria-label": "同课课堂工作台" },
      brand(), h("div", { className: "login-story" },
        h("p", { className: "eyebrow" }, "项目式学习 · 课堂工作台"),
        h("h2", {}, "让学习的过程", h("br"), "被看见。"),
        h("p", {}, "连接课堂任务、个人作品与教师评价，", h("br"), "陪伴每一次探索和成长。"),
        h("div", { className: "learning-path", "aria-label": "学习过程" },
          ["任务发布", "探索实践", "记录成长"].map((text, index) =>
            h("div", {}, h("span", {}, "0" + (index + 1)), h("strong", {}, text))))),
      h("small", {}, "同一间课堂，每个人都有自己的成长轨迹。")),
    h("section", { className: "login-entry" },
      h("div", { className: "panel login-card" }, content,
        h("p", { className: "login-help" }, "账号由学校统一分配。忘记密码或无法登录时，请联系老师或管理员。")))));

}

function showLogin() {
  loginLayout(h("div", { className: "page-head" }, h("h1", {}, "登录课堂工作台"),
    h("p", {}, "使用学校分配的账号登录。")), form([
    field("账号", input("login", { maxLength: 40, autocomplete: "username", autocapitalize: "none", spellcheck: false, placeholder: "请输入学校分配的账号", autofocus: true })),
    passwordField("密码", "password", { autocomplete: "current-password", maxLength: 128 }),
  ], async data => {
    const result = await api("/auth/login", { method: "POST", data: Object.fromEntries(data) });
    await openUser(result.user);
  }, "登录", { pendingLabel: "正在登录…" }));
}

function changePassword() {
  loginLayout(h("div", { className: "page-head" }, h("h1", {}, "设置新密码"), empty(user.display_name + " · " + roles[user.role])),
    form([
      passwordField("当前密码", "current_password", { autocomplete: "current-password" }),
      passwordField("新密码（8–128 个字符）", "new_password", {
        autocomplete: "new-password", minLength: 8, maxLength: 128,
      }),
      passwordField("确认新密码", "confirm", { autocomplete: "new-password", minLength: 8, maxLength: 128 }),
    ], async data => {
      if (data.get("new_password") !== data.get("confirm")) throw new Error("两次输入的新密码不一致。");
      const result = await api("/auth/change-password", { method: "POST", data: {
        current_password: data.get("current_password"), new_password: data.get("new_password"),
      } });
      await openUser(result.user);
    }, "设置密码", { pendingLabel: "正在设置密码…" }), logoutControl());
}

function logoutControl() {
  const status = h("small", { className: "error", role: "status" });
  return toolbar(button("退出", async event => {
    const trigger = event.currentTarget;
    trigger.disabled = true;
    try {
      await api("/auth/logout", { method: "POST" });
      await openUser(null);
    } catch (error) {
      status.textContent = error.message;
      trigger.disabled = false;
    }
  }), status);
}

function closeWork() {
  request?.abort();
  lesson?.dispose();
  lesson = undefined;
  work = undefined;
}

async function openUser(next) {
  identityCheck++;
  if (user?.id && user.id !== next?.id) {
    clearDrafts(user.id);
    clearFileShelves(user.id);
  }
  if (!next) clearDrafts();
  if (user?.id !== next?.id) {
    classes = [];
    classId = undefined;
  }
  closeWork();
  user = next;
  if (!user) return showLogin();
  if (user.must_change_password) return changePassword();
  const loadingUser = user;
  loginLayout(h("p", { role: "status" }, "正在载入工作台…"));
  try {
    await loadClasses();
    if (user !== loadingUser) return;
    renderShell();
  } catch (error) {
    if (user === loadingUser) loginLayout(note(error.message, true),
      button("重试加载工作台", () => openUser(loadingUser), true), logoutControl());
  }
}

async function loadClasses(preferred = classId) {
  const owner = user;
  const result = owner.role === "admin" ? [] : await all("/classes");
  if (owner !== user) return;
  classes = result;
  const selection = draft(owner.id, "selected-class");
  classId = classes.find(item => item.id === (preferred ?? selection.load()))?.id ?? classes[0]?.id;
  if (classId) selection.save(classId);
}

function selectedRoute() {
  const params = new URLSearchParams(location.hash.slice(1));
  const available = routes[user.role];
  const page = params.get("page");
  return {
    page: Object.hasOwn(available, page) ? page : Object.keys(available)[0],
    task: params.get("task"), student: params.get("student"), submission: params.get("submission"),
    session: params.get("session"), group: params.get("group"),
  };
}

function href(page, task, { student, submission, session, group } = {}) {
  const params = new URLSearchParams({ page });
  if (task) params.set("task", task);
  if (student) params.set("student", student);
  if (submission) params.set("submission", submission);
  if (session) params.set("session", session);
  if (group) params.set("group", group);
  return "#" + params.toString();
}

function renderShell() {
  closeWork();
  const nav = h("nav", { "aria-label": roles[user.role] + "工作区" },
    Object.entries(routes[user.role]).map(([page, [label]]) => h("a", { href: href(page) }, navIcon(page), h("span", {}, label))));
  const room = classes.find(item => item.id === classId);
  const switcher = user.role === "teacher" && classes.length
    ? reactTo(choice("classroom", classes.map(item => [item.id, item.name]), classId), value => {
      classId = value;
      draft(user.id, "selected-class").save(value);
      renderShell();
    }) : null;
  if (switcher) switcher.setAttribute("aria-label", "当前班级");
  const notice = h("div", { hidden: true });
  const page = h("div", { className: "page", tabIndex: -1 });
  work = { nav, page };
  const connection = h("p", { className: "connection-status", role: "status", hidden: navigator.onLine },
    "网络已断开。请保留当前页面，联网后可重试未完成的操作。");
  root.replaceChildren(h("a", { className: "skip-link", href: "#workspace",
    onclick: event => { event.preventDefault(); page.focus(); } }, "跳转到主要内容"),
    h("div", { className: "app" },
    h("aside", { className: "sidebar" }, brand(),
      h("p", { className: "nav-caption" }, roles[user.role] + "工作区"), nav,
      h("div", { className: "sidebar-note" }, h("small", {}, "当前空间"),
        h("strong", {}, room?.name ?? "平台管理"))),
    h("div", { className: "app-body" }, h("header", { className: "topbar" },
      h("div", { className: "workspace-switch" }, h("small", {}, user.role === "admin" ? "平台管理" : "当前班级"),
        switcher ?? h("strong", {}, room?.name ?? "同课工作台")),
      toolbar(tag(roles[user.role]), h("span", { className: "account-role", title: user.display_name }, user.display_name), logoutControl())),
    connection, h("main", { className: "workspace", id: "workspace" }, notice, page))));
  if (room && user.role === "student") lesson = classroomNotice(notice, room, user);
  renderPage();
}

async function renderPage(focus = false) {
  if (!work) return;
  request?.abort();
  request = new AbortController();
  const signal = request.signal;
  const account = user;
  const { nav, page: target } = work;
  const route = selectedRoute();
  const classroom = classes.find(item => item.id === classId);
  const [title, view] = routes[account.role][route.page];
  for (const link of nav.querySelectorAll("a")) {
    if (link.hash === href(route.page)) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = title + " · 同课";
  const status = h("p", { role: "status" }, "正在加载…");
  const content = h("div", { className: "stack" }, status);
  target.replaceChildren(h("header", { className: "page-head" }, h("h1", {}, title),
    h("p", {}, descriptions[route.page])), content);
  if (focus) target.focus();
  const ctx = {
    user: account, classroom, signal, task: route.task, student: route.student, submission: route.submission,
    session: route.session, group: route.group, href,
    link(page, text, task, target) { return h("a", { className: "btn", href: href(page, task, target) }, text); },
    all(resource, params) { return all(resource, params, signal); },
    reload: () => { if (!signal.aborted) renderPage(); },
    async reloadClasses(preferred) {
      if (account !== user || signal.aborted) return;
      await loadClasses(preferred);
      if (account === user && !signal.aborted) renderShell();
    },
  };
  try {
    const result = await view(ctx);
    if (!signal.aborted) content.replaceChildren(result);
  } catch (error) {
    if (!signal.aborted) content.replaceChildren(panel(note(error.message, true), toolbar(button("重试", () => renderPage()))));
  }
}

async function checkIdentity() {
  const check = ++identityCheck;
  try {
    const result = await api("/auth/me");
    if (check === identityCheck && (result.user.id !== user?.id ||
        result.user.must_change_password !== user?.must_change_password)) await openUser(result.user);
  } catch (error) {
    if (check !== identityCheck) return;
    if (error.status === 401) await openUser(null);
    else if (user === undefined) loginLayout(note(error.message, true), button("重试连接", checkIdentity, true));
  }
}
window.addEventListener("hashchange", () => renderPage(true));
window.addEventListener("tongke-session-changed", checkIdentity);
function updateConnection() {
  const status = document.querySelector(".connection-status");
  if (status) status.hidden = navigator.onLine;
}
window.addEventListener("offline", updateConnection);
window.addEventListener("online", () => { updateConnection(); if (user) checkIdentity(); });
document.addEventListener("visibilitychange", () => { if (user && !document.hidden) checkIdentity(); });
setInterval(() => { if (user && !document.hidden) checkIdentity(); }, 45000);
checkIdentity();
