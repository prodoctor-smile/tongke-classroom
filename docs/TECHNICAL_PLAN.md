# 技术计划 · P1

2026-11-23 · 接口冻结版本 v1.0.0

## 运行与部署

- 服务端锁定 Python 3.13.x、标准库 WSGI 与 Python 自带 SQLite（最低 3.37，实测 3.50.4）。P1 无第三方 Python 依赖，无外部账号服务。
- 网页沿用 HTML、CSS 和原生 JavaScript，通过同源 HTTP API 工作。网页开发服务器可将 `/api/v1` 转发给后端。正式部署由 HTTPS 反向代理统一提供网页与 API，并保留外部 Host。P1 的标准库服务入口仅监听回环，供本地开发和验收。发布使用生产级 WSGI 服务、HTTPS、上传限额与登录限流，由 P4 配置和验证。
- SQLite 开启 WAL、外键和繁忙等待。读取使用一致快照，写操作用 `BEGIN IMMEDIATE` 串行核对状态、配额及幂等条件。数据库与媒体文件使用同一服务器的本地持久卷。多台教室电脑连同一服务；服务端数据库无需通过网络文件共享。
- 本地默认数据目录为 `backend/core/.local/`。可用 `TONGKE_DATA_DIR` 指向项目内其他运行目录，并用 `--data-dir` 覆盖。数据库名为 `tongke.sqlite3`。备份使用 SQLite 一致备份机制，媒体与关联数据库按同一备份点恢复。
- 后续文件使用服务端分配的 ID 和内部相对路径存入数据目录。数据库保存元数据、引用、配额与上传状态。存储的预留、完成、失败释放都进行事务校验。请求正文流式读取；SQLite 中仅保存元数据，文件响应单独流式发送。
- 采集由浏览器显式授权。同组分片补传以服务器时钟、分段序号和幂等标识为准。实时多组视频预览需要额外传输组件和独立验收，由 P3/P4 确认；P1 未引入媒体中继。

## 本地启动

在 `E:/tongke-classroom` 执行，初始化命令交互读取密码，支持已有数据库中的空管理员初始化。

```powershell
rtk proxy python -X utf8 -B -m backend.core init-admin --login admin --name 平台管理员
rtk proxy python -X utf8 -B -m backend.core serve --port 8000 --insecure-local-cookie
rtk proxy curl.exe -fsS http://127.0.0.1:8000/api/v1/health
```

初始化密码为 8–128 个字符。需要自动化时可用 `--password-stdin` 从标准输入读取一行。命令拒绝重复初始化，并通过唯一登录名及写事务保证并发一致性。教师和学生由对应的授权角色开户，服务端生成一次性展示的临时密码，首次登录必须修改。服务端使用独立盐的 scrypt 密码哈希、仅存令牌摘要的会话及固定 12 小时有效期。HTTPS 部署使用默认的 Secure Cookie（创建 WSGI 应用时 `secure_cookie=True`）。

PowerShell 调用示例，使用 PowerShell 读取实际初始密码：

```powershell
$secret = Read-Host '请输入管理员密码' -AsSecureString
$loginBody = @{login='admin'; password=[System.Net.NetworkCredential]::new('', $secret).Password} | ConvertTo-Json -Compress
$auth = Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/login -Method Post -ContentType 'application/json; charset=utf-8' -Body $loginBody -SessionVariable tongkeSession
Remove-Variable loginBody, secret
$teacherBody = @{login='teacher.01'; display_name='实验教师'; student_limit=30; storage_limit_bytes=1000000000} | ConvertTo-Json -Compress
$teacher = Invoke-RestMethod http://127.0.0.1:8000/api/v1/admin/teachers -Method Post -ContentType 'application/json; charset=utf-8' -Body $teacherBody -WebSession $tongkeSession
$teacher.teacher
```

验收命令为 `rtk proxy python -B -m backend.core.test_foundation`。测试通过 CLI 创建隔离数据库，运行后清理测试目录。

## 共享入口

- `backend.core.app:create_app(data_dir, secure_cookie=True)` 构建 WSGI 应用。业务模块通过 `register(router)` 登记路由。默认需要有效会话与已修改的密码；按路由声明角色和事务类型。认证检查与业务操作用同一事务。
- `backend/core/migrations/T01_001_foundation.sql` 是基础迁移。各任务按顺序在模块内建立独立迁移目录，SQL 文件名使用任务前缀，在 `backend/core/app.py` 按阶段登记。已应用迁移内容须保持原样，变化另增迁移。
- 后续模块通过 `request.db`、`request.user` 使用当前事务与登录人，并通过 `backend.classrooms.permissions.require_class_access` / `require_class_owner` 复用班级校验。业务层追加任务、学生、文件及其他资源关系校验。
- 共享入口、迁移登记和页面同源代理的交接见 T01 进度。API 数据与错误约定见 [API_CONTRACT.md](API_CONTRACT.md)。
