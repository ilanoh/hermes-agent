/**
 * On demand chat history from the primary phone.
 *
 * sock.fetchMessageHistory asks the phone for the messages of one chat sent
 * before an anchor message. The phone answers later through the
 * 'messaging-history.set' event with syncType ON_DEMAND, so each answer is
 * paired here with the request waiting for its chat. One request per chat
 * waits at a time, since an answer names its chat and nothing else.
 */

export function createHistoryRequests({ timeoutMs = 30000 } = {}) {
  const waiting = new Map();

  function settle(chatJid, messages) {
    const entry = waiting.get(chatJid);
    if (!entry) {
      return;
    }
    clearTimeout(entry.timer);
    waiting.delete(chatJid);
    entry.resolve(messages);
  }

  /** Hands the messages of an ON_DEMAND history sync to the requests waiting for their chats. */
  function deliver(messages) {
    const byChat = new Map();
    for (const msg of messages || []) {
      const chatJid = msg?.key?.remoteJid;
      if (waiting.has(chatJid)) {
        byChat.set(chatJid, [...(byChat.get(chatJid) || []), msg]);
      }
    }
    for (const [chatJid, chatMessages] of byChat) {
      settle(chatJid, chatMessages);
    }
  }

  /** True while a request for this chat waits for the phone's answer. */
  function pending(chatJid) {
    return waiting.has(chatJid);
  }

  /** Resolves with the chat's messages from the phone's answer, or [] when none arrives in time. */
  function wait(chatJid) {
    return new Promise((resolve) => {
      const timer = setTimeout(() => settle(chatJid, []), timeoutMs);
      waiting.set(chatJid, { resolve, timer });
    });
  }

  /** Stops waiting for this chat, resolving its request with [] (the history request could not be sent). */
  function cancel(chatJid) {
    settle(chatJid, []);
  }

  return { deliver, pending, wait, cancel };
}
