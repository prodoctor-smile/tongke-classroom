import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, realpath, rm } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as sleep } from "node:timers/promises";
import { verify } from "./browser-flows.mjs";
import { verifyCapture } from "./browser-capture.mjs";

const web = dirname(fileURLToPath(import.meta.url));
const cwd = resolve(web, "..");
const tmp = await mkdtemp(join(web, ".t03-check-"));
const edge = process.env.TONGKE_TEST_BROWSER || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const children = [];
const capture = process.argv.includes("--p3");
const admin = { login: "t03admin", password: "T03-Acceptance-Password!" };

async function until(fn, message, timeout = 12000) {
  const deadline = Date.now() + timeout;
  let result;
  do {
    result = await fn();
    if (result) return result;
    await sleep(100);
  } while (Date.now() < deadline);
  throw new Error(message);
}

function launch(command, args) {
  const child = spawn(command, args, { cwd, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
  children.push(child);
  let output = "";
  child.on("error", error => { output += error.message; });
  child.stdout.on("data", bytes => { output += bytes; });
  child.stderr.on("data", bytes => { output += bytes; });
  return () => output;
}

function connect(url) {
  const socket = new WebSocket(url);
  const pending = new Map();
  const listeners = new Set();
  let next = 0;
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (!message.id) {
      for (const listener of listeners) listener(message);
      return;
    }
    const command = pending.get(message.id);
    if (!command) return;
    pending.delete(message.id);
    if (message.error) command.reject(new Error(message.error.message));
    else command.resolve(message.result);
  });
  return {
    ready: new Promise((accept, reject) => {
      socket.addEventListener("open", accept, { once: true });
      socket.addEventListener("error", reject, { once: true });
    }),
    send(method, params = {}, sessionId) {
      return new Promise((resolve, reject) => {
        const id = ++next;
        pending.set(id, { resolve, reject });
        socket.send(JSON.stringify({ id, method, params, sessionId }));
      });
    },
    listeners, close: () => socket.close(),
  };
}

async function tab(browser, origin, entry = "/") {
  const { browserContextId } = await browser.send("Target.createBrowserContext");
  const { targetId } = await browser.send("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await browser.send("Target.attachToTarget", { targetId, flatten: true });
  const send = (method, params) => browser.send(method, params, sessionId);
  async function evaluate(fn, ...args) {
    const result = await send("Runtime.evaluate", {
      expression: "(" + fn.toString() + ")(..." + JSON.stringify(args) + ")",
      awaitPromise: true, returnByValue: true, userGesture: true,
    });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
    return result.result.value;
  }
  const errors = [];
  const watch = event => {
    if (event.sessionId === sessionId && event.method === "Runtime.exceptionThrown") {
      errors.push(event.params.exceptionDetails.exception?.description ?? event.params.exceptionDetails.text);
    }
    if (event.sessionId === sessionId && event.method === "Page.javascriptDialogOpening") {
      send("Page.handleJavaScriptDialog", { accept: true }).catch(error => errors.push(error.message));
    }
  };
  browser.listeners.add(watch);
  await send("Page.enable");
  await send("Runtime.enable");
  const navigate = path => send("Page.navigate", { url: origin + path });
  await navigate(entry);

  return {
    navigate, evaluate, send, errors, sessionId,
    async wait(text) {
      try {
        await until(() => evaluate(value => document.body?.innerText.includes(value), text), "页面未显示 " + text);
      } catch (error) {
        const hints = await evaluate(() => [
          ...[...document.querySelectorAll(".error")].map(item => item.innerText),
          ...[...document.querySelectorAll("input:invalid,select:invalid,textarea:invalid")]
            .filter(item => item.getClientRects().length && !item.closest("details:not([open])"))
            .map(item => item.name + " " + item.validationMessage),
        ]);
        throw new Error(error.message + (hints.length ? " · " + hints.join(" / ") : ""));
      }
    },
    async click(text, selector = "button,a,summary") {
      await until(() => evaluate((label, selectors) => {
        const candidates = [...document.querySelectorAll(selectors)];
        const target = candidates.find(item => item.textContent.trim() === label && !item.disabled &&
          item.getClientRects().length && (item.tagName === "SUMMARY" ? !item.parentElement.parentElement.closest("details:not([open])")
            : !item.closest("details:not([open])")));
        if (!target) return false;
        target.click();
        return true;
      }, text, selector), "找不到可点击控件 " + text);
    },
    async fill(name, value, nth = 0) {
      await until(() => evaluate((name, value, nth) => {
        const input = [...document.getElementsByName(name)].filter(item =>
          item.getClientRects().length && !item.closest("details:not([open])"))[nth];
        if (!input || input.disabled) return false;
        input.value = value;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      }, name, value, nth), "找不到输入项 " + name);
    },
    async file(name, localPath) {
      const { root } = await send("DOM.getDocument");
      const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: 'input[name="' + name + '"]' });
      assert.ok(nodeId);
      await send("DOM.setFileInputFiles", { nodeId, files: [localPath] });
    },
    async temporaryPassword() {
      await this.wait("临时密码");
      return evaluate(() => [...document.querySelectorAll(".notice code")].at(-1).textContent);
    },
    async status(path, options) {
      return evaluate(async (path, opts) => (await fetch("/api/v1" + path, opts)).status, path, options);
    },
    async json(path) {
      return evaluate(async path => (await fetch("/api/v1" + path)).json(), path);
    },
  };
}

let browser;
try {
  const data = join(tmp, "server");
  const init = spawnSync("python", ["-X", "utf8", "-B", "-m", "backend.core", "--data-dir", data,
    "init-admin", "--login", admin.login, "--name", "验收管理员", "--password-stdin"], {
    cwd, input: admin.password + "\n", encoding: "utf8", windowsHide: true,
  });
  assert.equal(init.status, 0, init.stderr);
  const serverOutput = launch("python", ["-X", "utf8", "-B", "-m", "web.serve", "--data-dir", data, "--port", "0"]);
  const port = await until(() => serverOutput().match(/127\.0\.0\.1:(\d+)\//)?.[1], "同源服务启动失败");
  const origin = "http://127.0.0.1:" + port;
  const profile = join(tmp, "edge");
  const browserOutput = launch(edge, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + profile,
    "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
    ...(capture ? ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] : []), "about:blank"]);
  const endpoint = await until(async () => {
    const file = await readFile(join(profile, "DevToolsActivePort"), "utf8").catch(() => "");
    const [port, endpoint] = file.trim().split(/\r?\n/);
    if (port && endpoint) return "ws://127.0.0.1:" + port + endpoint;
    return browserOutput().match(/DevTools listening on (ws:\/\/[^\s]+)/)?.[1];
  }, "Edge 无头浏览器启动失败");
  browser = connect(endpoint);
  await browser.ready;
  const fixture = await verify({ admin, tmp, browser, until, exerciseReview: !capture, open: path => tab(browser, origin, path) });
  if (capture) await verifyCapture({ ...fixture, browser, until });
} finally {
  if (browser) {
    await Promise.race([browser.send("Browser.close").catch(() => {}), sleep(1000)]);
    browser.close();
  }
  for (const child of children.reverse()) {
    if (child.exitCode === null && child.signalCode === null && child.pid) {
      const closed = once(child, "exit");
      child.kill();
      await Promise.race([closed, sleep(1500)]);
    }
  }
  const absoluteTmp = await realpath(tmp);
  const absoluteWeb = await realpath(web);
  assert.equal(dirname(absoluteTmp), absoluteWeb);
  assert.ok(absoluteTmp.slice(absoluteWeb.length + 1).startsWith(".t03-check-"));
  try { await rm(absoluteTmp, { recursive: true, force: true, maxRetries: 8, retryDelay: 350 }); }
  catch (error) { process.stderr.write("验收临时目录清理失败 " + error.message + "\n"); }
}
