import test from 'node:test';
import assert from 'node:assert/strict';

import { createHistoryRequests } from './history_requests.js';

const message = (chatJid, id) => ({ key: { remoteJid: chatJid, id } });

test('an answer resolves the request waiting for its chat with that chat\'s messages only', async () => {
  const requests = createHistoryRequests();
  const answer = requests.wait('a@s.whatsapp.net');
  requests.deliver([message('a@s.whatsapp.net', '1'), message('b@s.whatsapp.net', '2'), message('a@s.whatsapp.net', '3')]);
  assert.deepEqual((await answer).map((msg) => msg.key.id), ['1', '3']);
  assert.equal(requests.pending('a@s.whatsapp.net'), false);
});

test('an answer for another chat leaves the request waiting', async () => {
  const requests = createHistoryRequests({ timeoutMs: 20 });
  const answer = requests.wait('a@s.whatsapp.net');
  requests.deliver([message('b@s.whatsapp.net', '2')]);
  assert.equal(requests.pending('a@s.whatsapp.net'), true);
  assert.deepEqual(await answer, []);
});

test('a request with no answer in time resolves empty and frees its chat', async () => {
  const requests = createHistoryRequests({ timeoutMs: 10 });
  assert.deepEqual(await requests.wait('a@s.whatsapp.net'), []);
  assert.equal(requests.pending('a@s.whatsapp.net'), false);
});

test('a cancelled request resolves empty and a late answer is ignored', async () => {
  const requests = createHistoryRequests();
  const answer = requests.wait('a@s.whatsapp.net');
  requests.cancel('a@s.whatsapp.net');
  requests.deliver([message('a@s.whatsapp.net', '1')]);
  assert.deepEqual(await answer, []);
  assert.equal(requests.pending('a@s.whatsapp.net'), false);
});
