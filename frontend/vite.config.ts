/// <reference types="vitest/config" />
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import TestHistoryReporter from './test-history-reporter.ts'

export default defineConfig({
  plugins: [react()],
  server: {
    // The gateway serves /api, /gateway and the docs site at /docs in production. In dev, Vite proxies
    // them. BWTIDY_API points it at the backend of the dev stack, whose port scripts/dev-vault picks
    // per worktree.
    proxy: {
      '/api': process.env.BWTIDY_API ?? 'http://127.0.0.1:8000',
      '/gateway': process.env.BWTIDY_API ?? 'http://127.0.0.1:8000',
      '/docs': process.env.BWTIDY_API ?? 'http://127.0.0.1:8000',
    },
  },
  test: {
    environment: 'jsdom',
    ...(process.env.BWTIDY_TEST_HISTORY_SPOOL
      ? { reporters: ['default', new TestHistoryReporter()] }
      : {}),
    // The tests that wait on a poll or a delay move a fake clock (waitForPolls in test-utils.tsx),
    // but a test that renders AG Grid still takes up to about 4 s while every core runs a test file.
    // Testing Library's asyncUtilTimeout (test-setup.ts) stays below it, so a findBy fails with its
    // own message first.
    testTimeout: 10_000,
    setupFiles: ['./src/test-setup.ts'],
    // Only scripts/coverage turns it on (--coverage.enabled). Its reports go to a temporary
    // directory, never into the repo.
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: [
        'src/**/*.test.{ts,tsx}',
        'src/test-setup.ts',
        'src/test-utils.tsx',
        'src/grid/testSupport.tsx',
      ],
      reporter: ['text-summary', 'text'],
      reportsDirectory: join(tmpdir(), 'bwtidy-frontend-coverage'),
      thresholds: { statements: 90 },
    },
  },
})
