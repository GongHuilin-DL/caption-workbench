import { onActivated, onBeforeUnmount, onDeactivated } from 'vue'

/**
 * 页面级轮询：仅在 KeepAlive 缓存的页面处于激活态时跑定时器。
 *
 * - 切走页面 → 停定时器（不产生后台请求、不改动页面数据）
 * - 切回页面 → 恢复轮询，但**不重新初始化**页面状态（筛选、表单、展开行保留）
 * - 只有手动刷新浏览器才会让组件重新 onMounted，重置页面
 */
export function usePagePolling(fn: () => void, intervalMs: number) {
  let timer: number | null = null

  const stop = () => {
    if (timer !== null) {
      window.clearInterval(timer)
      timer = null
    }
  }
  const start = () => {
    if (timer === null) timer = window.setInterval(fn, intervalMs)
  }

  onActivated(start)
  onDeactivated(stop)
  onBeforeUnmount(stop)
}
