import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, realpath, rm } from "node:fs/promises";
import { basename, dirname, join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const project = resolve(here, "../..");
const temporary = await mkdtemp(join(here, ".t05-browser-"));
const data = join(temporary, "data");
const profile = join(temporary, "edge");
const browserPath = process.env.TONGKE_TEST_BROWSER ||
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const processes = [];
let socket, origin, next = 0;
const pending = new Map();

async function until(check, label, timeout = 15000) {
  const deadline = performance.now() + timeout;
  do {
    const result = await check();
    if (result) return result;
    await sleep(150);
  } while (performance.now() < deadline);
  throw new Error(label);
}

function launch(program, args) {
  const child = spawn(program, args, { cwd: project, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  processes.push(child);
  let output = "";
  child.stdout.on("data", data => { output += data; });
  child.stderr.on("data", data => { output += data; });
  child.on("error", error => { output += error.message; });
  return () => {
    if (child.exitCode !== null) throw new Error(output);
    return output;
  };
}

async function call(method, params = {}, sessionId) {
  const id = ++next;
  return new Promise((accept, reject) => {
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(new Error("Browser command timed out: " + method));
    }, 5000);
    pending.set(id, reply => {
      clearTimeout(timeout);
      if (reply.error) reject(new Error(reply.error.message));
      else accept(reply.result);
    });
    socket.send(JSON.stringify({ id, method, params, sessionId }));
  });
}

async function login(credentials, kind, name) {
  const login = "demo." + kind + "." + name;
  async function api(path, method = "GET", data) {
    const response = await fetch(origin + "/api/v1" + path, {
      method, headers: { "Content-Type": "application/json", Cookie: cookie, Origin: origin },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    assert.ok(response.ok, method + " " + path + ": " + response.status);
    if (response.headers.has("set-cookie")) cookie = response.headers.get("set-cookie").split(";")[0];
    return response.json();
  }
  let cookie = "";
  const password = credentials.get(login);
  assert.ok(password);
  const { user } = await api("/auth/login", "POST", { login, password });
  if (user.must_change_password) {
    await api("/auth/change-password", "POST", {
      current_password: password, new_password: crypto.randomUUID(),
    });
  }
  return { user, cookie, api };
}

async function page(auth, path) {
  const { browserContextId } = await call("Target.createBrowserContext");
  const { targetId } = await call("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await call("Target.attachToTarget", { targetId, flatten: true });
  const send = (method, params) => call(method, params, sessionId);
  const [name, value] = auth.cookie.split("=");
  assert.ok((await send("Network.setCookie", { name, value, url: origin, httpOnly: true })).success);
  await send("Page.navigate", { url: origin + path });
  const evaluate = async (fn, ...args) => {
    const response = await send("Runtime.evaluate", {
      expression: "(" + fn.toString() + ")(..." + JSON.stringify(args) + ")",
      returnByValue: true, userGesture: true,
    });
    if (response.exceptionDetails) throw new Error(response.exceptionDetails.text);
    return response.result.value;
  };
  return {
    evaluate,
    wait: (text, timeout) => until(() => evaluate(t => document.body?.innerText.includes(t), text), text, timeout),
    authorize: () => until(() => evaluate(() => {
      const button = [...document.querySelectorAll("button")].find(button =>
        button.textContent === "授权本组采集设备" && !button.disabled && !button.hidden);
      button?.click();
      return Boolean(button);
    }), "Group did not offer device authorization"),
  };
}

try {
  const initialized = spawnSync("python", ["-X", "utf8", "-B", "-m", "ops.demo", "--data-dir", data],
    { cwd: project, encoding: "utf8", timeout: 45000, windowsHide: true });
  assert.equal(initialized.status, 0, initialized.stderr);
  const credentials = new Map(initialized.stdout.trimEnd().split(/\r?\n/).slice(1).map(line => line.split("\t")));
  const server = launch("python", ["-X", "utf8", "-B", "-m", "web.serve", "--data-dir", data, "--port", "0"]);
  origin = await until(() => server().match(/http:\/\/127\.0\.0\.1:\d+/)?.[0], "Local web service did not start");
  launch(browserPath, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + profile,
    "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "about:blank"]);
  const endpoint = await until(async () => {
    const info = await readFile(join(profile, "DevToolsActivePort"), "utf8").catch(() => "");
    const [port, path] = info.trim().split(/\r?\n/);
    return port && path && "ws://127.0.0.1:" + port + path;
  }, "Browser did not start");
  socket = new WebSocket(endpoint);
  await once(socket, "open");
  socket.addEventListener("message", ({ data }) => {
    const reply = JSON.parse(data);
    const resolve = pending.get(reply.id);
    pending.delete(reply.id);
    resolve?.(reply);
  });

  const [teacher, a, b] = await Promise.all([
    login(credentials, "teacher", "a"), login(credentials, "student", "a1"), login(credentials, "student", "b1"),
  ]);
  const { id: classId } = (await teacher.api("/classes")).items[0];
  const { task } = await teacher.api("/tasks", "POST", {
    class_id: classId, title: "Synthetic deadline", description: "P4 browser regression",
    due_at: null, group_ids: [], material_file_ids: [],
    rubric: { dimensions: [{ name: "Evidence", max_score: 10 }] },
  });
  await teacher.api("/tasks/" + task.id + "/publish", "POST", {});
  const grading = await page(teacher, "/teacher.html#page=grading&task=" + task.id + "&student=" + a.user.id);
  const one = await page(a, "/student.html");
  const two = await page(b, "/student.html");
  await Promise.all([one.wait("我的任务"), two.wait("我的任务")]);
  await two.evaluate(offset => {
    const NativeDate = Date;
    window.Date = class extends NativeDate {
      constructor(...args) { super(...(args.length ? args : [NativeDate.now() + offset])); }
      static now() { return NativeDate.now() + offset; }
    };
  }, 7200000);
  await grading.wait("保存评分草稿");
  await grading.evaluate(scoreName => {
    const field = document.querySelector('textarea[name="comment"]');
    field.value = "T05 unsaved teacher note";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    const score = document.getElementsByName(scoreName)[0];
    score.value = "7";
    score.dispatchEvent(new Event("input", { bubbles: true }));
    field.focus();
    window.t05Field = field;
  }, task.rubric.dimensions[0].id);
  const { server_now: serverNow } = await teacher.api("/health");
  const now = Date.parse(serverNow);
  const clockDelta = (await two.evaluate(() => Date.now())) - now;
  assert.ok(Math.abs(clockDelta - 7200000) < 3000, "Unexpected page-clock offset: " + clockDelta);
  const { session } = await teacher.api("/sessions", "POST", {
    class_id: classId, task_id: task.id, group_ids: [], mode: "audio", auto_start: true,
    scheduled_start_at: new Date(now + 10000).toISOString(),
    scheduled_end_at: new Date(now + 29000).toISOString(), time_zone: "UTC",
  });
  await Promise.all([one.wait("已预约"), two.wait("已预约")]);
  await Promise.all([one.authorize(), two.authorize()]);
  await Promise.all([one.wait("本机正在录制"), two.wait("本机正在录制")]);
  await Promise.all([one.wait("距截止"), two.wait("距截止")]);
  await Promise.all([one.wait("课堂已结束", 35000), two.wait("课堂已结束", 35000)]);
  assert.equal(await grading.evaluate(() => window.t05Field.isConnected &&
    document.activeElement === window.t05Field && window.t05Field.value === "T05 unsaved teacher note"), true);
  await grading.evaluate(() => window.t05Field.form.requestSubmit());
  await grading.wait("服务器草稿");
  const { items: grades } = await teacher.api("/assessments?task_id=" + task.id + "&student_id=" + a.user.id);
  assert.equal(grades[0].comment, "T05 unsaved teacher note");
  assert.equal(grades[0].total_score, 7);

  const endpointFor = "/sessions/" + session.id;
  const final = await until(async () => {
    const { session: current } = await teacher.api(endpointFor);
    if (current.group_statuses.every(group => group.upload_status === "complete")) return current;
  }, "Both groups did not finalize recordings", 20000);
  assert.equal(final.ended_at, final.scheduled_end_at);
  assert.equal(final.group_statuses.length, 2);
  assert.ok(final.group_statuses.every(group => group.received_count > 1));
  for (const group of final.group_statuses) {
    const response = await fetch(origin + "/api/v1" + endpointFor + "/groups/" + group.group_id + "/recording",
      { headers: { Cookie: teacher.cookie, Range: "bytes=0-63" } });
    assert.equal(response.status, 206);
    assert.equal((await response.arrayBuffer()).byteLength, 64);
  }
  console.log("PASS two synthetic browser groups record and finalize; two-hour page-clock skew; server deadline; focused teacher grading form survives and saves");
} finally {
  if (socket?.readyState === WebSocket.OPEN) {
    await Promise.race([call("Browser.close").catch(() => {}), sleep(1000)]);
    socket.close();
  }
  for (const child of processes.reverse()) {
    if (child.exitCode === null && child.signalCode === null && child.pid) {
      const exited = once(child, "exit");
      child.kill();
      await Promise.race([exited, sleep(1500)]);
    }
  }
  const absolute = await realpath(temporary);
  assert.equal(dirname(absolute), await realpath(here));
  assert.ok(basename(absolute).startsWith(".t05-browser-"));
  await rm(absolute, { recursive: true, force: true, maxRetries: 8, retryDelay: 350 });
}
