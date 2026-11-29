# API 契约 · v1.0.1

**已冻结 · 2026-11-23 · P1/P2 后端已实现并复验；P3 接口仍为后续集成约定。v1.0.1 按 T02 交接增补学生候选查询及评分发布校验，保持 v1.0.0 既有接口兼容。**

2026-11-29 用户确认密码长度调整为 8–128 个字符，登录、初始化与改密统一遵循此规则。

## 通用规则

- 前缀 `/api/v1`。字段名为 `snake_case`。ID 为服务器颁发的小写 UUID 字符串。时间点为 RFC 3339 UTC（例如 `2026-11-23T02:30:15.123Z`），日期和时分秒均由服务器换算。排课保留 IANA 时区名，毫秒偏移和字节数为整数。
- 除文件流和明确无正文的响应，成功响应为 UTF-8 JSON。创建用 201，读取与更新用 200，登出用 204。列表统一为 `{"items":[],"limit":50,"offset":0,"total":0}`，查询参数 `limit` 为 1–100，`offset` 为非负整数，先筛选再分页，默认按创建时间、ID 升序。客户端把响应新增字段视为兼容改动。
- 错误格式为 `{"error":{"code":"QUOTA_EXCEEDED","message":"学生账号额度已用完","details":{"quota":"students","limit":1,"used":1}}}`，`details` 可省略。400 `VALIDATION_ERROR` 含非法字段与请求格式，401 `AUTH_REQUIRED` / `INVALID_CREDENTIALS`，403 `FORBIDDEN` / `PASSWORD_CHANGE_REQUIRED` / `ORIGIN_FORBIDDEN`，404 `NOT_FOUND` 含无权查看的对象，405 `METHOD_NOT_ALLOWED`，409 `DUPLICATE_LOGIN` / `DUPLICATE_GROUP` / `ALREADY_MEMBER` / `QUOTA_EXCEEDED` / `QUOTA_BELOW_USAGE` / `CONFLICT`，413 `BODY_TOO_LARGE`，415 `UNSUPPORTED_MEDIA_TYPE`，500 `INTERNAL_ERROR`，503 `SERVICE_BUSY`（可重试）。处理逻辑以 `code` 为准。
- 同源会话使用 `tongke_session`，HttpOnly、SameSite=Lax、Path=/，正式 HTTPS 使用 Secure。首次登录需换密的账号只可读取身份、换密或登出。Cookie 不从 JSON 读取。浏览器变更请求采用同源 `fetch`；JSON 写入用 `Content-Type: application/json`，无写入参数时发送 `{}`。禁用跨域调用。
- P1 普通创建需由客户端显式确认重试。重复账号和组名返回 409，重复发同一待处理邀请返回原邀请 200，受邀人重复接受返回相同已接受记录 200。文件、提交和后续标为幂等的创建接受 `Idempotency-Key`（同一用户、路由与 Key 内重放返回原结果，不同请求体返回 409）。临时密码只在首次开户响应中返回。
- 角色为 `admin`、`teacher`、`student`。班级管理仅建班教师；已接受的协作教师可读取本班名单。学生只见自己的班级、小组和本人资料。管理员的平台权限不自动授予班级访问。引用资源时须检查它们的相互归属。

## P1 · 健康、认证与账号

| 方法与路径 | 请求或筛选 | 成功响应 |
| --- | --- | --- |
| GET /health | 无需登录 | `{status:"ok",server_now}` |
| POST /auth/login | `{login,password}` | `{user}`，设置会话 Cookie |
| GET /auth/me | 可在首次改密前访问 | `{user}` |
| POST /auth/change-password | `{current_password,new_password}` | `{user}`，注销旧会话并颁发新 Cookie |
| POST /auth/logout | `{}`，允许重复调用 | 204，清除 Cookie |
| GET /admin/teacher-limit | 管理员 | `{teacher_limit,teacher_count}` |
| PATCH /admin/teacher-limit | `{teacher_limit}` | 同上 |
| GET /admin/teachers | 管理员，`active=true` / `false` 可选 | 教师账号列表 |
| POST /admin/teachers | `{login,display_name,student_limit,storage_limit_bytes}` | `{teacher,temporary_password}` |
| PATCH /admin/teachers/{teacher_id} | 至少一项，可为 `active`、`student_limit`、`storage_limit_bytes` | `{teacher}` |

`user = {id,role,login,display_name,active,must_change_password,created_at}`。管理员视角的 `teacher` 在用户字段上添加 `student_limit,student_count,storage_limit_bytes,storage_used_bytes,storage_reserved_bytes`。登录名 1–40 个 ASCII 字母、数字或 `._-`，去前后空白后小写，全角色唯一。显示名 1–80 个字符。密码为 8–128 个字符。停用立即撤销该教师的会话；再次启用须重新登录。无账号、错密码或停用统一返回 `INVALID_CREDENTIALS`。

默认平台教师额度 6。教师总量含停用账号，学生额度覆盖该建班教师所创建的全部学生，跨班合计。平台教师额度为 0–10000，教师的学生额度为 0–1000，存储额度为 0–1000000000000000 字节，额度下调不得小于已占及已预留。P1 可配置、读取存储额度，文件用量由 P2 接入。

## P1 · 班级、小组、学生和教师邀请

| 方法与路径 | 权限及请求或筛选 | 成功响应 |
| --- | --- | --- |
| GET /classes | 教师或学生，仅关联班级 | 班级列表 |
| POST /classes | 教师，`{name}` | `{classroom}` |
| GET /classes/{class_id} | 本班成员 | `{classroom}` |
| GET /classes/{class_id}/groups | 本班教师见全部，学生见本组 | 小组列表 |
| POST /classes/{class_id}/groups | 建班教师，`{name}` | `{group}` |
| GET /classes/{class_id}/students | 本班教师，`group_id` 可选 | 学生列表 |
| POST /classes/{class_id}/students | 建班教师，`{login,display_name,group_id}` | `{student,temporary_password}` |
| GET /classes/{class_id}/teachers | 本班教师 | 教师列表 |
| GET /classes/{class_id}/invite-candidates | 建班教师，仅可邀请的启用教师，`q` 按登录或显示名筛选 | 候选列表 |
| GET /classes/{class_id}/invitations | 建班教师，`status=pending` / `accepted` 可选 | 邀请列表 |
| POST /classes/{class_id}/invitations | 建班教师，`{teacher_id}` | `{invitation}`，已待处理时 200 |
| GET /classes/invitations | 教师，仅本人收到的邀请，`status` 可选 | 邀请列表 |
| POST /classes/invitations/{invitation_id}/accept | 受邀教师，`{}` | `{invitation}` |

- `classroom = {id,name,owner_id,membership,group_id,created_at}`。当前访问人的 `membership` 为 `owner`、`collaborator` 或 `student`，教师的 `group_id` 为 null。
- `group = {id,class_id,name,created_at}`。班级、小组名称 1–80 个字符，同班小组名称唯一。创建班级后由建班教师添加小组。学生开户时同时分配本班小组。
- `student` 在 `user` 字段上添加 `class_id,group_id,created_by`。班级教师列表元素为 `{id,display_name,active,membership,created_at}`，其中创建时间为入班时间。候选列表元素为 `{id,login,display_name}`，分页按开户时间、ID 排序。
- `invitation = {id,class_id,class_name,teacher_id,invited_by,status,created_at,accepted_at}`。`pending` 时 `accepted_at` 为 null，接受后为 UTC。
- 示例，使用教师会话按上表依次创建班级、小组和学生：`{"name":"实验一班"}` → `{"name":"调查组"}` → `{"login":"student.01","display_name":"陈同学","group_id":"<上一步 group.id>"}`。管理员开户及登录示例见 [TECHNICAL_PLAN.md](TECHNICAL_PLAN.md)。

## P2 · 任务、文件、个人提交与评价

本节定义后续集成接口。写入身份以服务器会话为准。任务数据仅限成员，教师写入任务、指导、评价和报告须为任务发布者。学生读取本人可访问的任务、自己的提交和已发布成绩。

| 方法与路径 | 请求、筛选或行为 | 响应 |
| --- | --- | --- |
| GET /tasks | `class_id` 必填，`status` 可选 | 可见任务列表 |
| POST /tasks | `{class_id,title,description,due_at,group_ids,material_file_ids,rubric:{dimensions}}` | `{task}`（draft） |
| GET /tasks/{task_id} | 访问任务 | `{task}` |
| PATCH /tasks/{task_id} | 更新草稿字段；修改标准产生新版本 | `{task}` |
| POST /tasks/{task_id}/publish | `{}`，确认分配及标准版本 | `{task}`（published） |
| GET /tasks/{task_id}/collaborators | 仅被分配该已发布任务的学生；仅支持 limit、offset | 本组启用同学候选列表，排除本人 |
| GET /tasks/{task_id}/guidance | 限目标组、学生与发布教师 | 指导列表 |
| POST /tasks/{task_id}/guidance | `{group_id,student_id,text}`，目标恰填一个 | `{guidance}` |
| POST /files | 文件原始请求体；`Content-Type`、`X-File-Name`（UTF-8 百分号编码）、`Idempotency-Key`；查询 `class_id,purpose` | `{file}` |
| GET /files/{file_id} | 鉴权元数据 | `{file}` |
| GET /files/{file_id}/content | 可使用 HTTP Range，`download=1` 时附件下载 | 文件流 |
| GET /submissions | `task_id` 必填，教师可按 `student_id` 筛选 | 提交列表 |
| POST /submissions | `{task_id,title,stage,text,file_ids,contributions}`，带幂等键 | `{submission}` |
| GET /submissions/{submission_id} | 获取当前版本与历史 | `{submission,versions}` |
| POST /submissions/{submission_id}/versions | `{title,stage,text,file_ids,contributions}`，带幂等键 | `{submission,version}` |
| PATCH /submissions/{submission_id}/contributions/{contribution_id} | 发布教师，`{confirmed}` | `{contribution}` |
| GET /assessments | `task_id` 或本人 `student_id`（画像／成绩列表），支持教师按学生筛选 | 评分列表 |
| PUT /assessments/{task_id}/{student_id} | 发布教师，`{rubric_version_id,scores,comment}` | `{assessment}`（draft） |
| POST /assessments/{task_id}/{student_id}/publish | 发布教师，`{}` | `{assessment}`（published） |
| GET /feedback/recipients | 仅学生；`class_id` 必填，支持 limit、offset | 本班已加入且启用教师候选列表 |
| GET /feedback | 学生本人；教师仅收到的分享，`class_id` 可筛选 | 反馈列表 |
| POST /feedback | 学生，`{class_id,text,sharing,recipient_teacher_ids}` | `{feedback}` |
| PATCH /feedback/{feedback_id} | 本人可改分享；接收教师仅可提交本人 `follow_up` | `{feedback}` |
| GET /reports | `class_id,task_id`，仅任务发布者 | `{report}` |
| GET /reports/export | 同上，`format=csv`，按需下载 | 文件流 |

- `task` 字段含 `id,class_id,author_id,title,description,due_at,group_ids,material_file_ids,status,rubric_version_id,rubric,created_at,published_at`。空 `group_ids` 表示全班；标准维度含 `id,name,max_score`。发布及已引用的标准按版本持久化。
- `file` 字段含 `id,class_id,owner_id,name,content_type,size_bytes,purpose,status,created_at`。`purpose` 为 `material`、`submission` 或 `capture`。状态为 `uploading`、`ready`、`failed`，仅 ready 文件可引用。任务和提交保存文件 ID，元数据与内容访问均校验业务归属。计费归班级所有者额度，预留、结算、释放互斥。成功后可安全重放，失败释放后同一键可继续重试。
- `submission` 字段含 `id,task_id,student_id,version_id,title,stage,text,file_ids,contributions,created_at,updated_at`；`version` 保留当次内容、作者及创建时间。`contributions` 元素含 `id,author_id,collaborator_ids,stage,text,file_id,occurred_at,confirmed`。提交归本人，版本只追加。`stage` 值为 `design`（方案设计）、`implementation`（制作实施）、`iteration`（测试改进）、`presentation`（成果展示）。
- `assessment` 含 `task_id,student_id,teacher_id,rubric_version_id,scores,total_score,comment,status,published_at`；评分项 `{dimension_id,score}`。草稿仅发布教师可见，已发布评分可进入本人画像与成绩。
- `feedback` 含 `id,class_id,student_id,text,sharing,recipient_teacher_ids,follow_ups,created_at,updated_at`；`sharing` 为 `private` 或 `selected_teachers`。后续跟进含 `teacher_id,text,created_at`。取消分享后教师失去访问。报告含 `class_id,task,submissions,assessments,generated_at`，成绩部分只含已发布评价。报告不包含个人反馈。

### v1.0.1 · 学生候选与评分发布补充

- 两类候选均返回既有分页结构，items 元素仅含 `{id,display_name}`。候选按开户时间、ID 排序；学生身份、班级及小组均由当前会话和任务分配确定。
- `feedback/recipients` 只接受 `class_id,limit,offset`；跨班请求返回 404。任务协作者只接受 `limit,offset`，不能传 group_id 扩大范围；未分配任务返回 404。无会话返回 401，非学生角色返回 403。
- 既有完整教师、学生名单接口继续只对教师开放。候选 ID 用于学生提交 `recipient_teacher_ids` 或 `collaborator_ids`，不授予其他人的个人作品读取权限。
- 确认发布评分时，在同一事务重新核对评分与任务最终 `rubric_version_id`，校验全部维度、重复维度及分值范围，草稿发布时重算总分。不一致返回 409 CONFLICT，须按当前标准重新保存评分后发布。
- 历史已发布错版成绩不进入学生成绩查询、教师报告及 CSV；教师可读取并重评。当前仍允许任务发布前保存评分草稿，正式发布成绩要求任务已发布。

## P3 · 课堂会话、分片与文字

| 方法与路径 | 请求、筛选或行为 | 响应 |
| --- | --- | --- |
| GET /sessions | `class_id`，可选 `status` | 会话列表 |
| POST /sessions | `{class_id,task_id,scheduled_start_at,scheduled_end_at,time_zone,mode,group_ids,auto_start}` | `{session,server_now}` |
| GET /sessions/{session_id} | 本班教师或参与组学生 | `{session,server_now}` |
| POST /sessions/{session_id}/{action} | 授权教师，`action=start\|end\|cancel`，`{}` | `{session,server_now}` |
| PUT /sessions/{session_id}/groups/{group_id}/status | 本组学生，`{device_status,upload_status,error_code}` | `{group_status,server_now}` |
| PUT /sessions/{session_id}/groups/{group_id}/segments/{sequence} | 本组学生，原始分片；`Content-Type`、`X-Start-Ms`、`X-End-Ms` | `{segment,server_now}` |
| GET /sessions/{session_id}/groups/{group_id}/segments | 授权教师，或本组用于补传确认 | 分片列表 |
| GET /transcripts | 授权教师，`session_id`，可选 `group_id,q,speaker_key` | 文字段列表 |
| POST /transcripts/import | 授权教师，`{session_id,group_id,source,segments}`，带幂等键 | `{segments}` |
| PATCH /transcripts/{segment_id} | 授权教师，`{text,revision}`，校验修订号 | `{segment}` |
| PUT /transcripts/speaker-links/{session_id}/{group_id}/{speaker_key} | 授权教师，`{student_id}`，传 null 可解除 | `{speaker_link}` |
| GET /transcripts/export | 授权教师，`session_id,group_id,format`（`csv` 或 `json`） | 文件流 |

- `session` 含 `id,class_id,task_id,created_by,scheduled_start_at,scheduled_end_at,time_zone,mode,auto_start,status,started_at,ended_at,group_statuses`。`scheduled,running,ended,cancelled,failed` 为会话状态，模式为 `audio`、`audiovisual` 或 `preview`。服务器按时间推进，客户端用 `server_now` 与截止时间校时。学生仅见自己组的设备和上传数据。
- `group_status` 含 `group_id,device_status,upload_status,error_code,updated_at`。设备状态为 `pending,ready,recording,stopped,denied,failed`，上传状态为 `idle,uploading,offline,failed,complete`。分片元数据为 `session_id,group_id,sequence,start_ms,end_ms,file_id,size_bytes,created_at`。分片序号从 0 起，按会话和小组唯一，内容一致允许重放，冲突返回 409。允许补交截止时间内采得的分片。
- 文字段含 `id,session_id,group_id,speaker_key,start_ms,end_ms,text,source,revision,updated_at`。导入按同轮会话、组校验，支持 `manual` 和 `sample`。空列表表示没有文字。说话人关联初始为空，由教师限定到该节本组成员；修订记录保存修改人和时间。
- 需异步处理时使用 202 并返回 `{operation:{id,status,status_url}}`；状态为 `pending,running,succeeded,failed`。通过受权限保护的 `GET /operations/{operation_id}` 轮询，成功返回 `result`，失败返回 `error`。带状态的采集、上传和导入接口优先返回可核对的资源。
