/**
 * 测试报告列表共用格式化工具（列表/日报两视图与详情页复用，替代原先两处复制）。
 */

function pad(n: number): string {
  return String(n).padStart(2, '0');
}

function toDate(time: null | string): Date | null {
  if (!time) return null;
  const date = new Date(time);
  return Number.isNaN(date.getTime()) ? null : date;
}

function hm(date: Date): string {
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function ymd(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** YYYY-MM-DD HH:mm，无值返回 -- */
export function formatExecuteTime(time: null | string): string {
  const date = toDate(time);
  return date ? `${ymd(date)} ${hm(date)}` : '--';
}

/** 解析 YYYY-MM-DD 为本地 Date（非法分段取默认值） */
function parseYmd(date: string): Date {
  const [y = 1970, m = 1, d = 1] = date.split('-').map(Number);
  return new Date(y, m - 1, d);
}

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

/** 星期几的中文名 */
export function formatWeekday(date: string): string {
  return WEEKDAYS[parseYmd(date).getDay()] ?? '';
}

/** 日期加减 N 天，返回 YYYY-MM-DD */
export function shiftDays(date: string, days: number): string {
  const shifted = parseYmd(date);
  shifted.setDate(shifted.getDate() + days);
  return ymd(shifted);
}

/** 日报标题：今天 → "今天 03-29"，昨天 → "昨天 03-28"，其余 → "周六 03-27" */
export function formatDayTitle(date: string): string {
  const today = todayStr();
  if (date === today) return `今天 ${date.slice(5)}`;
  if (date === shiftDays(today, -1)) return `昨天 ${date.slice(5)}`;
  return `${formatWeekday(date)} ${date.slice(5)}`;
}

/** 业务日窗口文案：03-28 15:00 → 03-29 15:00 */
export function formatDayRange(date: string): string {
  return `${shiftDays(date, -1).slice(5)} 15:00 → ${date.slice(5)} 15:00`;
}

/** 数字加千分位：1,024 */
export function formatCount(value: number): string {
  return value.toLocaleString('en-US');
}

/** 日报时间线标签：与业务日同日→"今天 HH:mm"，前一天→"昨天 HH:mm"，其余→"MM-DD HH:mm" */
export function formatDayLabel(
  time: null | string,
  businessDate: string,
): string {
  const date = toDate(time);
  if (!date) return '--';
  const dayStr = ymd(date);
  const biz = parseYmd(businessDate);
  const prev = new Date(biz);
  prev.setDate(prev.getDate() - 1);
  if (dayStr === ymd(biz)) return `今天 ${hm(date)}`;
  if (dayStr === ymd(prev)) return `昨天 ${hm(date)}`;
  return `${dayStr.slice(5)} ${hm(date)}`;
}

/** 同比变化文本；没有上次执行返回 — */
export function formatCompareChange(change: null | number): string {
  if (change === null) return '—';
  if (change > 0) return `↑${change}`;
  if (change < 0) return `↓${Math.abs(change)}`;
  return '→0';
}

/** 同比颜色类（EP 语义类名，样式在组件内定义）；没有上次执行时不画徽标 */
export function getCompareClass(change: null | number): string {
  if (change === null) return 'is-none';
  if (change > 0) return 'is-danger';
  if (change < 0) return 'is-success';
  return 'is-muted';
}

/** 通过率颜色类：≥80 成功，<80 警告 */
export function getPassRateClass(rate: string): string {
  return Number.parseFloat(rate) >= 80 ? 'is-success' : 'is-warning';
}

/** 当天日期字符串 YYYY-MM-DD（本地时区） */
export function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
