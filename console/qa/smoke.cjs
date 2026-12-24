const { chromium } = require('playwright-core')
const fs = require('fs'),
  path = require('path'),
  assert = require('node:assert/strict')
const url = require('url').pathToFileURL(path.resolve('../site/index.html')).href
;(async () => {
  const browser = await chromium.launch({
    ...(process.env.BROWSER_PATH
      ? { executablePath: process.env.BROWSER_PATH }
      : { channel: 'msedge' }),
    headless: true,
  })
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, locale: 'zh-CN' })
    page.setDefaultTimeout(7000)
    const errs = []
    page.on('pageerror', (e) => {
      errs.push(e.message)
      console.error(e)
    })
    page.on('console', (m) => {
      if (m.type() === 'error' || m.type() === 'warning') console.log(m.text().slice(0, 250))
    })
    const size = (width, height) => page.setViewportSize({ width, height })
    const wait = async (ms = 500) => page.waitForTimeout(ms)
    const sel = (s) => page.locator(s)
    const click = (s) => page.locator(s).first().click()
    const btn = (name) => page.getByRole('button', { name, exact: true })
    const goto = async () => {
      await page.goto(url)
      await wait(760)
    }

    const option = async (label, name) => {
      await page.getByRole('combobox', { name: label }).click()
      await page.getByRole('option', { name, exact: true }).click()
    }
    const esc = async () => {
      await page.keyboard.press('Escape')
      await sel('.dialog').waitFor({ state: 'hidden' })
    }
    const contains = async (s, text) => {
      await sel(s).filter({ hasText: text }).first().waitFor()
    }
    const overview = () => click('.brand')
    const checkWidth = async () => {
      const clipped = await page.evaluate(() =>
        [
          ...document.querySelectorAll(
            '.card,.tabs,.record-row,.dialog,.lab-row,.metric,.hero-body,.plot-tip,.record-toolbar *:is(button,input),.chart-card .picker,.key-list,.spark',
          ),
        ]
          .filter((el) => {
            const { left, right } = el.getBoundingClientRect()
            return left < -1 || right > innerWidth + 1 || el.scrollWidth > el.clientWidth + 3
          })
          .map((el) => [
            el.className.toString(),
            el.scrollWidth,
            el.clientWidth,
            el.getBoundingClientRect().right,
          ]),
      )
      assert.deepEqual(
        clipped,
        [],
        'Overflow at ' + page.viewportSize().width + 'px ' + JSON.stringify(clipped),
      )
    }
    await goto()
    await contains('h1', '运行概览')
    await contains('.metric', '64,008')
    await sel('.plot').hover()
    await contains('.plot-tip', 'P95')
    await option('趋势指标', 'Token 用量')
    await option('评测轮次', '第 2 轮')
    await sel('.plot').focus()
    await page.keyboard.press('ArrowRight')
    await contains('.plot-tip', '输入')
    await btn('输入').click()
    assert.equal(await btn('输入').getAttribute('aria-pressed'), 'false')
    await option('评测版本', '评测版本 v1')
    await contains('.metric', '201 次通过 · 3 次失败')
    await click('.tabs a:nth-child(2)')
    await option('运行状态', '未通过')
    assert.equal(await sel('.record-row').count(), 3)
    await click('.record-row')
    await sel('.issue').waitFor()
    await contains('.issue', 'group_errors')
    await contains('.issue', 'count_levels')
    await btn('收藏记录').click()
    await contains('.toast', '已收藏')
    await esc()
    await btn('仅看收藏').click()
    assert.equal(await sel('.record-row').count(), 1)
    await page.reload()
    await btn('本地工作区').click()
    await click('.dialog .primary')
    await contains('.records-foot', '共 1 次运行')
    console.log('PASS  charts, version switching, failed runs, detail and bookmarks')
    for (const f of ['csv', 'json']) {
      await btn('导出报告').click()
      if (f === 'json') await click('.export-choice:nth-child(2)')
      const dl = page.waitForEvent('download')
      await btn('下载 ' + f.toUpperCase()).click()
      const file = await dl,
        content = fs.readFileSync(await file.path(), 'utf8')
      assert.equal(file.suggestedFilename(), 'TaskForge-v1.' + f)
      if (f === 'csv') assert.equal(content.trim().split('\n').length, 205)
      else assert.equal(JSON.parse(content).rows.filter((r) => !r.passed).length, 3)
    }
    console.log('PASS  CSV and JSON export contents')
    await page.keyboard.press('Control+k')
    await sel('.dialog input').fill('复用')
    await click('.hit')
    await contains('.records-foot', '共 3 次运行')
    await sel('.filter-input input').fill('test-nonexistent-00000')
    await btn('重置筛选').click()
    await btn('下一页').click()
    await contains('.records-foot', '2 / 17')
    await option('排序方式', '最早优先')
    await contains('.record-row:first-of-type', '#1')
    await option('评测版本', '评测版本 v6')
    await overview()
    await click('.key-item')
    await contains('.records-foot', '共 48 次运行')
    await btn('显示设置').click()
    await page.getByRole('switch').nth(0).click()
    await page.getByRole('switch').nth(1).click()
    await btn('完成').click()
    await sel('.app.dense.still').waitFor()
    console.log('PASS  keyboard search, empty state, paging, sorting, scenario filter and settings')
    await click('.tabs a:nth-child(3)')
    await contains('main', '31.45%')
    await option('报表实验组', '初版 · 口语问法')
    await click('.lab-row')
    await contains('.dialog', '模型建议')
    await esc()
    await btn('日志回查').click()
    await option('日志长度', '350 行日志')
    await contains('main', '超过保护线')
    await contains('.lab-code', 'VIOLET-25')
    await click('.lab-row')
    await contains('main', 'MARK-V2')
    console.log('PASS  paired experiments and long-log recall')
    await overview()
    await btn('体验回放').click()
    assert.equal(await sel('.timeline-item').count(), 8)
    await click('.timeline-item:nth-child(5)')
    await contains('.step-view', '验收器')
    await click('.catalog button:nth-child(2)')
    await btn('下一步').click()
    await btn('下一步').click()
    await contains('.ctx-info', '摘要')
    await btn('查看最终报告').click()
    await contains('.report-view', '50.25')
    await esc()
    await click('.catalog button:nth-child(3)')
    assert.equal(await sel('.timeline-item').count(), 23)
    await click('.catalog button:nth-child(4)')
    await btn('播放轨迹').click()
    await btn('暂停回放').click()
    assert.equal(await sel('.timeline-item').count(), 5)
    console.log('PASS  read-only decision replay, checkpoints and reports')
    for (const [hash, count, step] of [
      ['plan/10', 23, 10],
      ['files/3', 4, 3],
      ['investigation/5', 8, 5],
      ['audit', 5, 1],
      ['plan/999', 23, 1],
      ['unknown', 8, 1],
    ]) {
      await page.goto(url + '#studio/' + hash)
      await contains('.step-view', '第 ' + step + ' 步')
      assert.equal(await sel('.timeline-item').count(), count)
    }
    await click('.catalog button:nth-child(3)')
    await click('.timeline-item:nth-child(22)')
    await page.waitForURL(url + '#studio/plan/22')
    await page.reload()
    await contains('.step-view', '12 个分区')
    console.log('PASS  direct README links and refresh at the selected step')
    for (const w of [320, 360, 390, 600, 768, 1024, 1280, 1440]) {
      await size(w, 844)
      await overview()
      await wait(145)
      await checkWidth()
      await sel('.plot').hover()
      await checkWidth()
      await click('.tabs a:nth-child(2)')
      await checkWidth()
      await click('.record-row')
      await wait(290)
      await checkWidth()
      await esc()
      await click('.tabs a:nth-child(3)')
      await checkWidth()
      await click('.tabs a:nth-child(4)')
      await checkWidth()
      console.log('PASS ', w + 'px')
    }
    const mobile = await browser.newPage({
      isMobile: true,
      hasTouch: true,
      viewport: { width: 360, height: 790 },
      reducedMotion: 'reduce',
    })
    mobile.on('pageerror', (e) => errs.push(e.message))
    await mobile.goto(url)
    await mobile.locator('.app.still').waitFor({ timeout: 5000 })
    await mobile.locator('.plot').tap()
    await mobile.waitForTimeout(200)
    assert.equal(await mobile.locator('.plot-tip').count(), 1)
    await mobile.locator('h1').tap()
    assert.equal(await mobile.locator('.plot-tip').count(), 0)
    await mobile.close()
    console.log('PASS  touch tooltip and reduced motion')
    assert.deepEqual(errs, [])
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
