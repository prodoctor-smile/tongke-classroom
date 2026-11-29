# P4 验收结果 · 2026-11-24

[本地交付包](../../ops/dist/tongke-local-20261124.zip) 的 SHA-256 为 `9bd6186bd578c39e37b098055484e65e08f33bcae3bff9efc579140375b27bf8`。验收依据 API v1.0.1 和 P3 接入补充。环境为 Windows、Python 3.13.7、SQLite 3.50.4、Node 24.16.0 和本机无头 Edge。账号、作业、反馈、录制和文字均为虚构或合成，测试服务绑定回环地址。TLS 测试证书仅由测试客户端进程信任。

## 执行命令

| 命令 | 结果 |
| --- | --- |
| `rtk proxy python -X utf8 -B -m unittest -v <以下 P1/P2 选择器>` | 10 项通过，54.287 秒。账号、班级、学习及退改回归。 |
| `rtk proxy python -X utf8 -B -m backend.capture.test_p3` | 6 项通过，32.923 秒。会话、各组状态、分片异常、服务进程重启、旧库迁移及档案。 |
| `rtk proxy node web/browser-check.mjs` | 退出码 0。三端登录、开户邀请、提交与贡献追溯、文件失败和重试、评分反馈、报告和窄屏。 |
| `rtk proxy node web/browser-check.mjs --p3` | 退出码 0。真实后台和合成设备下的授权拒绝、预约、取消、手动及自动开始、录音与音视频、离线截止、作业草稿保护、IndexedDB 重载补传、提前结束、回放与导出。 |
| `rtk proxy node tests/acceptance/browser_deadline.mjs` | 退出码 0。两个隔离组同时录制并分别归档。一组页面时钟偏移两小时，两组按服务器截止。教师评分表保留焦点和值，草稿成功保存。 |
| `rtk proxy python -X utf8 -B -m ops.package ops/dist/tongke-local-20261124.zip` | 从正式源码、网页、六项迁移及运维工具组装 ZIP，另附包内文件校验清单。 |
| `rtk proxy python -X utf8 -B tests/acceptance/package_smoke.py ops/dist/tongke-local-20261124.zip` | 退出码 0。从解包目录启动 HTTP 和 HTTPS，核对 Secure Cookie、九个演示账号、两组提交与独立录音、评分反馈权限、请求日志和备份恢复。 |

首次打包与冒烟在同一次 Python 调用中依次执行 `ops.package.build` 和 `package_smoke.py`。P1/P2 命令选择器如下。

```text
backend.core.test_foundation.FoundationTests
backend.learning.test_learning.LearningTests.test_learning_isolation_versions_scores_and_report
backend.learning.test_learning.LearningTests.test_feedback_recipients_revoke_and_exclusion
backend.learning.test_learning.LearningTests.test_files_streaming_retry_quota_and_download_scope
backend.learning.test_learning.LearningTests.test_material_assignment_and_cross_class_references
backend.learning.test_learning.LearningTests.test_upload_disk_failure_and_stale_reservation_recovery
backend.learning.test_review.ReviewTests.test_replaced_rubric_cannot_publish_or_leak_legacy_grades
backend.learning.test_review.ReviewTests.test_student_candidates_are_usable_and_scoped
```

## 关键观测

- 两位教师并发开户争用最后一个名额，请求分别返回 201 和 409 `QUOTA_EXCEEDED`，最终计数等于限额。学生开户与存储额度的并发边界也通过，断流释放预留并可重试。
- 协作教师越权评分返回 403，跨班资源、其他学生提交和文件请求返回 404，教师停用后活动会话失效。草稿对本人学生和报告均不可见，发布后本人学生可查。
- 私密反馈仅作者可查，定向反馈仅授权接收教师可查。课堂报告 JSON 与 CSV 均没有反馈正文，成绩只含已发布人工评分。
- 录制分片重放得到同一标识，两个组的档案隔离。越组说话人关联被拒绝。人工与示例文字来源保留，关联和校对可重新打开或主动导出。录音主动下载和 Range 请求均通过。
- 停服备份并恢复到干净目录后，复查账号、评分和反馈范围。两个作业文件、两个录音、两份文字导出和一份报告的 SHA-256 全部一致。日志可用响应请求编号定位 401，并记录上传 201、409 和重试 200，未记录测试查询标记、反馈正文或演示密码。

## 缺陷与未验证事项

- 本地验收未发现需退回业务任务修复的缺陷。初跑的 E 盘临时目录权限、冒烟测试入口和页面时钟夹具问题已处理，复验通过。
- 真机麦克风和摄像头、现场授权恢复及权限撤销、物理拔插、两台组电脑并发、系统时钟偏移及目标浏览器组合待现场验证。浏览器采集使用合成设备，HTTPS 证书与会话使用带临时信任的回环客户端验证。
- 实时多组视频预览缺少媒体传输链路。P3 回归确认预览录制请求返回 `PREVIEW_UNAVAILABLE`。
- 目标服务器系统、教室网络、真实 HTTPS 证书、反向代理、实际上传容量和负载、系统账号 ACL 及备份周期待现场确认。此次执行没有对外部署。

[逐项验收矩阵](acceptance-matrix.md) · [本地部署说明](local-deployment.md) · [部署环境清单](deployment-environment.md)
