# P3 · 会话、采集与文字档案接入

接口使用 API 契约 v1.0.1 的同源 Cookie、`/api/v1` 前缀、UTC 时间和分页结构。下文列出已注册的路由和兼容增补。正式契约的增补由协调对话在复验后登记。

## 本地运行

在项目根目录使用现有 P1/P2 数据目录，启动时自动应用 `T04_001_capture.sql` 与 `T04_002_transcripts.sql`。测试使用独立目录、虚构账号、虚构文字和合成 WAV。

```powershell
rtk proxy python -X utf8 -B -m backend.core serve --port 8000 --insecure-local-cookie
rtk proxy python -X utf8 -B -m backend.capture.test_p3
```

## 会话与计时

| 方法和路径 | 请求和可用字段 |
| --- | --- |
| GET `/sessions?class_id=…` | 支持 `status,limit,offset`。教师看本班会话，学生只看本组参与的会话和本组状态。 |
| POST `/sessions` | `{class_id,task_id,scheduled_start_at,scheduled_end_at,time_zone,mode,group_ids,auto_start}`。`task_id` 可省略或为 null。关联任务时须由发布教师创建，且任务已发布、组在任务分配范围内。`group_ids:[]` 使用全部适用组。201。 |
| GET `/sessions/{session_id}` | 返回 `{session,server_now}`。同班协作教师可查看会话状态。 |
| POST `/sessions/{session_id}/start`、`/end`、`/cancel` | 会话创建教师提交 `{}`，返回 `{session,server_now}`。重复同一已生效动作返回现状。取消限预约中，提前结束限运行中。 |

- `auto_start=true` 使用 `scheduled_start_at` 作为服务器计时原点。手动开始使用服务器落库的 `started_at`。仅预约时 `started_at=null`，不自动开始的会话在到达截止时结束。服务进程启动及各请求入口检查到期，使用数据库时间边界推进，无常驻调度线程。服务停机跨过完整预约窗口的会话保留 `started_at=null`。
- 使用响应中的 `server_now` 加上本地单调时钟差估算服务器时间。运行中的截止为 `scheduled_end_at`，收到提前结束时以 `ended_at` 为准。补传期限见 `supplement_until`，由实际结束起 24 小时，过期后只允许已保存分片的同内容重放。课堂时长上限为 24 小时。
- 会话保存显示用的 IANA 时区名和标准化 UTC 时刻。部署系统有 IANA 数据时校验时区是否存在，本机 Windows 未装时区数据库，当前在本机校验名称格式。前端以本地表单换算 UTC 后提交。
- `can_manage` 可用于显示会话管理和档案入口。模式 `audio`、`audiovisual` 可取得分片采集许可；`preview` 暂为 `recording_supported:false`，录制请求返回 `409 CONFLICT`／`PREVIEW_UNAVAILABLE`。

## 组设备、缓冲与补传

1. 由学生端可见的授权操作检查本机需要的轨道，生成并持久保存一个 `recorder_id` UUID。学生用
   `PUT /sessions/{session_id}/groups/{group_id}/status` 发送
   `{"device_status":"ready","upload_status":"idle","error_code":null,"recorder_id":"<UUID>"}`。
   权限拒绝上报 `denied`，无设备、轨道丢失等可上报 `failed` 加稳定的 `error_code`。
2. 获得 `running` 后用同一 UUID 将设备更新为 `recording`。等待成功和 `recording_started_at` 后开始录制。本节本组的录制许可锁定账号和录制实例。相同实例可在响应丢失后重试 `recording`；不支持其他设备接管同一组的既有录制。省略 UUID 的兼容调用会按登录学生标识设备，正式网页使用 UUID。
3. `PUT /sessions/{session_id}/groups/{group_id}/segments/{sequence}` 使用媒体原始字节。请求头为 `Content-Type`、`X-Start-Ms`、`X-End-Ms` 和 `X-Recorder-Id`；无需另传 `Idempotency-Key`。序号从 0 开始，毫秒值相对会话的 `started_at`，每片最大 16 MiB，时间区间须单调且无重叠。前端可使用支持的 WebM、MP4 或 Ogg 媒体类型，音频模式也接受 WAV、MP3。带编解码参数的 MIME 按基本类型保存。同一组的一次采集使用一个连续录制实例和一致的媒体类型。
4. 分片产生后，将原始字节、时间区间、序号、账号／会话／组／设备标识保存到 IndexedDB，收到服务器确认再移除。首次落库返回 201，同片重放返回同一个 `segment` 和 200；字节、时间或格式改变返回 409。并发处理中可返回 503 `SERVICE_BUSY`，稍后以原内容重试。网络恢复先同步会话和分页分片清单
   `GET /sessions/{session_id}/groups/{group_id}/segments`，再补传未确认条目。页面重载可继续传同一次录制的已落盘数据，未持久化数据可能丢失。
5. 本地单调时钟到已同步截止或收到结束响应时停止采集并释放轨道。断网期间无法收到提前结束的消息；重连后拒收超过实际截止的片。停止后等待浏览器最后一次数据事件，再用状态接口提交 `device_status:"stopped"` 和 `final_sequence`。有缺序时 `upload_status` 不会变成 `complete`，补齐后服务器自动完成。未取得采集许可的离线组不启动；到期时没有合规数据的组保持空档案。
6. 组状态包含 `recording_started_at`、`received_count`、`highest_sequence`、`final_sequence`、`missing_count`、`updated_at` 和 `connection_stale`。运行中最近一次组状态或入库确认距今 30 秒及以上显示联系超时。补传过期且组曾获许可、档案仍未完成时，显示失败，无既有原因时返回 `SUPPLEMENT_EXPIRED`。

常见冲突的 `error.details.reason` 为 `DEVICE_NOT_READY`、`SESSION_NOT_RUNNING`、`RECORDER_CONFLICT`、`OUTSIDE_CAPTURE_WINDOW`、`SUPPLEMENT_CLOSED`、`FINAL_SEQUENCE_CONFLICT`、`SEGMENT_ORDER_CONFLICT`。内容不同但长度相同的重试由 P2 文件服务按摘要拒绝，处理该 409 时以 `error.code` 为准。服务器能校验客户端申报的时间范围，媒体真实采集时戳仍依赖客户端。

## 文字档案和回放

| 方法和路径 | 请求或行为 |
| --- | --- |
| GET `/transcripts?session_id=…` | 可带 `group_id,q,speaker_key,limit,offset`。按时间开始偏移排序。`archive_status=not_imported` 表示对应范围尚无文字，`media_available` 独立标明是否有已保存媒体分片。 |
| POST `/transcripts/import` | 带 `Idempotency-Key`。提交 `{session_id,group_id,source,segments:[{speaker_key,start_ms,end_ms,text}]}`。单次最多 100 段及既有 64 KiB JSON 上限。来源为 `manual` 或 `sample`。已开始的会话可单独导入文字，原音视频缺失状态仍可见。 |
| PATCH `/transcripts/{segment_id}` | `{revision,text}`，也可更改 `start_ms,end_ms`。旧修订号返回 409／`REVISION_CONFLICT`。 |
| GET `/transcripts/{segment_id}/history` | 分页列出原值、新值、版本、改动人及 UTC。 |
| GET `/transcripts/speaker-candidates/{session_id}/{group_id}` | 分页列出本次开始时该组启用学生快照，`{id,display_name}`。 |
| GET `/transcripts/speaker-links/{session_id}/{group_id}` | 分页列出该组说话人标记及当前关联。 |
| PUT `/transcripts/speaker-links/{session_id}/{group_id}/{speaker_key}` | 对已有标记提交 `{student_id,revision}`，null 为解除，`revision` 可省略。用 `encodeURIComponent` 编码说话人标记。 |
| GET `/transcripts/speaker-links/{session_id}/{group_id}/{speaker_key}/history` | 分页列出关联前后、操作者、版本和时间。 |
| GET `/transcripts/export?session_id=…&group_id=…&format=csv` | 主动导出该组档案，支持 `csv` 和 `json`。CSV 对表格公式前缀按文本转义，JSON 保留原文。 |
| GET `/sessions/{session_id}/groups/{group_id}/recording` | 该组完整后，按分片序号提供同一录制的字节流，支持 HTTP Range。`download=1` 时为附件。漏片或未声明末片返回 409／`RECORDING_INCOMPLETE`。 |
| GET `/files/{file_id}/content` | 读取单片；`download=1` 主动下载。会话创建教师和仍在相应组内的原上传者可读取绑定文件。同组学生可读确认清单。 |

文字和完整录制档案由会话创建教师访问。学生组关系在服务端验证，链接只可使用本次本组快照；文字段直接返回当前 `student_id` 和 `speaker_display_name`。回听时先比对段落毫秒值和分片覆盖范围。连续并可播放的录制可相对首片起点定位，未覆盖处显示不可定位。由浏览器封装的媒体在各目标浏览器还需验证可解码和拖动定位。

## 设备与预览验收边界

当前 HTTP 验收使用合成 WAV 和虚构档案，验证服务端授权、持久化、Range 和断线后的分片重试。T03 接入后需在有可见授权入口的 HTTPS 或 localhost 环境验证真实麦克风／摄像头、浏览器 IndexedDB、最终分片边界与实际播放。实时多组预览还需要独立的媒体链路、授权信令和跨网络时的 TURN 或媒体转发能力。部署选型后由两组电脑和教师端单独验证。
