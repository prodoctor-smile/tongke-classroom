import assert from "node:assert/strict";
import { verify as baseline } from "../../web/browser-flows.mjs";

export async function verify(options) {
  const tabs = [];
  await baseline({ ...options, open: async path => {
    const tab = await options.open(path); tabs.push(tab); return tab;
  }});
  const [, teacher, , student] = tabs;
  const room = (await teacher.json("/classes")).items[0];
  const task = (await teacher.json("/tasks?class_id=" + room.id)).items[0];
  const who = (await student.json("/auth/me")).user;
  const contribution = "T03独立复核历史贡献证据";
  async function write(path, body, key) {
    return student.evaluate(async (path, body, key) => {
      const response = await fetch("/api/v1" + path, {
        method:"POST", headers:{"Content-Type":"application/json","Idempotency-Key":key},
        body:JSON.stringify(body)
      });
      return {status:response.status,data:await response.json()};
    }, path, body, key);
  }
  const body = {title:"历史贡献版本回归",stage:"design",text:"第一版方案",file_ids:[],
    contributions:[{collaborator_ids:[],stage:"design",text:contribution,file_id:null,occurred_at:"2026-11-23T00:00:00Z"}]};
  const made = await write("/submissions", {task_id:task.id,...body}, "review-history-create");
  assert.equal(made.status,201);
  const identifier = made.data.submission.id;
  const changed = await write("/submissions/"+identifier+"/versions",
    {...body,text:"第二版方案",contributions:[]}, "review-history-revise");
  assert.equal(changed.status,201);
  const server = await teacher.json("/submissions/"+identifier);
  assert.equal(server.versions.length,2);
  assert.equal(server.versions.flatMap(v=>v.contributions).some(v=>v.text===contribution),true);
  await teacher.navigate("/#page=grading&task="+task.id);
  await teacher.wait("学生");
  await teacher.fill("student",who.id);
  await teacher.wait("查看作品 · 历史贡献版本回归");
  await teacher.click("查看作品 · 历史贡献版本回归","summary");
  await teacher.evaluate(() => {
    for(const d of document.querySelectorAll("details")) d.open=true;
  });
  const visible = await teacher.evaluate(text=>document.body.innerText.includes(text),contribution);
  console.log("HISTORICAL_CONTRIBUTION_REVIEW",JSON.stringify({persisted:true,visibleToTeacher:visible}));
  assert.equal(visible,true,"教师必须能查看并确认历史版本的贡献证据，新版本不能使旧贡献从界面消失");
  await teacher.click("确认此贡献");
  await options.until(async () => (await teacher.json("/submissions/"+identifier)).versions
    .flatMap(v=>v.contributions).some(v=>v.text===contribution && v.confirmed),
    "历史贡献确认未持久化");
  await teacher.send("Page.reload");
  await teacher.wait("查看作品 · 历史贡献版本回归");
  await teacher.evaluate(() => { for(const d of document.querySelectorAll("details")) d.open=true; });
  await teacher.wait("撤销确认");
  await student.navigate("/#page=profile");
  await student.wait("过程与贡献记录");
  await student.evaluate(() => { for(const d of document.querySelectorAll("details")) d.open=true; });
  await student.wait(contribution);
  await student.wait("教师已确认");
  await student.navigate("/#page=grades");
  await student.wait("参与项目数 1");
  await student.wait("已评定项目数 1");
  const studentB=tabs[4];
  await studentB.navigate("/#page=grades");
  await studentB.wait("参与项目数 0");
  await studentB.wait("已评定项目数 0");
  const groups=(await teacher.json("/classes/"+room.id+"/groups")).items;
  await teacher.navigate("/#page=reports&task="+task.id);
  await teacher.wait("小组进度");
  const progress=await teacher.evaluate(names => names.map(name => {
    const section=[...document.querySelectorAll("section")].find(s=>s.querySelector("h2")?.textContent===name);
    return section?.innerText;
  }),groups.map(g=>g.name));
  assert.ok(progress[0].includes("已提交 1 人"), "同一学生多份作业不得重复计人数");
  assert.ok(progress[1].includes("未提交 1 人"), "未提交成员必须可见");
  const created=await teacher.evaluate(async room=>{
    const body={class_id:room,title:"只分配一组的复核任务",description:"Fictional",
      due_at:null,group_ids:room.reviewGroupIds,material_file_ids:[],
      rubric:{dimensions:[{name:"Evidence",max_score:10}]}};
    body.class_id=room.id;
    const r=await fetch("/api/v1/tasks",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const data=await r.json();
    if(r.status!==201) throw new Error(JSON.stringify(data));
    const pub=await fetch("/api/v1/tasks/"+data.task.id+"/publish",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
    if(!pub.ok) throw new Error("publish failed");
    return (await pub.json()).task;
  },{...room,reviewGroupIds:[groups[0].id]});
  await teacher.navigate("/#page=reports&task="+created.id);
  await teacher.wait("小组进度");
  const headers=await teacher.evaluate(()=>[...document.querySelectorAll("section h2")].map(n=>n.textContent));
  assert.ok(headers.includes(groups[0].name));
  assert.ok(!headers.includes(groups[1].name),"未分配组不能进入该任务进度");
  console.log("T03 独立复验通过：历史确认刷新持久化、学生历史画像、项目去重、零记录、组内去重及分配过滤");

}
