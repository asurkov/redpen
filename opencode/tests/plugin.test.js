// redpen's plugin for OpenCode, run as OpenCode runs it, on a stand-in for its context: the hooks it
// registers are called around edits, with redpen's own scripts and a home of the test's own.
// Run it: node --test ~/.claude/skills/redpen/opencode/tests/plugin.test.js   (Node 24 on, for the types)
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { after, afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const redpen = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const home = realpathSync(mkdtempSync(join(tmpdir(), 'redpen-opencode-')));
process.env.HOME = home;
process.env.PYTHONDONTWRITEBYTECODE = '1';
mkdirSync(join(home, '.claude/skills'), { recursive: true });
symlinkSync(redpen, join(home, '.claude/skills/redpen'));
// Read once the home is the test's: the plugin takes its places from it as it loads.
const { default: plugin } = await import('../plugin/index.ts');

let stop;
afterEach(() => stop?.());
after(() => rmSync(home, { recursive: true, force: true }));

test('an edit is recorded with the text before it, in the session that OpenCode names', async () => {
  const { top, call } = await started();
  await call('edit', { path: join(top, 'a.txt') }, () => writeFileSync(join(top, 'a.txt'), 'two\n'));
  await call('write', { path: 'new.txt' }, () => writeFileSync(join(top, 'new.txt'), 'new\n'));
  assert.deepEqual(recorded('ses_main'), { 'a.txt': 'one\n', 'new.txt': null });
  const { agent, title } = readJson('ses_main/session.json');
  assert.deepEqual({ agent, title }, { agent: 'OpenCode', title: 'Title of ses_main' });
});

test('a patch and a shell command are recorded, a failed command\'s changes too, and a failed edit is not', async () => {
  const { top, call } = await started();
  const patchText = '*** Begin Patch\n*** Update File: a.txt\n@@\n-one\n+two\n*** End Patch';
  await call('patch', { patchText }, () => writeFileSync(join(top, 'a.txt'), 'two\n'), { sessionID: 'ses_patch' });
  assert.deepEqual(recorded('ses_patch'), { 'a.txt': 'one\n' });
  await call('shell', { command: 'echo b >> b.txt; false' }, () => writeFileSync(join(top, 'b.txt'), 'b\nb\n'), { sessionID: 'ses_shell', status: 'error' });
  assert.deepEqual(recorded('ses_shell'), { 'b.txt': 'b\n' });
  await call('edit', { path: 'b.txt' }, () => undefined, { sessionID: 'ses_failed', status: 'error' });
  assert.deepEqual(recorded('ses_failed'), {});
});

test('a subagent\'s edit is in the record of the session that started it, by its name', async () => {
  const { top, call } = await started({ ses_child: 'ses_parent' });
  await call('edit', { path: 'a.txt' }, () => writeFileSync(join(top, 'a.txt'), 'two\n'), { sessionID: 'ses_child', agent: 'explore' });
  assert.equal(existsSync(place('ses_child')), false);
  const [entry] = readdirSync(place('ses_parent/files'));
  assert.deepEqual(readJson(`ses_parent/files/${entry}`).agents, ['explore']);
});

test('another agent\'s session id does not reach a shell command', async () => {
  const { hooks } = await started();
  const event = { env: { CLAUDE_CODE_SESSION_ID: 'c', CODEX_THREAD_ID: 'x', PATH: '/bin' } };
  await hooks['create.before'](event);
  assert.deepEqual(event.env, { CLAUDE_CODE_SESSION_ID: undefined, CODEX_THREAD_ID: undefined, PATH: '/bin' });
});

test('a comment is told of once the session is idle, and goes to the model with the turn that starts', async () => {
  const { top, call, emit, hooks, sent } = await started();
  await call('edit', { path: 'a.txt' }, () => writeFileSync(join(top, 'a.txt'), 'two\n'), { sessionID: 'ses_told' });
  await step(hooks, 'ses_told');
  emit('session.execution.started', 'ses_told');
  comment('ses_told', 'Why two?');
  await until(() => readText('ses_told/review/mod-watcher') === 'busy');
  await sleep(1800);
  assert.deepEqual(sent, []);
  // A turn that failed ended too.
  emit('session.execution.failed', 'ses_told');
  await until(() => sent.length);
  assert.deepEqual(sent.map(({ sessionID, text }) => [sessionID, text]), [['ses_told', '1 new comment on the review page.']]);
  const [message] = await step(hooks, 'ses_told');
  assert.match(message.text, /Why two\?/);
  // Handed over once.
  assert.deepEqual(await step(hooks, 'ses_told'), []);
});

// The plugin set up in a repository of its own, with what a test does to it: call, a tool's call between
// its hooks; emit, an event of OpenCode's; and sent, the messages the plugin sent. parents: a subagent's
// session, by id, and the one that started it.
async function started(parents = {}) {
  const top = mkdtempSync(join(home, 'repo-'));
  writeFileSync(join(top, 'a.txt'), 'one\n');
  writeFileSync(join(top, 'b.txt'), 'b\n');
  const git = (...args) => execFileSync('git', ['-C', top, '-c', 'user.name=t', '-c', 'user.email=t@example.com', ...args]);
  git('init', '-q');
  git('add', '-A');
  git('commit', '-qm', 'base');
  const hooks = {};
  const sent = [];
  const events = [];
  const hook = async (name, act) => { hooks[name] = act; };
  let wake = () => undefined;
  stop = await plugin.setup({
    location: { directory: top },
    tool: { hook },
    shell: { hook },
    event: {
      async *subscribe({ signal }) {
        signal.addEventListener('abort', () => wake());
        while (!signal.aborted) {
          while (events.length) yield events.shift();
          await new Promise(done => { wake = done; });
        }
      },
    },
    session: {
      hook,
      get: async ({ sessionID }) => ({ id: sessionID, parentID: parents[sessionID], title: `Title of ${sessionID}` }),
      synthetic: async message => { sent.push(message); },
    },
  });
  let calls = 0;
  const call = async (tool, input, act, { sessionID = 'ses_main', agent = 'build', status = 'completed' } = {}) => {
    const event = { tool, input, sessionID, agent, messageID: `msg_${calls++}`, id: 'call_0' };
    await hooks['execute.before'](event);
    act();
    await hooks['execute.after']({ ...event, status });
  };
  const emit = (type, sessionID) => {
    events.push({ type, data: { sessionID } });
    wake();
  };
  return { top, hooks, call, emit, sent };
}

// The messages the plugin adds to a turn that starts.
async function step(hooks, sessionID) {
  const messages = [];
  await hooks['experimental.step']({ sessionID, first: true, messages });
  return messages;
}

// A comment as the page's Revise makes it, on the first file of the session's record.
function comment(session, text) {
  const script = `
import importlib.util, sys
spec = importlib.util.spec_from_file_location('review', sys.argv[1])
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
made = review.Review(sys.argv[2])
file = made.listing()['files'][0]
made.comment({'key': file['key'], 'text': sys.argv[3], 'side': 'disk', 'start': 1, 'end': 1})
`;
  execFileSync('python3', ['-c', script, join(redpen, 'code/review.py'), session, text]);
}

function recorded(session) {
  if (!existsSync(place(`${session}/files`))) return {};
  return Object.fromEntries(readdirSync(place(`${session}/files`)).map(name => {
    const { path } = readJson(`${session}/files/${name}`);
    return [path.split('/').pop(), readText(`${session}/base/${name.replace('.json', '')}`)];
  }));
}

function place(name) {
  return join(home, '.redpen/code', name);
}

function readText(name) {
  return existsSync(place(name)) ? readFileSync(place(name), 'utf8') : null;
}

function readJson(name) {
  return JSON.parse(readText(name));
}

function sleep(ms) {
  return new Promise(done => setTimeout(done, ms));
}

async function until(isDone) {
  for (let waited = 0; waited < 8000; waited += 100) {
    if (isDone()) return;
    await sleep(100);
  }
  assert.fail(`never: ${isDone}`);
}
