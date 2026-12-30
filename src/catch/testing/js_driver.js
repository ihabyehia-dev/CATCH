/* CATCH's bounded reporter bridge. Executed only inside an authorized backend. */
'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const framework = process.argv[1];
const START = 'CATCH_FRAMEWORK_REPORT_START_V1';
const END = 'CATCH_FRAMEWORK_REPORT_END_V1';
if (!['vitest', 'jest'].includes(framework)) process.exit(2);
const cli = framework === 'vitest' ? 'vitest/vitest.mjs' : 'jest/bin/jest.js';
const locations = [path.join(process.cwd(), 'node_modules'), '/opt/catch/node_modules'];
let cliPath = '';
for (const location of locations) {
  const candidate = path.join(location, cli);
  if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) { cliPath = candidate; break; }
}
if (!cliPath) {
  process.stderr.write('CATCH_FRAMEWORK_TOOLCHAIN_MISSING\n');
  process.exit(7);
}
const reportFile = path.join(os.tmpdir(), `catch-${crypto.randomUUID()}.json`);
const args = framework === 'vitest'
  ? [cliPath, 'run', '--reporter=json', `--outputFile=${reportFile}`, '--maxWorkers=1', '--maxConcurrency=1', '--no-file-parallelism', '--no-cache']
  : [cliPath, '--json', `--outputFile=${reportFile}`, '--runInBand', '--no-cache', '--watch=false'];
const result = spawnSync(process.execPath, args, {
  shell: false,
  cwd: process.cwd(),
  timeout: 110000,
  maxBuffer: 2 * 1024 * 1024,
  env: { ...process.env, CI: '1', NO_COLOR: '1', FORCE_COLOR: '0' },
  stdio: ['ignore', 'pipe', 'pipe'],
  windowsHide: true,
});
let exitCode = Number.isInteger(result.status) ? result.status : 1;
if (result.error) {
  process.stderr.write('CATCH_FRAMEWORK_LAUNCH_FAILED\n');
  process.exit(exitCode || 1);
}
try {
  const stat = fs.statSync(reportFile);
  if (stat.size < 1 || stat.size > 7_000_000) throw new Error('invalid report size');
  const parsed = JSON.parse(fs.readFileSync(reportFile, 'utf8'));
  if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.testResults)) {
    throw new Error('invalid report shape');
  }
  const payload = JSON.stringify({ schema_version: 1, exit_code: exitCode, report: parsed });
  if (Buffer.byteLength(payload, 'utf8') > 8_000_000) throw new Error('report too large');
  process.stdout.write(`\n${START}\n${payload}\n${END}\n`);
} catch {
  process.stderr.write('CATCH_FRAMEWORK_REPORT_MISSING\n');
  exitCode = exitCode || 1;
} finally {
  try { fs.unlinkSync(reportFile); } catch { /* scoped tmpfs cleans up */ }
}
process.exit(exitCode);
