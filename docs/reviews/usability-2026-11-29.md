# 正式网页可用性优化 · 2026-11-29

## 修改范围

- `web/src/app.js`：双栏登录与移动端登录布局；账号输入提示；密码可见性切换；导航图标与页面说明；长名称展示；键盘跳转入口；独立断网状态提示。
- `web/src/ui.js`：可复用密码字段、表单 aria-busy、按操作显示登录／设置密码的处理中提示。
- `web/styles.css`：统一按钮和表格细节、导航选中态、手机横向导航、输入焦点及减少动态效果的适配。
- README 和 ROADMAP 对齐现有 P3/P4 执行记录，保留未补录协调复验与真实设备验证的边界。
- 原文件备份位于 `var/optimization-20261129/originals/`。旧版 V3 演示未改动。

## 本次验证

| 检查 | 结果 |
| --- | --- |
| 20 个正式 JavaScript 模块 `node --check` | 通过 |
| `rtk proxy node web/browser-check.mjs` | 退出码 0；P1/P2 多账号与权限、上传重试、评分反馈、历史贡献及画像回归通过 |
| `rtk proxy node web/browser-check.mjs --p3` | 退出码 0；真实后端和合成设备下的采集、离线截止、IndexedDB 补传、档案校对、回放导出通过 |
| ego-browser 定向检查 | 密码显示／隐藏、登录失败后可重试、320/390/768/1280 登录宽度无横向溢出、390 工作台无横向溢出、断网提示及联网后表单值保留、键盘跳转入口通过 |

截图与定向验证脚本保存在 `var/optimization-20261129/`。本次新建独立虚构账号数据，未改现有业务数据库。设备和课堂媒体验证均使用合成源，真实设备、多机学校网络、生产环境与实时视频预览未在本次验证。

## 部署包复验

`rtk proxy python -X utf8 -B tests/acceptance/package_smoke.py ops/dist/tongke-local-20261129-ui.zip` 退出码 0。包内校验、九个虚构账号、HTTP/HTTPS 启动、并发额度、两组提交与独立录制、成绩报告权限、Range、日志脱敏和备份恢复后七份内容摘要一致均通过。

## 本地交付

新版部署包为 `ops/dist/tongke-local-20261129-ui.zip`。与 11 月 24 日旧包分开保存。

SHA-256：`050f104c07f5a169a36c732a5a340981869ba669d80b885f9a22f45a0d5c5cce`。测试服务及浏览器空间已关闭。
