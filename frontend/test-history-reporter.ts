import { appendFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import type { Reporter, TestCase } from 'vitest/node'

const limit = 64 * 1024

function capped(text: string): string {
  const data = Buffer.from(text)
  if (data.length <= limit) return text
  const size = (limit - 32) / 2
  let left = size
  let right = data.length - size
  while ((data[left] & 0xc0) === 0x80) left--
  while ((data[right] & 0xc0) === 0x80) right++
  return data.toString('utf8', 0, left) + `\n... ${right - left} bytes cut ...\n`
    + data.toString('utf8', right)
}

function stamp(ms: number): string {
  return new Date(ms).toISOString().replace('Z', '+00:00')
}

type Case = Pick<TestCase, 'fullName' | 'result' | 'diagnostic'> & {
  module: Pick<TestCase['module'], 'moduleId'>
}

export default class TestHistoryReporter implements Reporter {
  private disabled = false

  onTestCaseResult(testCase: Case) {
    const spool = process.env.BWTIDY_TEST_HISTORY_SPOOL
    if (!spool || this.disabled) return
    try {
      const suite = process.env.BWTIDY_TEST_HISTORY_SUITE || 'frontend'
      const file = relative(process.cwd(), testCase.module.moduleId)
      const result = testCase.result()
      if (result.state === 'pending') return
      const diagnostic = testCase.diagnostic()
      const start = diagnostic?.startTime ?? Date.now()
      const duration = diagnostic?.duration ?? 0
      const errors = result.state === 'failed' ? result.errors : []
      const timeout = errors.some(error => /test timed out/i.test(error.message))
      const row = {
        suite,
        test_id: `${file} > ${testCase.fullName}`,
        file,
        started_at: stamp(start),
        stopped_at: stamp(start + duration),
        duration_s: duration / 1000,
        setup_s: null,
        call_s: null,
        teardown_s: null,
        status: timeout ? 'timeout' : result.state,
        skip_reason: result.state === 'skipped' ? result.note ?? null : null,
        worker: null,
        stack: null,
        fail_info: errors.length
          ? capped(errors.flatMap(e => [e.message, e.stack, e.diff]).filter(Boolean).join('\n'))
          : null,
      }
      appendFileSync(join(spool, `vitest-${suite}-${process.pid}.jsonl`), JSON.stringify(row) + '\n')
    } catch (error) {
      this.disabled = true
      console.error('test-history:', String(error).replace(/[\r\n]+/g, ' '))
    }
  }
}
