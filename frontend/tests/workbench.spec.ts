import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { resolve } from 'node:path'

const fixturePath = (file: string) => resolve(import.meta.dirname, '../../data/sample-claim', file)
const screenshotPath = process.env.VERICLAIM_SCREENSHOTS_DIR
const credentials = (role: string) => ({
  username: `demo-${role.toLowerCase()}`,
  password: process.env[`VERICLAIM_${role}_PASSWORD`] || process.env.VERICLAIM_BROWSER_PASSWORD || '',
})

async function login(page: Page, role: string) {
  const { username, password } = credentials(role)
  expect(password, `Set VERICLAIM_${role}_PASSWORD for the disposable demo account`).not.toBe('')
  await page.goto('/#/claims')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Claims overview' })).toBeVisible()
}

async function shot(page: Page, file: string) {
  if (screenshotPath) {
    await page.evaluate(() => document.fonts.ready.then(() => undefined))
    await page.screenshot({ path: resolve(screenshotPath, file), animations: 'disabled' })
  }
}

test('admin can follow the four official results and verify original source and audit', async ({ page }) => {
  const errors: Error[] = []
  page.on('pageerror', (error) => errors.push(error))
  await login(page, 'ADMIN')
  await expect(page.getByRole('cell', { name: '€1,550.00' })).toBeVisible({ timeout: 15000 })
  for (const id of ['001', '002', '003', '004']) {
    await expect(page.getByRole('link', { name: `CLM-SYN-${id}`, exact: true })).toBeVisible()
  }
  await expect(page.getByRole('row').filter({ hasText: 'CLM-SYN-004' }).getByText('Not covered', { exact: true })).toBeVisible()
  await shot(page, '01-claims-desktop.png')
  await page.getByRole('region', { name: 'Claim counts' }).getByRole('link', { name: /Fraud review/ }).click()
  await expect(page.getByRole('link', { name: 'CLM-SYN-002', exact: true })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'CLM-SYN-003', exact: true })).toBeVisible()
  await page.getByRole('region', { name: 'Claim counts' }).getByRole('link', { name: /Visible claims/ }).click()
  await page.getByRole('link', { name: 'CLM-SYN-001', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Covered', exact: true })).toBeVisible()
  await expect(page.getByText('€300.00', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Decision trace' })).toBeVisible()
  await page.evaluate(() => window.scrollTo(0, 0))
  await shot(page, '02-assessment-desktop.png')
  await page.getByRole('button', { name: /Eligible amount.*linked records/ }).click()
  await expect(page.getByText('Verified against the policy registry').first()).toBeVisible()
  const amountRecord = page.locator('.linked-record').filter({ has: page.getByRole('heading', { name: 'Repair amount total' }) })
  await amountRecord.getByLabel('Choose local original').setInputFiles(fixturePath('damage-left-side.svg'))
  await expect(amountRecord.getByText(/differs from the recorded original/)).toBeVisible()
  await amountRecord.getByLabel('Choose local original').setInputFiles(fixturePath('repair-estimate.txt'))
  await expect(amountRecord.getByText('Hash matched')).toBeVisible()
  await amountRecord.getByText('Hash matched').scrollIntoViewIfNeeded()
  await shot(page, '03-evidence-original-desktop.png')
  await page.getByRole('link', { name: 'Evidence register', exact: true }).click()
  const originals = page.getByRole('region', { name: 'Uploaded artifacts' })
  await originals.getByText('Damage image', { exact: true }).click()
  await originals.locator('details[open]').getByLabel('Choose local original').setInputFiles(fixturePath('damage-left-side.svg'))
  await expect(originals.getByRole('img', { name: /Verified original/ })).toBeVisible()
  await originals.scrollIntoViewIfNeeded()
  await shot(page, '07-verified-image-desktop.png')
  await page.getByRole('link', { name: 'Audit', exact: true }).last().click()
  await expect(page.getByText('Audit chain verified')).toBeVisible()

  await page.goto('/#/claims/CLM-SYN-002')
  await expect(page.getByText('Missing required evidence', { exact: true }).first()).toBeVisible()
  await expect(page.locator('.record-register summary').filter({ hasText: /C-03/ })).toBeVisible()
  await page.goto('/#/claims/CLM-SYN-003')
  await expect(page.getByText('Fraud review', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('Material contradiction', { exact: true }).first()).toBeVisible()
  await page.goto('/#/claims/CLM-SYN-004')
  await expect(page.getByRole('heading', { name: 'Not covered', exact: true })).toBeVisible()
  await expect(page.locator('.record-register summary').filter({ hasText: /C-02/ })).toBeVisible()
  expect(errors).toEqual([])
})

test('mobile navigation, focus, tables, and evidence stay inside the viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await login(page, 'AUDITOR')
  await expect(page.getByRole('cell', { name: '€1,550.00' })).toBeVisible({ timeout: 15000 })
  await shot(page, '04-claims-mobile.png')
  await page.keyboard.press('Tab')
  await expect(page.locator(':focus-visible')).toHaveCount(1)
  await page.getByRole('link', { name: 'CLM-SYN-001', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Decision trace' })).toBeVisible()
  await shot(page, '05-assessment-mobile.png')
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible()
  await page.getByRole('button', { name: /Repair amount.*linked records/ }).click()
  await page.locator('.trace-content').scrollIntoViewIfNeeded()
  await shot(page, '09-trace-mobile.png')
  const input = page.locator('.trace-content').getByLabel('Choose local original')
  await input.setInputFiles(fixturePath('repair-estimate.txt'))
  await expect(page.getByText('Hash matched', { exact: true })).toBeVisible()
  const document = page.locator('.preview pre')
  await expect(document).toContainText('Montant total TTC')
  await document.evaluate((node) => node.scrollIntoView({ block: 'center' }))
  await shot(page, '10-original-mobile.png')
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  expect(wide).toBe(false)
})

test('reviewer can claim, release, request information, and record a final override', async ({ page }) => {
  await login(page, 'REVIEWER')
  await page.getByRole('link', { name: 'Review queue', exact: true }).click()
  await expect(page.getByRole('link', { name: 'CLM-SYN-003', exact: true })).toHaveCount(0)
  await page.getByRole('link', { name: 'CLM-SYN-002', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Review task' })).toBeVisible()
  await shot(page, '06-review-desktop.png')
  await page.getByRole('button', { name: 'Claim review task' }).click()
  await page.getByLabel('Action').selectOption('release')
  await page.getByRole('button', { name: 'Release task' }).click()
  await page.getByRole('button', { name: 'Claim review task' }).click()
  await page.getByLabel('Action').selectOption('request_information')
  await page.getByLabel('Reason', { exact: true }).fill('Please supply the repair estimate for review.')
  await shot(page, '06-review-desktop.png')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.locator('.review-workspace textarea').evaluate((node) => node.scrollIntoView({ block: 'center' }))
  await shot(page, '11-review-mobile.png')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.getByRole('button', { name: 'Record information request' }).click()
  await expect(page.getByText('Please supply the repair estimate for review.', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Claim review task' }).click()
  await page.getByLabel('Action').selectOption('override')
  await page.getByLabel('Reason', { exact: true }).fill('Repair evidence is still absent. Leave the claim undetermined.')
  await page.getByRole('group', { name: 'Supporting evidence' }).getByRole('checkbox').first().check()
  await page.getByRole('button', { name: 'Record final decision' }).click()
  await expect(page.getByText('Final human decision', { exact: true })).toBeVisible()
  await expect(page.getByText('Review completed', { exact: true })).toBeVisible()
})

test('submitter sees the generic review route and can upload a new claim', async ({ page }) => {
  await login(page, 'SUBMITTER')
  await page.getByRole('link', { name: 'CLM-SYN-003', exact: true }).click()
  await expect(page.getByText('Specialist review', { exact: true })).toBeVisible()
  await expect(page.getByText('Fraud review', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('navigation', { name: 'Claim sections' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Claims overview' }).click()
  await page.getByRole('link', { name: 'New claim' }).click()
  const id = `CLM-UI-${Date.now()}`
  await page.getByLabel('Import a claim form').setInputFiles({
    name: 'claim.json', mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify({
      claim_id: id, policy_id: 'POL-SYN-AUTO-001', reported_by: 'policyholder',
      incident: { date: '2026-11-17', type: 'collision', description: 'Lateral impact while parking.' },
      estimated_amount_eur: 1850,
    })),
  })
  await expect(page.getByLabel('Claim ID', { exact: true })).toHaveValue(id)
  await shot(page, '08-intake-desktop.png')
  await page.getByLabel('Add supporting files').setInputFiles([fixturePath('damage-left-side.svg'), fixturePath('repair-estimate.txt')])
  await page.getByRole('button', { name: 'Submit claim' }).click()
  await expect(page.getByRole('heading', { name: id, exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Covered', exact: true })).toBeVisible({ timeout: 20000 })
})

test('valid PDF, JPEG and PNG uploads reach the backend and invalid uploads are rejected', async ({ page }) => {
  await login(page, 'SUBMITTER')
  await page.getByRole('link', { name: 'New claim' }).click()
  const id = `CLM-MEDIA-${Date.now()}`
  await page.getByLabel('Import a claim form').setInputFiles({
    name: 'claim.json', mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify({
      claim_id: id, policy_id: 'POL-SYN-AUTO-002', reported_by: 'policyholder',
      incident: { date: '2026-11-20', type: 'collision', description: 'Front impact at low speed.' },
      estimated_amount_eur: 4200,
    })),
  })
  await expect(page.getByLabel('Claim ID', { exact: true })).toHaveValue(id)
  const attachmentInput = page.getByLabel('Add supporting files')
  await attachmentInput.setInputFiles({
    name: 'wrong-content.pdf', mimeType: 'application/pdf', buffer: Buffer.from('Not a PDF'),
  })
  await page.getByRole('button', { name: 'Submit claim' }).click()
  await expect(page.getByRole('alert')).toContainText(/wrong-content\.pdf|type mismatch/i)
  await page.getByRole('button', { name: 'Remove wrong-content.pdf' }).click()
  const images = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 96
    const context = canvas.getContext('2d')!
    context.fillStyle = '#244954'
    context.fillRect(0, 0, 96, 96)
    return ['png', 'jpeg'].map((format) => ({
      name: `photo.${format}`, mimeType: `image/${format}`,
      base64: canvas.toDataURL(`image/${format}`).split(',')[1],
    }))
  })
  for (const image of images) {
    await attachmentInput.setInputFiles({ name: image.name, mimeType: image.mimeType, buffer: Buffer.from(image.base64, 'base64') })
  }
  await attachmentInput.setInputFiles(resolve(import.meta.dirname, 'fixtures/blank.pdf'))
  await page.getByRole('button', { name: 'Submit claim' }).click()
  await expect(page.getByRole('heading', { name: id, exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Undetermined', exact: true })).toBeVisible({ timeout: 20000 })
  await expect(page.getByText('Specialist review', { exact: true })).toBeVisible()
})

test('claim list handles loading, offline errors and real empty search results', async ({ page }) => {
  let showResponse!: () => void
  const holdResponse = new Promise<void>((resolve) => { showResponse = resolve })
  await page.route('**/api/claims?limit=200', async (route) => {
    await holdResponse
    await route.continue()
  })
  await login(page, 'INVESTIGATOR')
  await expect(page.getByText('Loading claims…', { exact: true })).toBeVisible()
  showResponse()
  await expect(page.getByRole('link', { name: 'CLM-SYN-003', exact: true })).toBeVisible()
  await page.unroute('**/api/claims?limit=200')
  await page.getByRole('searchbox', { name: 'Search claims' }).fill('NO-MATCH-5964')
  await expect(page.getByText('No matching claims', { exact: true })).toBeVisible()
  await page.getByRole('searchbox', { name: 'Search claims' }).clear()
  await page.route('**/api/claims?limit=200', (route) => route.abort())
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Could not reach VeriClaim')
  await page.unroute('**/api/claims?limit=200')
  await page.getByRole('button', { name: 'Try again', exact: true }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
})
