"""The review page in a browser: a conversation with Claude on a PR's page, once answered, is one line with the first
words of the last answer, Reply and Resolve on it, in the source and in a rendered doc. It is open while Claude is
waited for, stays so for the answer that comes then, and is the line when the page is next opened. The draft Claude
makes of it takes its box, the conversation under it.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing. GitHub is not asked: what it said is in the record, and its API is a dead address.
"""
import json, os, sys, time, unittest
from unittest import mock

import scratch
import test_page_since_comment
from scratch import git, listed, repo, review, write
from test_page_held import chrome, node

# What the box of the conversation that has a text shows, in the source or in the doc (null: no box): its turn, its
# fold (none, folded or open), the words and the buttons on its line as they show, what is said under it, the buttons
# of its foot, whether a reply is being written; and boxes, how many boxes have the text.
opening = r"""
const { execFileSync } = await import('node:child_process');
const run = (args, input) => execFileSync(PYTHON, [SCRIPT, ...args, '--session', OWNER], { input, encoding: 'utf8' });
await evaluate(`(() => {
  window.boxesOf = text => (document.querySelector('#rendered').hidden ? [...document.querySelectorAll('#editor .view-zones .thread')]
    : [...document.querySelector('#renderedDoc').contentDocument.querySelectorAll('.thread')]).filter(box => box.textContent.includes(text));
  window.talk = text => {
    const boxes = boxesOf(text);
    const [box] = boxes;
    if (!box) {
      return null;
    }
    const view = box.ownerDocument.defaultView;
    const isShown = node => node.nodeType === 3 || view.getComputedStyle(node).display !== 'none';
    const fold = box.querySelector(':scope > .talkFold');
    const line = fold?.querySelector(':scope > summary');
    const buttons = nodes => [...nodes].filter(isShown).map(button => button.textContent);
    return { boxes: boxes.length, turn: box.querySelector('.turn')?.textContent, fold: fold ? (fold.open ? 'open' : 'folded') : 'none',
      line: line ? [...line.querySelector(':scope > span').childNodes].filter(isShown).map(node => node.textContent).join('') : null,
      isWithin: line ? line.clientWidth > 0 && line.scrollWidth <= line.clientWidth : null,
      onLine: line ? buttons(line.querySelectorAll('button')) : null, foot: buttons([...box.querySelectorAll('.foot')].at(-1)?.querySelectorAll('button') || []),
      place: [box.querySelector('.stepPlace')?.textContent, box.querySelector('.stepPlace')?.offsetHeight],
      said: [...box.querySelectorAll('.said')].map(node => node.textContent.trim()), isWriting: Boolean(box.querySelector('textarea')) };
  };
  return true;
})()`);
const talk = text => evaluate(`talk(${JSON.stringify(text)})`);
const click = (text, label) => evaluate(`([...boxesOf(${JSON.stringify(text)})[0].querySelectorAll('button')].find(button => button.textContent === ${JSON.stringify(label)}).click(), true)`);
const toggle = async text => {
  await evaluate(`(boxesOf(${JSON.stringify(text)})[0].querySelector(':scope > .talkFold > summary > span').click(), true)`);
  await sleep(200);
};
"""

# In the source: ANSWERED, a conversation answered twice before the page opened, and WAITING, whose answer comes.
source_steps = r"""
await until(`talk('ANSWERED') && talk('WAITING')`, 'the conversations drawn');
steps.answered = await talk('ANSWERED');
steps.waiting = await talk('WAITING');
// The boxes beside the code's strip, at a window's width and at a phone's: of each, [its width, the room between it
// and the strip, the buttons that go past its edges, or their card's].
const roomOf = (...texts) => evaluate(`(() => {
  const strip = [...document.querySelectorAll('#editor .changeStrip')].map(node => node.getBoundingClientRect()).find(at => at.width > 0);
  return ${JSON.stringify(texts)}.map(text => {
    const box = boxesOf(text)[0];
    const isPast = button => {
      const [at, within] = [button, button.closest('.draftCard') || box].map(node => node.getBoundingClientRect());
      return at.width > 0 && (at.left < within.left || at.right > within.right);
    };
    return [box.offsetWidth, Math.round(strip.left - box.getBoundingClientRect().right), [...box.querySelectorAll('button, a')].filter(isPast).map(button => button.textContent)];
  });
})()`);
const narrowRoomOf = async (...texts) => {
  await send('Emulation.setDeviceMetricsOverride', { width: 320, height: 900, deviceScaleFactor: 1, mobile: false });
  await sleep(500);
  const rooms = await roomOf(...texts);
  await send('Emulation.clearDeviceMetricsOverride');
  await sleep(300);
  return rooms;
};
steps.roomWide = await roomOf('ANSWERED', 'WAITING');
steps.roomNarrow = await narrowRoomOf('ANSWERED', 'WAITING');
// Waited for on the page, its answer is read where it comes.
run(['--answer', WAITING], 'It CAME just now.');
await until(`talk('CAME just now')?.fold === 'open'`, 'the answer drawn');
steps.came = await talk('WAITING');
await toggle('ANSWERED');
steps.opened = await talk('ANSWERED');
await toggle('ANSWERED');
steps.closed = await talk('ANSWERED');
// Reply on the line opens it to be written in, and Cancel leaves it open.
await click('ANSWERED', 'Reply');
await until(`talk('ANSWERED').isWriting`, 'the reply box');
steps.writing = await talk('ANSWERED');
await click('ANSWERED', 'Cancel');
await until(`!talk('ANSWERED').isWriting`, 'the reply box closed');
steps.cancelled = await talk('ANSWERED');
// Claude drafts what the one came to, by its id: over it, in its box.
run(['--draft', SESSION], JSON.stringify({ comments: [{ thread: ANSWERED, text: 'DRAFTED of it.' }] }));
await until(`talk('DRAFTED of it.')?.said.length > 1`, 'the draft drawn');
steps.drafted = await talk('ANSWERED');
steps.roomNarrow.push(...await narrowRoomOf('DRAFTED of it.'));
await send('Emulation.setDeviceMetricsOverride', { width: 320, height: 900, deviceScaleFactor: 1, mobile: false });
await sleep(500);
// How wide the words of the draft's head are there, of the head.
steps.headWords = await evaluate(`(() => {
  const head = boxesOf('DRAFTED of it.')[0].querySelector('.draftCard > .head');
  return head.querySelector('.turn + span').offsetWidth / head.clientWidth;
})()`);
await send('Emulation.clearDeviceMetricsOverride');
await sleep(300);
// Closed by hand, the other is resolved from its line.
await toggle('WAITING');
await click('WAITING', 'Resolve');
steps.resolved = await until(`!boxesOf('WAITING').length`, 'the conversation resolved');
"""

# The page opened again: what came while it was open is a line now.
again_steps = r"""
await until(`talk('WAITING')`, 'the conversation drawn');
steps.again = await talk('WAITING');
"""

# In a rendered doc, wide and narrow: the conversation behind its icon.
doc_steps = r"""
const frame = `document.querySelector('#renderedDoc').contentDocument`;
await until(`!document.querySelector('#rendered').hidden && ${frame}?.querySelector('main .talk')`, 'the doc rendered');
await evaluate(`(talk('ANSWERED') || ${frame}.querySelector('main .talk').click(), true)`);
await until(`talk('ANSWERED')`, 'the conversation in the doc');
steps.wide = await talk('ANSWERED');
await send('Emulation.setDeviceMetricsOverride', { width: 420, height: 900, deviceScaleFactor: 1, mobile: false });
await sleep(500);
steps.narrow = await talk('ANSWERED');
await toggle('ANSWERED');
steps.opened = await talk('ANSWERED');
"""

# A file whose first line is all that changed: a comment within a change stands under the change's end.
lines = ''.join(f'line {n}\n' for n in range(1, 41))


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class TalkFold(unittest.TestCase):
    maxDiff = None

    def reviewed(self, name, was, now):
        """A PR's review, of name's text was and now, that a session of the test's own made and reads."""
        top = repo({name: was})
        base = git(top, 'rev-parse', 'HEAD').strip()
        git(top, 'checkout', '-q', '-b', 'change')
        write(top, {name: now})
        git(top, 'commit', '-qam', 'Add things')
        self.owner = scratch.session()
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(top), base, git(top, 'rev-parse', 'HEAD').strip(), 'me/docs#7', self.owner))
        # GitHub was asked just now: the page asks nothing of it.
        write(rv.folder, {'github.json': json.dumps({'data': {'review': [], 'issue': [], 'reviews': []}, 'checked': time.time()})})
        return rv

    def asked(self, rv, place, *said):
        """A conversation at place: what the user asked and Claude answered in turn; returns its id."""
        first = None
        for question, answer in zip(said[::2], [*said[1::2], None]):
            comment = rv.comment({**place, 'text': question, **({'thread': first} if first else {'ask': True})})
            first = first or comment['id']
            rv.post(review.shared('channel'))
            if answer:
                self.assertTrue(rv.answer(comment['id'], answer))
            # What was said is in the order of its times, a millisecond the least.
            time.sleep(0.005)
        return first

    def seen(self, rv, steps, **names):
        """What the steps saw on the review's page; names, what they call by a name."""
        given = {'PYTHON': sys.executable, 'SCRIPT': str(scratch.code / 'review.py'), 'OWNER': self.owner, 'SESSION': rv.session, **names}
        with mock.patch.dict(os.environ, {'REDPEN_GITHUB_API': 'http://127.0.0.1:9', 'GITHUB_TOKEN': ''}):
            return test_page_since_comment.ChangedSinceYourComment.stepped(
                self, rv.session, ''.join(f'const {name} = {json.dumps(value)};\n' for name, value in given.items()) + opening + steps)

    def test_an_answered_conversation_is_one_line_with_what_is_left_to_do_and_open_for_the_answer_that_comes(self):
        rv = self.reviewed('a.py', lines.replace('line 1\n', 'old\n'), lines)
        at =lambda line: {'key': listed(rv)['a.py']['key'], 'side': 'disk', 'start': line, 'end': line, 'quote': f'line {line}'}
        answered = self.asked(rv, at(5), 'ANSWERED, is it?', 'It is.', 'And why?', 'As the spec says so.\n\nAt length.')
        waiting = self.asked(rv, at(15), 'WAITING, is it?')
        steps = self.seen(rv, source_steps, ANSWERED=answered, WAITING=waiting)
        words = ['ANSWERED, is it?', 'It is.', 'And why?', 'As the spec says so.At length.']
        shown = lambda step, *names: tuple(steps[step][name] for name in names)
        folded = {'boxes': 1, 'turn': 'Answered', 'fold': 'folded', 'isWithin': True, 'line': 'Answered Discussion with Claude · 4 said · As the spec says so.',
                  'onLine': ['Reply', 'Resolve']}
        self.assertEqual({name: steps['answered'][name] for name in folded}, folded)
        # As wide as is read well where the code has the room, and never under the strip beside it.
        self.assertEqual([width for width, _, _ in steps['roomWide']], [620, 620])
        self.assertEqual(len(steps['roomNarrow']), 3)
        for width, room, past in steps['roomNarrow']:
            self.assertGreater(width, 150)
            self.assertGreater(room, 0)
            self.assertEqual(past, [])
        self.assertEqual(steps['headWords'], 1)
        # Waited for: open, with no line to open it.
        self.assertEqual(shown('waiting', 'turn', 'fold'), ('Waits for Claude', 'none'))
        caption = 'Answered Discussion with Claude · stays here, not sent to GitHub'
        self.assertEqual(shown('came', 'boxes', 'fold', 'line', 'onLine'), (1, 'open', caption, []))
        self.assertEqual(steps['came']['said'], ['WAITING, is it?', 'It CAME just now.'])
        # Opened, its line is its caption, and its foot has the buttons.
        self.assertEqual(shown('opened', 'fold', 'line', 'onLine', 'foot'), ('open', caption, [], ['Draft for GitHub', 'Reply', 'Resolve']))
        # All that was said is there at the one click.
        self.assertEqual(steps['opened']['said'], words)
        self.assertEqual(shown('closed', 'fold', 'line'), ('folded', folded['line']))
        self.assertEqual(shown('writing', 'fold', 'isWriting'), ('none', True))
        self.assertEqual(shown('cancelled', 'fold', 'isWriting'), ('open', False))
        # Drafted: one box, the draft's, to accept, what was said under it.
        self.assertEqual(shown('drafted', 'boxes', 'turn', 'fold'), (1, 'To accept', 'none'))
        self.assertEqual(steps['drafted']['said'], ['DRAFTED of it.', *words])
        self.assertTrue(steps['resolved'])

    def test_an_answer_that_came_is_a_line_once_the_page_is_opened_again(self):
        rv = self.reviewed('a.py', lines.replace('line 1\n', 'old\n'), lines)
        self.asked(rv, {'key': listed(rv)['a.py']['key'], 'side': 'disk', 'start': 15, 'end': 15, 'quote': 'line 15'}, 'WAITING, is it?', 'It CAME while away.')
        at = self.seen(rv, again_steps)['again']
        self.assertEqual((at['fold'], at['line']), ('folded', 'Answered Discussion with Claude · 2 said · It CAME while away.'))

    def test_a_rendered_doc_has_the_same_line(self):
        words = 'New words that say more, more than one line of a narrow box has the room for.'
        rv = self.reviewed('a.md', '# Doc\n\nOld words.\n\nEnd.\n', f'# Doc\n\n{words}\n\nEnd.\n')
        at = lambda line, text: {'key': listed(rv)['a.md']['key'], 'side': 'disk', 'start': line, 'end': line, 'quote': text, 'shown': text}
        self.asked(rv, at(3, words), 'ANSWERED, is it?', 'It is, and at such a length that no line of the box has the room for all of it, however wide it is shown.')
        self.asked(rv, at(5, 'End.'), 'OTHER?', 'Yes.')
        steps = self.seen(rv, doc_steps)
        # Its place among the page's stays on one line beside words that wrap.
        self.assertEqual((steps['wide']['place'][0], steps['narrow']['place']), ('1 of 2', steps['wide']['place']))
        for step in ('wide', 'narrow'):
            with self.subTest(step):
                at = steps[step]
                self.assertEqual((at['fold'], at['onLine'], at['isWithin']), ('folded', ['Reply', 'Resolve'], True))
                self.assertTrue(at['line'].startswith('Answered Discussion with Claude · 2 said · It is, and at such a length'), at['line'])
        self.assertEqual((steps['opened']['fold'], steps['opened']['onLine'], len(steps['opened']['said'])), ('open', [], 2))


if __name__ == '__main__':
    unittest.main()
