import dayjs from 'dayjs'
import { tr } from '../locales/tr'

export function fmtTime(t?: string | null, fmt: string = tr.date.full) {
  return t ? dayjs(t).format(fmt) : '-'
}

export function fmtTimeMinute(t?: string | null) {
  return fmtTime(t, tr.date.minute)
}


export function fmtMsUnit(ms?: number | null) {
  if (ms == null) return '-'
  return ms >= 10_000
    ? `${fmtFixed(ms / 1000, 1)} ${tr.units.seconds}`
    : `${fmtNum(ms, 1)} ${tr.units.milliseconds}`
}

export function fmtDur(s: number) {
  if (s < 90) return `${fmtNum(s, 2)} ${tr.units.seconds}`
  if (s < 5400) return `${Math.floor(s / 60)} ${tr.units.minutes} ${fmtNum(s % 60, 2)} ${tr.units.seconds}`
  return `${Math.floor(s / 3600)} ${tr.units.hours} ${Math.floor((s % 3600) / 60)} ${tr.units.minutes}`
}

/** 毫秒 → 秒（两位小数，慢SQL 阿里云口径） */
export function fmtSec(ms?: number | null) {
  return ms == null ? '-' : fmtFixed(ms / 1000, 2)
}

/** 数值千分位；maxFractionDigits 控制小数上限 */
export function fmtNum(n?: number | null, maxFractionDigits = 0) {
  return n == null ? '-' : n.toLocaleString(tr.locale, { maximumFractionDigits: maxFractionDigits })
}

export function fmtFixed(n?: number | null, digits = 2) {
  return n == null ? '-' : n.toLocaleString(tr.locale, { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function fmtPercent(percent?: number | null, digits = 1) {
  return percent == null ? '-' : (percent / 100).toLocaleString(tr.locale, {
    style: 'percent', minimumFractionDigits: digits, maximumFractionDigits: digits,
  })
}

/** 平均值（保留 1 位小数） */
export function fmtAvg(n?: number | null) {
  return fmtNum(n, 1)
}

/** 占比后缀（分母 = 本次查询全部行合计，TopN 内之和可 < 100%）；固定 2 位小数，
 *  尾巴形态恒为 "| 45.67%"（8~10 字符）——带尾巴的表格列宽按「主值约 12 字符 + 尾巴」预算 150px；
 *  0 / NULL 不显示 */
export function fmtPct(p?: number | null) {
  return p != null && p > 0 ? `| ${fmtPercent(p, 2)}` : ''
}
