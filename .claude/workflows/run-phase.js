export const meta = {
  name: 'run-phase',
  description: 'Run one project phase: a fresh agent per task, a separate agent to test it, then one commit and push',
  whenToUse: 'Build a phase listed in docs/phases/README.md. Pass {"phase": <number>}.',
  phases: [
    { title: 'Tasks', detail: 'One fresh builder and one fresh tester per task' },
    { title: 'Phase check', detail: 'Full test suite and phase acceptance criteria' },
    { title: 'Ship', detail: 'One commit and one push' },
  ],
}

// Task briefs live in docs/phases/<file>. Keep this manifest in sync with them.
const PHASES = {
  0: { file: '0-smoke.md', commit: null, tasks: ['0.1'] },
  1: { file: '1-score.md', commit: 'feat: add scannability score', tasks: ['1.1', '1.2', '1.3', '1.4', '1.5'] },
  2: { file: '2-gpu.md', commit: 'feat: generate and improve QR images on the Mac GPU', tasks: ['2.1', '2.2', '2.3', '2.4'] },
  3: { file: '3-api.md', commit: 'feat: add local API with job queue and storage', tasks: ['3.1', '3.2', '3.3', '3.4'] },
  4: { file: '4-ui.md', commit: 'feat: add web interface', tasks: ['4.1', '4.2', '4.3', '4.4', '4.5', '4.6'] },
  5: { file: '5-improve.md', commit: 'feat: add image improvement from the interface', tasks: ['5.1', '5.2'] },
  6: { file: '6-packaging.md', commit: 'feat: add one-command install and launch', tasks: ['6.1', '6.2', '6.3', '6.4'] },
  7: { file: '7-docs.md', commit: 'docs: add README, licences and agent guide', tasks: ['7.1', '7.2', '7.3'] },
  8: { file: '8-benchmark.md', commit: 'test: add end-to-end check and benchmark results', tasks: ['8.1', '8.2', '8.3'] },
}

const MAX_FIX_ROUNDS = 2
const TRAILER = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['done', 'blocked'] },
    summary: { type: 'string', description: 'What changed, in two sentences at most' },
    filesChanged: { type: 'array', items: { type: 'string' } },
    testCommands: { type: 'array', items: { type: 'string' }, description: 'Exact commands that were run' },
    testOutcome: { type: 'string', description: 'Pass and fail counts copied from the real output' },
    blocker: { type: 'string', description: 'Only when blocked: what is missing and what the user must do' },
  },
  required: ['status', 'summary', 'filesChanged', 'testCommands', 'testOutcome'],
}

const CHECK_SCHEMA = {
  type: 'object',
  properties: {
    passed: { type: 'boolean' },
    commandsRun: { type: 'array', items: { type: 'string' } },
    evidence: { type: 'string', description: 'Pass and fail counts copied from the real output' },
    failures: {
      type: 'array',
      items: { type: 'string' },
      description: 'Each unmet criterion or failing test, with enough detail for someone else to fix it',
    },
    userCheck: {
      type: 'string',
      description: 'Phase check only, in French: the command the user should run and what they should see',
    },
  },
  required: ['passed', 'commandsRun', 'evidence', 'failures'],
}

const SHIP_SCHEMA = {
  type: 'object',
  properties: {
    status: { type: 'string', enum: ['pushed', 'refused'] },
    commit: { type: 'string', description: 'Full SHA of the pushed commit' },
    reason: { type: 'string', description: 'Only when refused' },
  },
  required: ['status'],
}

const phaseId = args && typeof args === 'object' ? args.phase : args
const current = PHASES[phaseId]
if (!current) throw new Error(`Unknown phase "${phaseId}". Pass {"phase": <number>} with one of: ${Object.keys(PHASES).join(', ')}`)
const brief = `docs/phases/${current.file}`

// Optional: {"phase": 1, "from": "1.5"} restarts at a task, keeping earlier tasks' work.
const from = args && typeof args === 'object' ? args.from : undefined
const startAt = from ? current.tasks.indexOf(from) : 0
if (startAt < 0) throw new Error(`Task "${from}" is not in phase ${phaseId}: ${current.tasks.join(', ')}`)
const resumeNote = from ? '\nAn earlier attempt may have left work for this task in the repository. Keep what meets the brief as it stands now and change the rest.\n' : ''

function buildPrompt(id, failures) {
  const fixing = failures
    ? `\nA previous attempt at this task did not pass an independent test. Fix exactly these points, then run the tests again:\n${failures.map(f => `- ${f}`).join('\n')}\n`
    : ''
  return `You build exactly one task of this project: task ${id}.
Your brief is the section "### ${id}" of ${brief}. Read that section and the parts of docs/architecture.md it needs. Do not work on other tasks.
${fixing}${resumeNote}
Write the code and its tests, then run those tests and read their real output.
A single foreground command may run for at most 10 minutes: set its timeout to 600000. A background command stops counting once you return, so never return while one you need is running. Run GPU tests in the foreground, one test file at a time. Split long measurements into foreground commands that each fit the limit.
Do not commit or push: a later step does that.
If something outside your control stops you (missing permission, missing hardware, a decision only the user can make), return status "blocked" and say what is needed. Do not fake or skip a test to get past it.`
}

function testPrompt(id) {
  return `You independently test task ${id} of this project. Someone else built it and you did not see how.
Read the section "### ${id}" of ${brief}, in particular its acceptance criteria.
Run the tests yourself and check each acceptance criterion by running something, not by reading the code alone. Try at least one case the builder may not have considered.
A single foreground command may run for at most 10 minutes: set its timeout to 600000. A background command stops counting once you return, so never return while one you need is running. Run GPU tests in the foreground, one test file at a time, for example "uv run pytest -m gpu backend/tests/test_demo.py", and add up the counts. Size your extra checks to finish well within that limit, for example with fewer cases. A check you made too long is not a failure of the task.
Do not change any file except temporary files outside the repository, and do not commit.
Set passed to true only if every criterion is met, with evidence copied from real output. If you cannot run a check, that is a failure: say so.`
}

function phaseCheckPrompt() {
  return `You check that a whole project phase is complete. Someone else built it and you did not see how.
Read the sections "## Goal", "## Phase acceptance" and "## What the user checks" of ${brief}.
Run the full test suite and check each phase acceptance criterion by running something. Run any command listed under "What the user checks" yourself first, and confirm that the expected result really appears.
A single foreground command may run for at most 10 minutes: set its timeout to 600000. A background command stops counting once you return, so never return while one you need is running. Run the full test suites in the foreground, with the GPU tests one test file at a time, for example "uv run pytest -m gpu backend/tests/test_demo.py", and add up the counts. Size any extra check to finish well within that limit.
Do not change any file except temporary files outside the repository, and do not commit.
Set passed to true only if everything is met, with evidence copied from real output.
In userCheck, write in French, from that section, the exact command the user should run and what they should see.`
}

function shipPrompt() {
  return `Create one commit for this finished phase and push it. Follow these steps exactly and stop at the first problem.
1. Run "git branch --show-current". It must print main, otherwise refuse.
2. Run "git status --short" and look at the changes. Refuse if they include model weights (*.safetensors, *.ckpt, *.bin, *.pth, *.caffemodel), anything in outputs/ or models/, .venv, node_modules, .env files, .claude/settings.local.json or secrets. Refuse if there is nothing to commit.
3. Run "git add -A".
4. Commit with this exact message, as two paragraphs (use two -m flags):
${current.commit}

${TRAILER}
5. Run "git push origin main". Never use a force option.
6. Run "git rev-parse HEAD" and "git status -sb", and confirm main is not ahead of origin/main.
Return status "pushed" with the full commit SHA, or "refused" with the reason. Change no other file.`
}

async function buildAndTest({ label, group, build, test }) {
  let failures = null
  for (let round = 0; round <= MAX_FIX_ROUNDS; round++) {
    if (build) {
      const built = await agent(build(failures), { label: `build ${label}${round ? ` (fix ${round})` : ''}`, phase: group, schema: BUILD_SCHEMA })
      if (!built) return { ok: false, reason: `${label}: the builder agent did not finish` }
      if (built.status === 'blocked') return { ok: false, blocked: true, reason: `${label}: ${built.blocker || built.summary}` }
    } else if (failures) {
      const fixed = await agent(buildPrompt(`phase ${phaseId}`, failures).replace(`Your brief is the section "### phase ${phaseId}" of ${brief}. Read that section and the parts of docs/architecture.md it needs. Do not work on other tasks.`, `Your brief is ${brief}. Fix only what is listed below.`), { label: `fix ${label} (${round})`, phase: group, schema: BUILD_SCHEMA })
      if (!fixed) return { ok: false, reason: `${label}: the fix agent did not finish` }
      if (fixed.status === 'blocked') return { ok: false, blocked: true, reason: `${label}: ${fixed.blocker || fixed.summary}` }
    }
    const checked = await agent(test(), { label: `test ${label}${round ? ` (${round})` : ''}`, phase: group, schema: CHECK_SCHEMA })
    if (!checked) return { ok: false, reason: `${label}: the test agent did not finish` }
    if (checked.passed) return { ok: true, check: checked }
    failures = checked.failures.length ? checked.failures : [checked.evidence]
    log(`${label}: test failed, ${MAX_FIX_ROUNDS - round} fix round(s) left`)
  }
  return { ok: false, reason: `${label}: still failing after ${MAX_FIX_ROUNDS} fix rounds`, failures }
}

phase('Tasks')
const done = []
for (const id of current.tasks.slice(startAt)) {
  log(`Task ${id}`)
  const result = await buildAndTest({
    label: id,
    group: 'Tasks',
    build: failures => buildPrompt(id, failures),
    test: () => testPrompt(id),
  })
  if (!result.ok) return { phase: phaseId, status: result.blocked ? 'blocked' : 'failed', tasksDone: done, stoppedAt: id, reason: result.reason, failures: result.failures || [], committed: false }
  done.push(id)
}

phase('Phase check')
const phaseResult = await buildAndTest({ label: 'phase', group: 'Phase check', build: null, test: phaseCheckPrompt })
if (!phaseResult.ok) return { phase: phaseId, status: phaseResult.blocked ? 'blocked' : 'failed', tasksDone: done, stoppedAt: 'phase check', reason: phaseResult.reason, failures: phaseResult.failures || [], committed: false }

if (!current.commit) {
  log('No commit for this phase')
  return { phase: phaseId, status: 'passed', tasksDone: done, committed: false, evidence: phaseResult.check.evidence, userCheck: phaseResult.check.userCheck }
}

phase('Ship')
const shipped = await agent(shipPrompt(), { label: 'commit and push', phase: 'Ship', schema: SHIP_SCHEMA })
if (!shipped || shipped.status !== 'pushed') return { phase: phaseId, status: 'not-shipped', tasksDone: done, reason: shipped ? shipped.reason : 'the ship agent did not finish', committed: false }

return { phase: phaseId, status: 'shipped', tasksDone: done, committed: true, commit: shipped.commit, evidence: phaseResult.check.evidence, userCheck: phaseResult.check.userCheck }
