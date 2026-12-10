// The server applies hints on arrival. Keep one POST in flight and replace any
// waiting hint when the reader moves on. Reading never waits for this queue.
function createMangaReadingPriority(endpoint) {
  let selectedId = null, handled = false;
  let pending = null, sending = false;
  const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  let sequence = 0;

  async function sendLatest() {
    sending = true;
    while (pending) {
      const body = pending;
      pending = null;
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 5000);
      try {
        await fetch(endpoint, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...body, reader_position: nonce + '/' + (++sequence)}), signal: controller.signal
        });
      } catch {
        // The hint is best effort. Never retry an obsolete position.
      } finally {
        clearTimeout(timeout);
      }
    }
    sending = false;
  }

  function select(id, suppress) {
    if (id === selectedId) return;
    selectedId = id;
    handled = suppress;
    pending = null;
  }

  function pageShown(images, nextId) {
    if (handled || selectedId == null || selectedId === '') return;
    handled = true;
    // A mixed manifest can carry local_only=true. Inspect the originals.
    const remote = images.some(page => page?.local === false ||
      (typeof page === 'string' && /^https?:\/\//i.test(page)));
    if (!remote) return;
    pending = {chapter_id: String(selectedId)};
    if (nextId != null && nextId !== '') pending.next_id = String(nextId);
    if (!sending) void sendLatest();
  }

  function leave() {
    pending = null;
    handled = true;
  }

  return {select, pageShown, leave};
}
