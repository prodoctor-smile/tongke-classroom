import assert from "node:assert/strict";

const offline = { offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0 };
const online = { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 };

async function schedule(teacher, task, startAfter, endAfter, auto = false, mode = "audio") {
  const spans = await teacher.evaluate((start, end) => {
    const local = offset => {
      const date = new Date(Date.now() + offset);
      return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
    };
    return [local(start), local(end)];
  }, startAfter, endAfter);
  await teacher.fill("lesson_task", task.id);
  await teacher.fill("lesson_mode", mode);
  await teacher.fill("lesson_start", spans[0]);
  await teacher.fill("lesson_end", spans[1]);
  await teacher.evaluate(checked => {
    const control = document.querySelector('input[name="lesson_auto"]');
    control.checked = checked;
    control.dispatchEvent(new Event("change", { bubbles: true }));
  }, auto);
  const previous = await teacher.evaluate(() => new URLSearchParams(location.hash.slice(1)).get("session"));
  await teacher.click("保存课堂安排");
  await teacher.wait("课堂会话");
  return { previous };
}

function blockSegments(browser, student) {
  const listener = event => {
    if (event.sessionId !== student.sessionId || event.method !== "Fetch.requestPaused") return;
    student.send("Fetch.fulfillRequest", { requestId: event.params.requestId, responseCode: 503,
      responseHeaders: [{ name: "Content-Type", value: "application/json" }],
      body: Buffer.from(JSON.stringify({ error: { code: "SERVICE_BUSY", message: "测试阻断分片回执" } })).toString("base64"),
    }).catch(() => {});
  };
  return {
    async enable() {
      browser.listeners.add(listener);
      await student.send("Fetch.enable", { patterns: [{ urlPattern: "*/api/v1/sessions/*/groups/*/segments/*" }] });
    },
    async dispose() {
      await student.send("Fetch.disable");
      browser.listeners.delete(listener);
    },
  };
}

async function diagnose(tab) {
  return tab.evaluate(() => document.querySelector(".notice")?.innerText ?? "");
}

async function failMediaRead(browser, teacher, groupPath) {
  const listener = event => {
    if (event.sessionId !== teacher.sessionId || event.method !== "Fetch.requestPaused") return;
    teacher.send("Fetch.fulfillRequest", { requestId: event.params.requestId, responseCode: 503,
      responseHeaders: [{ name: "Content-Type", value: "application/json" }],
      body: Buffer.from(JSON.stringify({ error: { code: "SERVICE_BUSY", message: "测试媒体暂不可读" } })).toString("base64"),
    }).catch(() => {});
  };
  browser.listeners.add(listener);
  try {
    await teacher.send("Fetch.enable", { patterns: [{ urlPattern: "*/api/v1" + groupPath + "/segments?*" }] });
    await teacher.click("读取最新档案");
    await teacher.wait("测试媒体暂不可读");
    await teacher.wait("此段暂不可定位回放");
  } finally {
    await teacher.send("Fetch.disable");
    browser.listeners.delete(listener);
  }
  await teacher.click("重试读取媒体");
  await teacher.wait("从此段播放");
}

async function observeDevices(student) {
  await student.evaluate(() => {
    window.captureStreams = [];
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async constraints => {
      const result = await real(constraints);
      window.captureStreams.push(result);
      return result;
    };
  });
}

export async function verifyCapture({ teacherA, teacherB, studentA, studentB, task, browser, until }) {
  const teacher = teacherA;
  const student = studentA;
  const studentGroup = (await student.json("/classes")).items[0].group_id;
  const deniedGroup = (await studentB.json("/classes")).items[0].group_id;
  const currentId = async previous => until(() => teacher.evaluate(previous => {
    const id = new URLSearchParams(location.hash.slice(1)).get("session");
    return id && id !== previous ? id : null;
  }, previous), "课堂安排未进入会话");
  await teacher.click("课堂采集", "nav a");
  await teacher.wait("安排课堂");
  const cancelled = await schedule(teacher, task, 60000, 90000);
  const cancelledId = await currentId(cancelled.previous);
  await teacher.click("取消预约");
  await teacher.wait("预约已取消");
  assert.equal((await teacher.json("/sessions/" + cancelledId)).session.started_at, null);

  await student.click("作业提交", "nav a");
  await student.fill("title", "课堂期间保留的标题");
  await student.fill("text", "课堂期间持续编辑的作业内容。");
  await observeDevices(student);
  await studentB.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException("synthetic permission refusal", "NotAllowedError"); };
  });

  const manual = await schedule(teacher, task, 20000, 32000);
  const sessionId = await currentId(manual.previous);
  const sessionPath = "/sessions/" + sessionId;
  const groupPath = sessionPath + "/groups/" + studentGroup;
  await student.wait("已预约");
  assert.equal(await student.evaluate(() => window.captureStreams.length), 0);
  await studentB.click("授权本组采集设备");
  await studentB.wait("浏览器拒绝了设备权限");
  const denied = (await teacher.json(sessionPath)).session.group_statuses.find(item => item.group_id === deniedGroup);
  assert.equal(denied.device_status, "denied");
  await student.click("授权本组采集设备");
  await student.wait("本机设备已授权");
  let session = (await teacher.json(sessionPath)).session;
  assert.equal(session.status, "scheduled");
  assert.equal(session.group_statuses.find(item => item.group_id === studentGroup).recording_started_at, null);
  const interceptor = blockSegments(browser, student);
  await interceptor.enable();
  try {
    await teacher.click("开始课堂");
    await student.wait("本机正在录制");
    await student.evaluate(() => {
      window.captureInput = document.querySelector('textarea[name="text"]');
      window.captureInput.focus();
    });
    await student.send("Network.enable");
    await student.send("Network.emulateNetworkConditions", offline);
    await student.wait("本机待补传");
    await until(() => student.evaluate(() => window.captureStreams[0]?.getTracks().every(track => track.readyState === "ended")),
      "断线期间到截止未释放浏览器媒体轨道", 36000);
    assert.equal(await student.evaluate(() => window.captureInput.isConnected && document.activeElement === window.captureInput &&
      window.captureInput.value === "课堂期间持续编辑的作业内容。"), true);
    await teacher.wait("课堂已结束");
    assert.equal((await teacher.json(groupPath + "/segments")).total, 0);
    await student.send("Network.emulateNetworkConditions", online);
    await student.send("Page.reload");
    await student.wait("本机待补传");
    assert.ok(await student.evaluate(() => /本机待补传 [1-9][0-9]* 片/.test(document.body.innerText)), await diagnose(student));
    assert.equal(await student.evaluate(() => document.querySelector('textarea[name="text"]').value), "课堂期间持续编辑的作业内容。");
  } finally {
    await student.send("Network.emulateNetworkConditions", online).catch(() => {});
    await interceptor.dispose();
  }
  await student.evaluate(() => window.dispatchEvent(new Event("online")));
  let report;
  try {
    report = await until(async () => {
      const page = await teacher.json(groupPath + "/segments?limit=100");
      return page.group_status?.upload_status === "complete" ? page : null;
    }, "重载后未完成真实分片补传", 18000);
  } catch (error) {
    const page = await teacher.json(groupPath + "/segments?limit=100");
    throw new Error(error.message + " · " + await diagnose(student) + " · " + JSON.stringify(page.group_status));
  }
  assert.ok(report.total > 1);
  assert.deepEqual(report.items.map(item => item.sequence), report.items.map((_, index) => index));
  session = (await teacher.json(sessionPath)).session;
  assert.equal(session.ended_at, session.scheduled_end_at);
  assert.ok(report.items.every(item => item.end_ms <= Date.parse(session.ended_at) - Date.parse(session.started_at)));
  assert.equal(await studentB.status(groupPath + "/segments"), 404);
  assert.equal(await teacherB.status(groupPath + "/recording"), 403);
  await until(() => student.evaluate(() => !document.body.innerText.includes("本机待补传")), "确认补传后本机队列未清空");
  console.log("通过真实课堂预约取消、手动开始、授权前无设备访问、拒绝授权、离线截止、草稿保留及重载后 IndexedDB 补传");

  await teacher.click("打开本节文字档案");
  await teacher.wait("尚未录入文字");
  await teacher.click("录入文字", "summary");
  const start = report.items[0].start_ms + 300;
  await teacher.fill("archive_speaker", "说话人甲");
  await teacher.fill("start_ms", String(start));
  await teacher.fill("end_ms", String(start + 500));
  await teacher.fill("archive_text", "合成课堂文字待校对。");
  await teacher.click("保存文字段");
  await teacher.wait("合成课堂文字待校对。");
  await teacher.click("关联说话人", "summary");
  await teacher.click("说话人甲 · 未关联", "summary");
  const who = (await student.json("/auth/me")).user;
  await teacher.fill("speaker_student", who.id);
  await teacher.click("保存说话人关联");
  await teacher.wait("说话人甲 · 验收学生甲");
  await teacher.click("校对此段", "summary");
  await teacher.fill("text", "合成课堂文字校对完成。");
  await teacher.click("保存校对");
  await teacher.wait("合成课堂文字校对完成。");
  await teacher.click("修订历史", "summary");
  await teacher.wait("原文字 合成课堂文字待校对。");
  await teacher.fill("archive_query", "文字校对完成");
  await teacher.click("搜索文字");
  await teacher.wait("匹配 1 段");

  const links = await teacher.evaluate(async () => {
    const find = label => [...document.querySelectorAll("main a")].find(link => link.textContent.trim() === label).href;
    const json = await fetch(find("导出文字 JSON"));
    const csv = await fetch(find("导出文字 CSV"));
    const media = await fetch(find("下载本组录制"), { headers: { Range: "bytes=0-63" } });
    return { json: await json.json(), csv: await csv.text(), download: csv.headers.get("Content-Disposition"),
      mediaStatus: media.status, bytes: (await media.arrayBuffer()).byteLength };
  });
  assert.equal(links.json.segments[0].text, "合成课堂文字校对完成。");
  assert.match(links.csv, /合成课堂文字校对完成/);
  assert.match(links.download, /^attachment/);
  assert.equal(links.mediaStatus, 206);
  assert.equal(links.bytes, 64);

  await failMediaRead(browser, teacher, groupPath);
  await teacher.evaluate(() => {
    window.captureSeek = false;
    document.querySelector("audio").addEventListener("seeked", () => { window.captureSeek = true; });
  });
  await teacher.click("从此段播放");
  await until(() => teacher.evaluate(() => {
    const audio = document.querySelector("audio");
    return audio.readyState >= 2 && !audio.error && window.captureSeek && audio.currentTime >= 0.28;
  }), "浏览器未能从档案时间标记定位并解码合成音频", 12000);

  await observeDevices(student);
  await teacher.click("课堂采集", "nav a");
  const automatic = await schedule(teacher, task, 2000, 30000, true, "audiovisual");
  const autoId = await currentId(automatic.previous);
  await teacher.wait("课堂进行中");
  assert.equal((await teacher.json("/sessions/" + autoId)).session.auto_start, true);
  await student.wait("课堂进行中");
  await student.click("授权本组采集设备");
  await student.wait("本机正在录制");
  assert.deepEqual(await student.evaluate(() => window.captureStreams[0].getTracks().map(track => track.kind).sort()), ["audio", "video"]);
  const videoPath = "/sessions/" + autoId + "/groups/" + studentGroup + "/segments";
  await until(async () => (await teacher.json(videoPath)).total > 0, "未收到合成音视频分片");
  await teacher.click("提前结束课堂");
  await teacher.wait("课堂已结束");
  const ended = (await teacher.json("/sessions/" + autoId)).session;
  assert.equal(ended.status, "ended");
  await until(() => student.evaluate(() => window.captureStreams[0]?.getTracks().every(track => track.readyState === "ended")),
    "收到服务器提前结束后未释放轨道");
  const video = await until(async () => {
    const page = await teacher.json(videoPath);
    return page.group_status?.upload_status === "complete" ? page : null;
  }, "提前结束后合规音视频分片未归档");
  assert.ok(video.items.every(item => item.content_type.startsWith("video/") &&
    item.end_ms <= Date.parse(ended.ended_at) - Date.parse(ended.started_at)));
  for (const tab of [teacher, teacherB, student, studentB]) assert.deepEqual(tab.errors, []);
  console.log("通过真实课堂自动开始、合成摄像头及提前结束、人工档案及修订历史、同组说话人关联、检索、合成录制定位播放、Range 与按需导出");
}
