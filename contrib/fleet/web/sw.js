'use strict';
// Shows alerts when the page is closed. It keeps nothing and changes no requests.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('push', event => {
    let m = {title: 'RadioOps', body: ''};
    try { m = event.data.json(); } catch (e) { /* show something all the same */ }
    event.waitUntil(self.registration.showNotification(m.title, {body: m.body, tag: m.tag, renotify: true, icon: '/icon-180.png', badge: '/icon-180.png'}));
});
self.addEventListener('notificationclick', event => {
    event.notification.close();
    event.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(open => {
        const page = open.find(c => 'focus' in c);
        return page ? page.focus() : self.clients.openWindow('/#alerts');
    }));
});
