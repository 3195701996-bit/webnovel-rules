'use strict';

// This registration only handles displayed notifications. It has no fetch or push handler.
self.addEventListener('notificationclick', event => {
  const note = event.notification;
  const target = new URL(note.data?.href || '/', self.location.origin);
  note.close();
  if (target.origin === self.location.origin && target.pathname === '/manga_reader' &&
      target.searchParams.get('chapter_id')) {
    event.waitUntil(clients.openWindow(target.href));
  }
});
