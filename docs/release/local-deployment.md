# 同课课堂工作台本地部署

正式交付包包含 Python 后端、六项数据库迁移、原生网页、运维工具和源码校验清单。网页可直接运行，构建包会收录 HTML、CSS 和 ES 模块。运行环境为 Python 3.13.x，SQLite 至少 3.37，服务运行无第三方 Python 依赖。本地启动器绑定 `127.0.0.1`。在解包后的根目录执行命令。

## 初始化并启动

先选择演示初始化或管理员初始化。两种命令默认示例使用相同数据目录，请只选择一种。复制 `ops/local.example.json` 为 `ops/local.json` 后按需要修改。

```powershell
rtk proxy python -X utf8 -B -m ops.demo --data-dir var/tongke-data
rtk proxy python -X utf8 -B -m ops.serve --config ops/local.json
```

演示初始化只接受尚不存在的数据目录，创建两个虚构班级、三位教师、两个主班小组及一个外班组、五位学生。命令一次性私下输出随机密码。主班教师 `demo.teacher.a` 为建班教师，`demo.teacher.b` 已接受邀请，`demo.teacher.c` 仅在外班。主班学生为 `demo.student.a1`、`demo.student.a2`、`demo.student.b1`、`demo.student.b2`，外班学生为 `demo.student.c1`。学生首次登录时须修改密码。默认没有已填作业或档案，可依真实操作验收。避免将初始化输出重定向到服务日志或分享给他人。

若只需空业务库，改用以下命令初始化，按提示输入管理员密码。教师及学生随后由授权账号开户。

```powershell
rtk proxy python -X utf8 -B -m backend.core --data-dir var/tongke-data init-admin --login admin --name 平台管理员
```

启动后打开 [本机工作台](http://127.0.0.1:8080/)。角色入口为 `/admin.html`、`/teacher.html`、`/student.html`。页面身份来自登录账号的服务端会话。健康检查为 `GET /api/v1/health`。使用 Ctrl+C 停止本地服务。

```powershell
rtk proxy curl.exe -fsS http://127.0.0.1:8080/api/v1/health
```

## 配置、HTTPS 和设备

`ops/local.json` 的相对路径从配置文件所在目录解析。

| 键 | 示例及作用 |
| --- | --- |
| `data_dir` | `../var/tongke-data`。服务启动时自动检查已应用迁移并升级数据库。 |
| `port` | `8080`。若端口被占用，修改后重新启动。填 `0` 会分配临时端口并在启动时显示。 |
| `log_file` | `../var/log/tongke.log`。可设为 null，让服务写 stderr。 |
| `tls_certificate` | PEM 证书链文件路径，测试时须匹配 `127.0.0.1` 地址并由客户端信任。 |
| `tls_private_key` | 对应的 PEM 私钥路径，与证书同时设置。 |

两项 TLS 路径都为 null 时可在本机经 HTTP 运行。给两项填值后使用 `https://127.0.0.1:<port>/` 和 Secure 会话 Cookie。测试时由客户端按测试证书建立临时信任，每台实际组电脑须通过操作系统或浏览器信任部署证书。

打开教室会话后，学生在组电脑主动点击授权。浏览器与系统都须允许所需设备。若授权被拒绝，从站点权限中解除拒绝，并在页面重新发起授权；音视频模式同时需要麦克风和摄像头。使用支持 MediaRecorder、IndexedDB 和 Web Locks 的浏览器。清除浏览器站点数据前应检查待补传分片。浏览器关闭、休眠、磁盘不足或退出账号可能影响补传。

## 日志、数据和权限

- 启动记录和访问日志使用 UTC。响应 `X-Request-Id` 可对应日志中的请求编号，日志记录 API 分组、方法、响应状态码和处理时间。常规访问日志省略路径参数、查询、正文、Cookie 和账号资料。日志保留当前文件及最近三份约 5 MiB 的轮转文件。
- 日常运行使用专用普通账号。程序和网页目录只需读取，运行账号需要写数据、日志和运行时目录。放置私钥、数据库、课件、采集文件和备份的目录应设 ACL，限运行账号或授权运维读取，按需授予写权限。
- 文件和分片通过同源 API 鉴权提供。数据库、文件目录、日志和私钥均放在静态资源目录之外。日志导出和演示密码建议分别保存，发生问题时用请求编号定位，再按需授权检查业务数据。

## 备份和恢复

先停应用和数据写入。备份脚本用 SQLite 备份接口读取一致数据库并验证副本，复制同一数据目录的 `files/`，涵盖作业材料、分片与媒体。文字、关联及校对记录在数据库内。配置和证书由运维另行受控保存，分别记录适用环境和时间。目标必须为尚不存在的目录，且与源目录互不包含。

```powershell
rtk proxy python -X utf8 -B -m ops.snapshot backup var/tongke-data var/backups/demo-01
rtk proxy python -X utf8 -B -m ops.snapshot restore var/backups/demo-01 var/tongke-restored
```

将另一份配置的 `data_dir` 指向恢复目录，并使用独立端口和日志。先在隔离实例核对账号、权限、任务、成绩和反馈，再核对媒体、档案与下载摘要。保留原运行目录，按校验结果决定后续切换。备份只能覆盖服务器已接收的数据，组机尚未上传的 IndexedDB 队列仍由原组机补传。

## 教室服务器的部署条件

给多台组电脑使用时，在受控教室网络部署 HTTPS 站点。静态资源和 `/api/v1` 共用同一域名，将三端入口映射到 `web/index.html`。使用生产级 WSGI 运行器加载 `backend.core.app.create_app(data_dir, secure_cookie=True)`，由反向代理终止 HTTPS，向上游保留浏览器请求的 Host，并保留 Range 请求和响应头。代理和 WSGI 请求体限制需容纳业务允许的上传，普通材料上限 1 GiB、分片上限 16 MiB、JSON 上限 64 KiB。根据教室网速配置上传超时和缓冲磁盘，限制登录频率，并安排时钟同步、证书续期、日志监控及按期恢复演练。

部署前须确认实际服务器系统、磁盘、域名、证书、端口、访问范围、保留期和备份责任。目标服务器与网络配置需现场验证。本地实测使用回环服务和合成素材。实时多组视频预览仍需媒体传输链路，现阶段只提供状态和录制档案。

## 重建 ZIP

在同一目录使用新文件名重建。命令输出 ZIP 的 SHA-256，包内 `SHA256SUMS.txt` 可核对解压后的文件。运行数据、日志、测试素材及证书由运行实例管理。

```powershell
rtk proxy python -X utf8 -B -m ops.package ops/dist/tongke-local.zip
```
