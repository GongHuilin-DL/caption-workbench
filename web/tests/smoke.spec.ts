import { expect, test } from '@playwright/test'

test('冒烟：核心路由可达 + 工作台渲染', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveURL(/\/workbench/)
  await expect(page.getByText('① 选择图片')).toBeVisible()
  for (const [name, path] of [['队列', 'queues'], ['任务', 'tasks'], ['模型', 'models'],
    ['设置', 'settings'], ['主题', 'themes'], ['系统', 'system'], ['历史', 'history']]) {
    await page.getByText(name, { exact: true }).first().click()
    await expect(page).toHaveURL(new RegExp(`/${path}`))
  }
})

test('冒烟：后端健康与 SSE 事件面板', async ({ page }) => {
  await page.goto('/system')
  await expect(page.locator('.health').first()).toContainText('"ok": true')
  await expect(page.getByText('环境自检')).toBeVisible()
})

test('冒烟：主题切换持久化', async ({ page }) => {
  await page.goto('/themes')
  await page.getByText('亮色 · 默认').click()
  await page.reload()
  await expect(page.getByText('当前')).toBeVisible()
  await page.getByText('暗色 · 默认').click()
})
