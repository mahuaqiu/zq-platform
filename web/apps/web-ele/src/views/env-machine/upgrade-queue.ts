/** 升级队列里等待中的机器数（列表里混着已完成/失败的记录，不能直接用 total） */
export function countWaiting(items: Array<{ status: string }>): number {
  return items.filter((item) => item.status === 'waiting').length;
}
