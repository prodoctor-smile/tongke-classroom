import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";

const lessonId = "00000000-0000-4000-8000-000000000030";
const flash = "同课 T03 隔离验收附件";
const ownWork = "纸桥一组的个人作业";
const secretFeedback = "这条是仅自己可见的学习感受";
const sharedFeedback = "这条只分享给协作教师";

async function login(tab, login, password, replacement) {
  await tab.wait("登录课堂工作台");
  await tab.fill("login", login);
  await tab.fill("password", password);
  await tab.click("登录");
  if (replacement) {
    await tab.wait("设置新密码");
    await tab.fill("current_password", password);
    await tab.fill("new_password", replacement);
    await tab.fill("confirm", replacement);
    await tab.click("设置密码");
  }
}

async function first(tab, path) {
  const { items } = await tab.json(path);
  assert.ok(items.length, "资源为空 " + path);
  return items[0];
}

async function fillAccount(tab, login, display) {
  await tab.fill("login", login);
  await tab.fill("display_name", display);
}

async function checkbox(tab, name, value) {
  assert.ok(await tab.evaluate((name, value) => {
    const target = [...document.getElementsByName(name)].find(item => item.value === value);
    if (!target || !target.getClientRects().length) return false;
    target.click();
    return true;
  }, name, value), "找不到复选框 " + name);
}

async function route(tab, name, h1) {
  await tab.click(name, "nav a");
  await tab.wait(h1 ?? name);
}

function fixtures(browser, tab, groupId) {
  const state = { lesson: null, uploadKeys: [], failedUpload: false, errors: [] };
  const listener = async event => {
    if (event.sessionId !== tab.sessionId || event.method !== "Fetch.requestPaused") return;
    const { requestId, request } = event.params;
    const url = new URL(request.url);
    const fulfill = (responseCode, payload) => tab.send("Fetch.fulfillRequest", {
      requestId, responseCode, responseHeaders: [{ name: "Content-Type", value: "application/json" }],
      body: Buffer.from(JSON.stringify(payload)).toString("base64"),
    });
    try {
      if (url.pathname === "/api/v1/files" && request.method === "POST") {
        state.uploadKeys.push(Object.entries(request.headers).find(([key]) => key.toLowerCase() === "idempotency-key")?.[1]);
        if (!state.failedUpload) {
          state.failedUpload = true;
          return await fulfill(503, { error: { code: "SERVICE_BUSY", message: "验收注入的临时上传失败" } });
        }
        if (state.holdUpload) {
          state.resumeUpload = () => tab.send("Fetch.continueRequest", { requestId });
          return;
        }
      }
      // This fixture exercises DOM isolation only. All P1/P2 resources use the real server.
      if (state.lesson && url.pathname.startsWith("/api/v1/sessions")) {
        const record = { id: lessonId, status: state.lesson, mode: "audio",
          scheduled_start_at: "2026-11-23T02:29:00Z", scheduled_end_at: "2026-11-23T02:31:00Z",
          group_statuses: [{ group_id: groupId, device_status: state.lesson === "ended" ? "stopped" : "ready" }] };
        return await fulfill(200, url.pathname.endsWith(lessonId)
          ? { session: record, server_now: "2026-11-23T02:30:00Z" }
          : { items: [record], total: 1 });
      }
      await tab.send("Fetch.continueRequest", { requestId });
    } catch (error) { state.errors.push(error.message); }
  };
  browser.listeners.add(listener);
  return Object.assign(state, {
    async enable() {
      await tab.send("Fetch.enable", { patterns: [{ urlPattern: "*/api/v1/files?*" }, { urlPattern: "*/api/v1/sessions*" }] });
    },
    async dispose() {
      await tab.send("Fetch.disable");
      browser.listeners.delete(listener);
    },
  });
}

export async function verify({ admin, tmp, open, browser, until, exerciseReview = false }) {
  const administrator = await open("/admin.html");
  const teacherA = await open("/teacher.html");
  const teacherB = await open("/teacher.html");
  const studentA = await open("/student.html");
  const studentB = await open("/admin.html");
  const replacement = "T03-Changed-Password!";
  await login(administrator, admin.login, admin.password);
  await administrator.wait("教师账号与额度");
  await administrator.fill("teacher_limit", "3");
  await administrator.click("保存额度");
  await administrator.wait("教师账号 0 / 3");
  await fillAccount(administrator, "t03teacher.a", "验收教师甲");
  await administrator.click("创建教师");
  const teacherPassA = await administrator.temporaryPassword();
  await administrator.click("已记录，关闭");
  await fillAccount(administrator, "t03teacher.b", "验收教师乙");
  await administrator.click("创建教师");
  const teacherPassB = await administrator.temporaryPassword();
  await administrator.click("已记录，关闭");
  await administrator.wait("教师账号 2 / 3");

  await login(teacherA, "t03teacher.a", teacherPassA, replacement);
  await teacherA.wait("班级工作区");
  await teacherA.click("创建班级", "summary");
  await teacherA.fill("name", "T03 验收班");
  await teacherA.click("创建班级", "button");
  await teacherA.wait("添加小组");
  for (const name of ["纸桥一组", "纸桥二组"]) {
    await teacherA.click("添加小组", "summary");
    await teacherA.fill("name", name);
    await teacherA.click("添加小组", "button");
    await teacherA.wait(name);
  }
  const room = await first(teacherA, "/classes");
  const { items: groups } = await teacherA.json("/classes/" + room.id + "/groups");
  async function createStudent(username, name, group) {
    await fillAccount(teacherA, username, name);
    await teacherA.fill("group_id", group.id);
    await teacherA.click("创建学生");
    const password = await teacherA.temporaryPassword();
    await teacherA.click("已记录，关闭");
    return password;
  }
  await teacherA.click("学生开户", "summary");
  const studentPassA = await createStudent("t03student.a", "验收学生甲", groups[0]);
  const studentPassB = await createStudent("t03student.b", "验收学生乙", groups[1]);

  await login(teacherB, "t03teacher.b", teacherPassB, replacement);
  await teacherB.wait("班级工作区");
  assert.equal((await teacherB.json("/classes")).total, 0);
  await route(teacherA, "教师邀请");
  const candidate = await first(teacherA, "/classes/" + room.id + "/invite-candidates");
  await teacherA.fill("teacher_id", candidate.id);
  await teacherA.click("发送邀请");
  await teacherA.wait("已发出");
  await route(teacherB, "教师邀请");
  await teacherB.click("接受邀请");
  await teacherB.wait("已接受");
  assert.equal((await first(teacherB, "/classes")).membership, "collaborator");
  assert.equal(await teacherB.status("/classes/" + room.id + "/groups", { method: "POST",
    headers: { "Content-Type": "application/json" }, body: '{"name":"协作越权组"}' }), 403);
  console.log("通过 P1 三端登录、首次改密、管理员额度、两组学生开户及教师邀请");

  await route(teacherA, "项目任务");
  await teacherA.click("填写任务与评分维度", "summary");
  await teacherA.fill("title", "纸桥承重挑战");
  await teacherA.fill("description", "比较同样长度的两种纸桥结构。");
  await teacherA.fill("dimension_name", "证据与说明");
  await teacherA.fill("dimension_max", "10");
  await teacherA.click("保存任务草稿");
  await teacherA.click("发布任务");
  await teacherA.wait("已发布");
  const task = await first(teacherA, "/tasks?class_id=" + room.id);

  await login(studentA, "t03student.a", studentPassA, replacement);
  await studentA.wait("纸桥承重挑战");
  await login(studentB, "t03student.b", studentPassB, replacement);
  await studentB.wait("纸桥承重挑战");
  assert.equal(await studentB.status("/admin/teachers"), 403);
  assert.equal(await studentB.status("/classes/" + room.id + "/students"), 403);
  assert.equal(await studentB.status("/auth/register", { method: "POST",
    headers: { "Content-Type": "application/json" }, body: "{}" }), 404);
  assert.equal(await studentB.evaluate(() => Boolean(document.querySelector('nav a[href="#page=accounts"]'))), false);
  await studentA.click("提交本任务作业");
  await studentA.fill("title", ownWork);
  await studentA.fill("text", "三角形结构分散了负荷。");
  await studentA.send("Page.reload");
  await until(() => studentA.evaluate(text => document.querySelector('input[name="title"]')?.value === text, ownWork), "刷新后未恢复作业草稿");
  const fixture = fixtures(browser, studentA, groups[0].id);
  await fixture.enable();
  const attachment = join(tmp, "synthetic.txt");
  await writeFile(attachment, flash, "utf8");
  await studentA.file("attachments", attachment);
  await studentA.click("上传");
  await studentA.wait("验收注入的临时上传失败");
  fixture.holdUpload = true;
  await studentA.click("重试上传");
  await until(() => fixture.resumeUpload, "未拦截到重试上传请求");
  await route(studentA, "我的成绩");
  await studentA.wait("暂无已发布成绩");
  fixture.holdUpload = false;
  await fixture.resumeUpload();
  await until(() => studentA.evaluate(() => Object.keys(sessionStorage)
    .some(key => key.includes(":submission:") && JSON.parse(sessionStorage.getItem(key)).files?.length === 1)),
    "离开编辑页后上传回执未存入草稿");
  await route(studentA, "作业提交");
  await studentA.wait("synthetic.txt 已上传");
  assert.ok(fixture.uploadKeys[0]);
  assert.deepEqual(fixture.uploadKeys, [fixture.uploadKeys[0], fixture.uploadKeys[0]]);
  fixture.lesson = "running";
  await studentA.evaluate(() => window.dispatchEvent(new Event("online")));
  await studentA.wait("课堂进行中");
  await studentA.evaluate(() => {
    window.t03FormInput = document.querySelector("textarea[name=text]");
    window.t03FormInput.focus();
  });
  fixture.lesson = "ended";
  await studentA.wait("课堂已结束");
  assert.equal(await studentA.evaluate(() => window.t03FormInput === document.activeElement &&
    window.t03FormInput.isConnected && window.t03FormInput.value === "三角形结构分散了负荷。"), true);
  await studentA.click("提交作业");
  const work = await until(async () => (await studentA.json("/submissions?task_id=" + task.id)).items[0],
    "提交未写入服务器");
  assert.equal(work.title, ownWork);
  assert.equal(work.file_ids.length, 1);
  const filePath = "/files/" + work.file_ids[0] + "/content";
  const fileResult = await studentA.evaluate(async path => {
    const online = await fetch("/api/v1" + path);
    const download = await fetch("/api/v1" + path + "?download=1");
    return [await online.text(), online.headers.get("content-disposition"), download.headers.get("content-disposition")];
  }, filePath);
  assert.equal(fileResult[0], flash);
  assert.match(fileResult[1], /^inline/);
  assert.match(fileResult[2], /^attachment/);
  assert.equal(await studentB.status("/submissions/" + work.id), 404);
  assert.equal(await studentB.status(filePath), 404);
  assert.equal((await studentB.json("/submissions?task_id=" + task.id)).total, 0);
  await studentA.wait("我的提交记录");
  await fixture.dispose();
  assert.deepEqual(fixture.errors, []);
  console.log("通过 P2 文件失败重试、切页上传回执、同幂等键、本人提交隔离、在线浏览与下载。课堂状态变化使用独立夹具验证草稿和焦点");

  await route(teacherA, "人工评分");
  const studentAId = (await studentA.json("/auth/me")).user.id;
  await teacherA.fill("student", studentAId);
  await teacherA.wait("验收学生甲 · 人工评分");
  const dimension = task.rubric.dimensions[0];
  await teacherA.fill(dimension.id, "8");
  await teacherA.fill("comment", "建议继续记录不同负荷下的变形。");
  await teacherA.click("保存评分草稿");
  await teacherA.wait("评分草稿已保存");
  await route(studentA, "我的成绩");
  await studentA.wait("暂无已发布成绩");
  await teacherA.click("确认发布成绩");
  await teacherA.wait("已发布 · 8 分");
  await studentA.send("Page.reload");
  await studentA.wait("8 分");
  await route(studentB, "我的成绩");
  await studentB.wait("暂无已发布成绩");
  await route(studentA, "我的画像");
  await studentA.wait("过程与贡献记录");
  await studentA.wait("建议继续记录不同负荷下的变形");

  await route(studentA, "额外反馈");
  await studentA.fill("text", secretFeedback);
  await studentA.click("保存反馈");
  await studentA.wait(secretFeedback);
  await studentA.fill("text", sharedFeedback);
  await studentA.fill("sharing", "selected_teachers");
  await checkbox(studentA, "recipient_teacher_ids", candidate.id);
  await studentA.click("保存反馈");
  await studentA.wait(sharedFeedback);
  await route(teacherB, "学生反馈");
  await teacherB.wait(sharedFeedback);
  assert.equal(await teacherB.evaluate(text => document.body.innerText.includes(text), secretFeedback), false);
  await teacherB.click("记录跟进", "summary");
  await teacherB.fill("follow_up", "可在下一节课一起核对分工。");
  await teacherB.click("保存跟进");
  await teacherB.wait("可在下一节课一起核对分工。");
  await route(teacherA, "学生反馈");
  await teacherA.wait("暂无定向分享给你的反馈");
  assert.equal((await studentB.json("/feedback?class_id=" + room.id)).total, 0);
  await studentA.send("Page.reload");
  await studentA.wait("可在下一节课一起核对分工。");
  await studentA.click("调整分享范围", "summary");
  await studentA.fill("sharing", "private", 1);
  await studentA.click("保存分享范围");
  await until(async () => (await teacherB.json("/feedback?class_id=" + room.id)).total === 0, "撤回后接收范围仍可见");
  await route(teacherA, "课堂报告");
  await teacherA.wait("1 条已发布成绩");

  await studentA.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 800, deviceScaleFactor: 1, mobile: true });
  await route(studentA, "我的任务");
  await studentA.wait("纸桥承重挑战");
  assert.equal(await studentA.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, "窄屏页面溢出");
  if (exerciseReview) await verifyReview({ teacher: teacherA, student: studentA, other: studentB, room, task });
  for (const tab of [administrator, teacherA, teacherB, studentA, studentB]) assert.deepEqual(tab.errors, []);
  console.log("通过 P2 人工草稿不可见、发布后本人可见、画像、定向／私密反馈、报告及 390 px 窄屏");
  return { administrator, teacherA, teacherB, studentA, studentB, room, task, groups };
}

async function post(tab, path, body, status, key) {
  const result = await tab.evaluate(async (resource, data, idempotency) => {
    const response = await fetch("/api/v1" + resource, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(idempotency ? { "Idempotency-Key": idempotency } : {}),
      },
      body: JSON.stringify(data),
    });
    return { status: response.status, data: await response.json() };
  }, path, body, key);
  assert.equal(result.status, status, path);
  return result.data;
}

async function openVersions(tab, label) {
  const opened = await tab.evaluate(prefix => {
    const heading = [...document.querySelectorAll("details > summary")].find(item => item.textContent.startsWith(prefix));
    if (!heading) return false;
    heading.parentElement.open = true;
    for (const version of heading.parentElement.querySelectorAll("details")) version.open = true;
    return true;
  }, label);
  assert.equal(opened, true);
}

async function progressCard(teacher, name) {
  return teacher.evaluate(name => {
    const title = [...document.querySelectorAll("main h2")].find(item => item.textContent === name);
    const card = title?.parentElement;
    return card ? {
      text: card.innerText.replace(/\s+/g, " "),
      rows: [...card.querySelectorAll("tbody tr")].map(row => row.innerText.replace(/\s+/g, " ")),
      links: [...card.querySelectorAll("tbody a")].map(link => link.hash),
    } : null;
  }, name);
}

async function verifyReview({ teacher, student, other, room, task }) {
  const evidence = "第一版保存的历史贡献证据";
  const title = "历史贡献验收作品";
  const firstVersion = {
    title, stage: "design", text: "第一版方案", file_ids: [],
    contributions: [{ collaborator_ids: [], stage: "design", text: evidence, file_id: null, occurred_at: "2026-11-23T00:00:00Z" }],
  };
  const { submission: made } = await post(student, "/submissions", { task_id: task.id, ...firstVersion }, 201, "t03-review-first");
  await post(student, "/submissions", {
    task_id: task.id, ...firstVersion, title: "同一项目的另一份作业", stage: "implementation", contributions: [],
  }, 201, "t03-review-additional");
  const { version: latest } = await post(student, "/submissions/" + made.id + "/versions",
    { ...firstVersion, stage: "presentation", text: "无新增贡献的第二版", contributions: [] }, 201, "t03-review-version");
  assert.equal(await other.status("/submissions/" + made.id), 404);

  await other.navigate("/#page=grades");
  await other.wait("参与项目数 0");
  await other.wait("已评定项目数 0");
  await student.navigate("/#page=grades");
  await student.wait("参与项目数 1");
  await student.wait("已评定项目数 1");

  await teacher.navigate("/#page=reports&task=" + task.id);
  await teacher.wait("3 份提交");
  const who = (await student.json("/auth/me")).user;
  const groupA = await progressCard(teacher, "纸桥一组");
  const groupB = await progressCard(teacher, "纸桥二组");
  const updated = await teacher.evaluate(value => new Date(value).toLocaleString("zh-CN", { hour12: false }), latest.created_at);
  assert.match(groupA.text, /已提交 1 人.*未提交 0 人.*本组最近提交阶段 成果展示/);
  assert.equal(groupA.rows.length, 1);
  assert.ok(groupA.rows[0].includes("验收学生甲 成果展示 " + updated));
  assert.match(groupB.text, /已提交 0 人.*未提交 1 人/);
  assert.equal(groupB.rows.length, 1);
  assert.match(groupB.rows[0], /验收学生乙 未提交/);
  assert.deepEqual(groupB.links, []);
  const target = Object.fromEntries(new URLSearchParams(groupA.links[0].slice(1)));
  assert.deepEqual(target, { page: "grading", task: task.id, student: who.id, submission: made.id });

  await teacher.click("查看提交与版本", "main table a");
  await teacher.wait("查看作品 · " + title);
  assert.equal(await teacher.evaluate(label => [...document.querySelectorAll("details[open] > summary")]
    .some(item => item.textContent === label), "查看作品 · " + title), true);
  await openVersions(teacher, "查看作品 · " + title);
  await teacher.wait(evidence);
  await teacher.wait("本版没有贡献记录。");
  await teacher.click("确认此贡献");
  await teacher.wait("撤销确认");
  const detail = await teacher.json("/submissions/" + made.id);
  assert.equal(detail.versions[0].contributions[0].confirmed, true);
  assert.deepEqual(detail.versions[1].contributions, []);
  await teacher.send("Page.reload");
  await teacher.wait("查看作品 · " + title);
  await openVersions(teacher, "查看作品 · " + title);
  await teacher.wait("撤销确认");

  await student.navigate("/#page=submissions&task=" + task.id);
  await student.wait(title);
  await openVersions(student, title);
  await student.wait(evidence);
  await student.wait("教师已确认");
  await student.navigate("/#page=profile");
  await student.wait("过程与贡献记录");
  await openVersions(student, task.title);
  await student.wait(evidence);
  assert.equal(await student.evaluate(text => document.body.innerText.split(text).length - 1, evidence), 1);

  const assigned = (await teacher.json("/classes/" + room.id + "/groups")).items.find(group => group.name === "纸桥一组");
  const { task: second } = await post(teacher, "/tasks", {
    class_id: room.id, title: "只分配给纸桥一组", description: "复验按组分配", due_at: null,
    group_ids: [assigned.id], material_file_ids: [], rubric: { dimensions: [{ name: "过程", max_score: 10 }] },
  }, 201);
  await post(teacher, "/tasks/" + second.id + "/publish", {}, 200);
  await post(student, "/submissions", { task_id: second.id, ...firstVersion,
    title: "另一项目的提交", contributions: [] }, 201, "t03-review-second-project");
  await teacher.navigate("/#page=reports&task=" + second.id);
  await teacher.wait("1 份提交");
  assert.match((await progressCard(teacher, "纸桥一组")).text, /已提交 1 人.*未提交 0 人/);
  assert.equal(await progressCard(teacher, "纸桥二组"), null);
  await student.navigate("/#page=grades");
  await student.wait("参与项目数 2");
  await student.wait("已评定项目数 1");
  console.log("通过 T03 退改回归：历史贡献的教师确认和刷新持久、学生历史及画像去重、项目数、小组进度和作品追溯");
}

