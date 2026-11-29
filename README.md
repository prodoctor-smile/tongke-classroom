# 同课 · 项目式学习课堂工作台

让学习的过程被看见。面向分组项目课堂的纯网页系统，为管理员、教师与学生提供账号组织、任务提交、过程采集和人工评价的完整流程。

![教师工作台](docs/images/teacher-workspace.png)

## 主要功能

- 管理员统一创建及停用教师，设置教师总量、学生与存储额度。
- 教师建班、分组、学生开户，邀请已有教师协作并由受邀者接受。
- 项目任务、评分标准版本、材料上传、个人提交与历史版本、贡献关联。
- 教师人工评分与确认发布；学生只查看本人的提交、已发布成绩及画像。
- 学生反馈可私密保存或定向分享；未分享内容不进入教师页面与课堂报告。
- 浏览器授权录音／音视频采集、服务器计时、分段上传、断网补传。
- 人工／示例文字档案、说话人关联、校对历史、定位回放与主动导出。
- 同源登录、角色与资源鉴权、日志、备份恢复及本地部署工具。

**实现边界：** 自动语音识别、AI 教学分析、建议评分与自动指导尚未接入，属于后续规划；实时多组视频预览也未实现。采集测试使用合成设备，真实教室多机、物理设备与生产负载仍需验证。

## 快速开始

运行要求：Python 3.13.x、SQLite 3.37 或更新版本。核心服务只使用 Python 标准库，不需要安装第三方 Python 包；前端为原生 ES Modules，无需 npm 构建。

在终端执行：

```powershell
git clone https://github.com/prodoctor-smile/tongke-classroom.git
cd tongke-classroom
Copy-Item ops/local.example.json ops/local.json
```

选择下面的一种初始化方式。

### 方式一：空业务库

```powershell
python -X utf8 -B -m backend.core --data-dir var/tongke-data init-admin --login admin --name 平台管理员
```

按提示输入管理员密码（8-128 个字符）。随后由管理员创建教师，再由教师创建学生。没有固定的默认密码。

### 方式二：虚构演示账号

```powershell
python -X utf8 -B -m ops.demo --data-dir var/tongke-data
```

仅对尚不存在的数据目录执行，会生成虚构班级、教师与学生，并一次性输出随机密码。请记录密码；教师与学生首次登录需修改密码。不要在同一目录重复初始化。

### 启动

```powershell
python -X utf8 -B -m ops.serve --config ops/local.json
```

访问 <http://127.0.0.1:8080/>，使用初始化时设置或生成的账号登录。Ctrl+C 停止服务。Linux/macOS 可用 `cp ops/local.example.json ops/local.json` 复制配置，并使用本机对应的 Python 3.13 命令。

启动器只监听本机回环地址。供其他组电脑使用时，需配置学校服务器域名、同源 HTTPS、生产 WSGI 与反向代理；不能把 `127.0.0.1` 当作其他电脑可访问的地址。

## 使用流程

1. **管理员**：登录 → 设置额度 → 创建教师 → 记录临时凭证。
2. **教师课前**：建班 → 建组 → 学生开户 → 接受协作邀请 → 设置任务和评分维度 → 发布。
3. **学生**：首次改密 → 查看任务 → 上传个人提交 → 按阶段追加版本 → 查看已发布评价。
4. **课堂采集**：教师排课或开始 → 学生在组机主动授权 → 分段采集与补传 → 教师查看档案。
5. **教师课后**：人工导入文字 → 校对与说话人关联 → 查看提交 → 保存评分 → 确认发布 → 报告导出。

完整流程、交互指南与 AI 技术规划见 [作品说明书 PDF（19 页）](docs/guide.pdf)。

## 技术结构

```text
backend/    Python WSGI、账号权限、课堂业务、文件、采集及文字档案
web/        HTML / CSS / 原生 JavaScript 正式网页与浏览器回归
ops/        本地启动、演示初始化、日志、打包、备份恢复
tests/      跨角色、采集截止与部署包验收
docs/       接口契约、技术说明、部署手册与验证记录
```

SQLite 保存结构化记录与文件引用，媒体在数据目录私有存储，经鉴权 API 提供。浏览器以 MediaRecorder 录制、IndexedDB 缓冲，服务器决定课堂时间与状态。

## 文档

- [本地部署、HTTPS、备份与恢复](docs/release/local-deployment.md)
- [API 契约](docs/API_CONTRACT.md)
- [技术方案](docs/TECHNICAL_PLAN.md)
- [采集与档案接入说明](backend/capture/INTEGRATION.md)
- [本地验收结果与未验证事项](docs/release/acceptance-results.md)
- [网页优化记录](docs/reviews/usability-2026-11-29.md)
- [路线图](ROADMAP.md)

历史文档中可能保留开发机路径和阶段协作记录。实际运行请以本页和部署说明为准；根目录旧版演示不作为正式应用入口。

## 验证与开发

```powershell
python -X utf8 -B -m backend.core.test_foundation
python -X utf8 -B -m backend.learning.test_learning
python -X utf8 -B -m backend.learning.test_review
python -X utf8 -B -m backend.capture.test_p3
```

浏览器回归需要 Node.js 与本机 Edge，支持用 `TONGKE_TEST_BROWSER` 指定浏览器可执行文件：

```powershell
node web/browser-check.mjs
node web/browser-check.mjs --p3
```

可运行部署包的构建方式：

```powershell
python -X utf8 -B -m ops.package ops/dist/tongke-local.zip
python -X utf8 -B tests/acceptance/package_smoke.py ops/dist/tongke-local.zip
```

运行时数据、私人配置、证书、日志、备份与生成包不提交到仓库。测试使用虚构账号与合成素材；仓库中的固定测试密码仅用于隔离测试。

## 许可证

[MIT](LICENSE)。
