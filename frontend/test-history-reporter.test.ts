import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { TestResult } from 'vitest/node'
import TestHistoryReporter from './test-history-reporter.ts'

let spool: string

beforeEach(() => {
  spool = mkdtempSync(join(tmpdir(), 'history-'))
  vi.stubEnv('BWTIDY_TEST_HISTORY_SPOOL', spool)
  vi.stubEnv('BWTIDY_TEST_HISTORY_SUITE', undefined)
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
  rmSync(spool, { recursive: true, force: true })
})

function example(result: TestResult) {
  return {
    module: { moduleId: resolve('src/example.test.ts') },
    fullName: 'group > example',
    result: () => result,
    diagnostic: () => ({
      startTime: 1000, duration: 250, slow: false, heap: undefined,
      retryCount: 0, repeatCount: 0, flaky: false,
    }),
  }
}

function rows(suite = 'frontend') {
  const path = join(spool, `vitest-${suite}-${process.pid}.jsonl`)
  return readFileSync(path, 'utf8').trim().split('\n').map(line => JSON.parse(line))
}

test('records results, skips and timeouts with Vitest timings', () => {
  const reporter = new TestHistoryReporter()
  reporter.onTestCaseResult(example({ state: 'passed', errors: undefined }))
  const error = { message: 'unexpected', stack: 'at line 7', diff: '-old\n+new' }
  reporter.onTestCaseResult(example({ state: 'failed', errors: [error] }))
  reporter.onTestCaseResult({
    ...example({ state: 'skipped', note: 'offline', errors: undefined }),
    diagnostic: () => undefined,
  })
  reporter.onTestCaseResult(example({
    state: 'failed', errors: [{ message: 'Test timed out in 10000ms.' }],
  }))

  const records = rows()
  expect(records).toHaveLength(4)
  expect(records[0]).toEqual({
    suite: 'frontend', file: 'src/example.test.ts',
    test_id: 'src/example.test.ts > group > example',
    started_at: '1970-01-01T00:00:01.000+00:00',
    stopped_at: '1970-01-01T00:00:01.250+00:00',
    duration_s: 0.25, setup_s: null, call_s: null, teardown_s: null,
    status: 'passed', skip_reason: null, worker: null, stack: null, fail_info: null,
  })
  expect(records[1]).toMatchObject({ status: 'failed', fail_info: 'unexpected\nat line 7\n-old\n+new' })
  expect(records[2]).toMatchObject({ status: 'skipped', skip_reason: 'offline', duration_s: 0 })
  expect(records[3]).toMatchObject({ status: 'timeout', fail_info: 'Test timed out in 10000ms.' })
})

test('keeps both ends of a long failure within the byte limit', () => {
  vi.stubEnv('BWTIDY_TEST_HISTORY_SUITE', 'frontend-coverage')
  const message = 'start' + '€'.repeat(30000) + 'end'
  new TestHistoryReporter().onTestCaseResult(example({ state: 'failed', errors: [{ message }] }))
  const [record] = rows('frontend-coverage')
  expect(record.suite).toBe('frontend-coverage')
  expect(Buffer.byteLength(record.fail_info)).toBeLessThanOrEqual(65536)
  expect(record.fail_info).toMatch(/^start€+\n\.\.\. \d+ bytes cut \.\.\.\n€+end$/)
})

test('a missing spool warns only once and leaves the suite running', () => {
  const warning = vi.spyOn(console, 'error').mockImplementation(() => {})
  const reporter = new TestHistoryReporter()
  const passed = example({ state: 'passed', errors: undefined })
  vi.stubEnv('BWTIDY_TEST_HISTORY_SPOOL', undefined)
  reporter.onTestCaseResult(passed)
  expect(warning).not.toHaveBeenCalled()
  vi.stubEnv('BWTIDY_TEST_HISTORY_SPOOL', join(spool, 'missing'))
  reporter.onTestCaseResult(passed)
  reporter.onTestCaseResult(passed)
  expect(warning).toHaveBeenCalledOnce()
  expect(warning).toHaveBeenCalledWith('test-history:', expect.any(String))
})
