import { path } from "./api.js";

export const states = { scheduled: "已预约", running: "课堂进行中", ended: "课堂已结束", cancelled: "预约已取消", failed: "课堂状态异常" };
export const modes = { audio: "录音", audiovisual: "音视频", preview: "视频预览" };
export const devices = { pending: "设备待授权", ready: "设备就绪", recording: "正在采集",
  stopped: "设备已停止", denied: "设备权限被拒绝", failed: "设备异常" };
export const uploads = { idle: "未上传", uploading: "待传或上传中", offline: "离线待传", failed: "上传失败", complete: "上传完成" };
export const errors = {
  PERMISSION_DENIED: "浏览器拒绝设备权限", NO_DEVICE: "设备或所需轨道不可用", TRACK_ENDED: "采集轨道已断开",
  RECORDER_ERROR: "录制失败", STORAGE_UNAVAILABLE: "本机采集存储不可用", STORAGE_WRITE_FAILED: "本机采集存储写入失败",
  RECORDING_INTERRUPTED: "录制页面已关闭或中断", OUTSIDE_CAPTURE_WINDOW: "末段超出实际采集时间，未归档",
  NO_MEDIA: "未生成可保存的录制片段", SUPPLEMENT_EXPIRED: "补传期限已结束",
  RECORDER_CONFLICT: "本组已有另一台采集设备", DEVICE_NOT_READY: "本机未取得本组采集许可",
  SESSION_NOT_RUNNING: "服务器已停止本次课堂，未开启录制", NOT_CAPTURE_MEMBER: "当前账号不在本节采集名单",
};
export const groupPath = (session, group) => "/sessions/" + session + "/groups/" + group;
export const sessionsPath = classId => path("/sessions", { class_id: classId });

export function serverClock(serverNow) {
  const UTC = Date.parse(serverNow);
  const received = performance.now();
  return () => UTC + performance.now() - received;
}

export function remaining(session, now) {
  const start = session.status === "scheduled" && session.auto_start;
  const boundary = start ? session.scheduled_start_at : session.scheduled_end_at;
  const seconds = Math.max(0, Math.ceil((Date.parse(boundary) - now()) / 1000));
  return (start ? "距开始 " : "距截止 ") + Math.floor(seconds / 60) + " 分 " + seconds % 60 + " 秒";
}
