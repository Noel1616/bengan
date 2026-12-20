// sw.js – Bengans offlineläge i mobilen (registreras bara via Tailscale-adressen, se app.html).
//
// När datorn är vaken hämtas allt som vanligt, och en kopia av sidorna och läget (Plan, Studiecoach,
// Mat, dagens agenda) sparas i mobilen. Sover datorn visas kopian, och appen säger
// "Bengan sover – visar läget från …".
//
// Ändringar medan datorn sover (bocka av, flytta kort, lägga in mat …, se KO_REGLER i ko.js) sparas
// i en kö i mobilen (ko.js). Appen skickar kön när datorn svarar igen, se Ko.sendNow.
//
// Sparas aldrig: ekonomin, loggen, chatten och annat som inte står i SAVE eller KO_REGLER.
//
// Snabbt även när datorn sover: finns en sparad kopia visas den direkt, och mobilen frågar datorn i
// bakgrunden (samma fråga högst var 3:e s, när datorn sover högst var 15:e s). Har siffrorna ändrats
// sparas de och appen får veta det ("nytt"), så att fliken ritas om. Svarar datorn inte visas
// "Bengan sover" och ändringar köas direkt. Svarar den igen säger mobilen till ("vaknade"), och
// appen skickar kön. Precis efter en ändring (10 s) väntar mobilen i stället på datorn, så att
// sidan inte visar läget från före ändringen.

importScripts('/ko.js');

const CACHE = 'bengan-17';
const SAVE = new Set([
    '/', '/idag', '/kalender', '/plan', '/studier', '/mat', '/traning', '/kyl', '/salja', '/servern',
    '/api/servern', '/api/idag', '/api/salja', '/api/kalender', '/api/plan', '/api/studier', '/api/mat', '/api/traning', '/api/kyl', '/api/agenda',
]);
// Visas direkt från mobilen och uppdateras i bakgrunden: själva sidorna (utan siffror) och sådant
// som sällan ändras. Appen syns då på en gång, och bara siffrorna (/api/…) väntar på datorn.
// En ny version av en sida syns därför först nästa gång appen öppnas.
const SHELLS = ['/', '/idag', '/kalender', '/plan', '/studier', '/mat', '/traning', '/kyl', '/salja', '/servern'];
const STATIC = new Set([...SHELLS, '/manifest.json', '/ikon.png', '/ko.js']);
const TIMEOUT_MS = 6000;      // längsta väntan på datorn (när det inte finns någon sparad kopia)
const QUICK_MS = 2000;        // precis efter en ändring: visa kopian om datorn inte svarat inom 2 s
const AGAIN_MS = 3000;        // samma fråga till datorn högst så här ofta när den är vaken
const WROTE_MS = 10 * 1000;   // så länge efter en ändring siffrorna hämtas från datorn först
const ASLEEP_MS = 30 * 1000;  // så länge mobilen litar på att datorn sover (förnyas varje gång)
const PROBE_MS = 15 * 1000;   // när datorn sover: fråga den högst så här ofta, i bakgrunden

// Minnet av att datorn sover. Försvinner om iPhonen stänger sw.js, och då väntar nästa sida högst 2 s.
let asleepUntil = 0;
let showedCopy = false;       // har en sparad kopia visats sedan datorn senast svarade?
let wroteAt = 0;              // senaste ändringen som datorn tog emot
const asked = new Map();      // sökväg → när datorn senast frågades i bakgrunden
const asleep = () => Date.now() < asleepUntil;

function markAsleep(saved) {
    asleepUntil = Date.now() + ASLEEP_MS;
    showedCopy = true;
    tell({ bengan: 'sover', tid: saved && saved.headers.get('Date') });
}

// Datorn svarade. Hade mobilen visat en sparad kopia får appen veta det, så att den hämtar om.
function markAwake() {
    asleepUntil = 0;
    if (showedCopy) { showedCopy = false; tell({ bengan: 'vaknade' }); }
    else tell({ bengan: 'vaken' });
}

// Hämtar från datorn. Ett snabbt nätfel (vanligt i iPhone precis när appen öppnas igen) provas en
// gång till innan datorn räknas som sovande; bara en väntan som tar slut räknas direkt.
async function fromComputer(request, ms) {
    try {
        return await fetch(request.clone(), { signal: AbortSignal.timeout(ms) });
    } catch (err) {
        if (err.name === 'TimeoutError' || request.signal.aborted) throw err;
        await new Promise(r => setTimeout(r, 800));
        return fetch(request, { signal: AbortSignal.timeout(ms) });
    }
}

self.addEventListener('install', () => self.skipWaiting());
// En ny version av sw.js: flytta med kopiorna från den gamla, så att alla flikar fortfarande går att
// visa när datorn sover (annars bara de som öppnats sedan dess). Sidorna byts ändå ut i bakgrunden.
self.addEventListener('activate', event => event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    for (const name of await caches.keys()) {
        if (name === CACHE) continue;
        const old = await caches.open(name);
        for (const request of await old.keys()) {
            const path = new URL(request.url).pathname;
            if ((STATIC.has(path) || SAVE.has(path)) && !(await cache.match(request)))
                await cache.put(request, await old.match(request));
        }
        await caches.delete(name);
    }
    await self.clients.claim();
})()));

self.addEventListener('fetch', event => {
    const url = new URL(event.request.url);
    if (url.origin !== location.origin) return;
    if (event.request.method === 'POST') wroteAt = Date.now();   // en ändring: hämta siffrorna från datorn en stund
    if (event.request.method === 'GET' && STATIC.has(url.pathname)) {
        const update = refresh(event.request);
        event.waitUntil(update.catch(() => {}));
        event.respondWith(savedFirst(event.request, update));
        return;
    }
    if (event.request.method === 'GET' && SAVE.has(url.pathname)) event.respondWith(savedThenUpdate(event, url.pathname));
    else if (event.request.method === 'POST' && KO_REGLER[url.pathname]) event.respondWith(postOrQueue(event, url.pathname));
});

async function refresh(request) {
    const response = await fetch(request, { signal: AbortSignal.timeout(TIMEOUT_MS) });
    if (response.ok && !response.redirected) await (await caches.open(CACHE)).put(request, response.clone());
    return response;
}

async function savedFirst(request, update) {
    const saved = await (await caches.open(CACHE)).match(request);
    return saved || update;
}

// Siffrorna (/api/…): den sparade kopian direkt, och färska siffror från datorn i bakgrunden
async function savedThenUpdate(event, path) {
    const cache = await caches.open(CACHE);
    const saved = await cache.match(event.request);
    if (!saved) return fromComputer(event.request, TIMEOUT_MS).then(response => keep(cache, event.request, response));
    if (!asleep() && Date.now() - wroteAt < WROTE_MS) return networkFirst(event, cache, saved);
    if (asleep()) markAsleep(saved);
    update(event, cache, saved, path);
    return saved;
}

// Sparar ett svar från datorn och säger att den är vaken
async function keep(cache, request, response) {
    if (response.ok && !response.redirected) await cache.put(request, response.clone());
    if (response.ok) markAwake();
    if (response.status === 403) await staleShells();
    return response;
}

// Frågar datorn i bakgrunden. Har siffrorna ändrats sparas de och appen ritar om fliken.
function update(event, cache, saved, path) {
    const wait = asleep() ? PROBE_MS : AGAIN_MS;
    if (Date.now() - (asked.get(path) || 0) < wait) return;
    asked.set(path, Date.now());
    const before = saved.clone().text();
    event.waitUntil(fromComputer(event.request.clone(), TIMEOUT_MS).then(async response => {
        if (response.status === 403) return staleShells();
        if (!response.ok || response.redirected) return;
        const changed = (await response.clone().text()) !== (await before);
        await cache.put(event.request, response);
        const woke = showedCopy;
        markAwake();
        if (changed && !woke) tell({ bengan: 'nytt', path });
    }).catch(() => { if (!event.request.signal.aborted) markAsleep(saved); }));
}

// Precis efter en ändring: från datorn om den svarar inom 2 s, annars den sparade kopian
async function networkFirst(event, cache, saved) {
    const request = event.request;
    const live = fromComputer(request, TIMEOUT_MS).then(response => keep(cache, request, response));
    event.waitUntil(live.catch(() => {}));
    const quick = new Promise(resolve => setTimeout(() => resolve(null), QUICK_MS));
    let response = null;
    try { response = await Promise.race([live, quick]); } catch (err) { /* nätfel: visa kopian */ }
    if (response) return response;
    if (!request.signal.aborted) markAsleep(saved);
    return saved;
}

// En ändring: skicka direkt om datorn är vaken, annars spara i kön och svara { koad: true }
async function postOrQueue(event, path) {
    // Kön skickas: köa inte igen. Sover datorn sedan nyss väntar kön till "vaknade" i stället.
    if (event.request.headers.get('X-Bengan-Ko')) {
        if (asleep()) return Response.error();
        const response = await fetch(event.request);
        wroteAt = Date.now();
        return response;
    }
    const text = await event.request.clone().text();
    // Datorn sover sedan nyss: köa direkt i stället för att vänta
    if (asleep()) {
        let body = null;
        try { body = JSON.parse(text); } catch (e) { /* inte JSON: provas mot datorn nedan */ }
        if (body && KO_REGLER[path](body)) {
            await Ko.add({ path, body, tid: Date.now() });
            return new Response(JSON.stringify({ koad: true }),
                                { status: 202, headers: { 'Content-Type': 'application/json' } });
        }
    }
    try {
        // Längre väntan än för att läsa: en ändring som hann fram får inte köas en gång till
        const response = await fetch(event.request, { signal: AbortSignal.timeout(3 * TIMEOUT_MS) });   // ändringar provas inte två gånger
        wroteAt = Date.now();
        markAwake();
        if (response.status === 403) await staleShells();
        return response;
    } catch (err) {
        let body;
        try { body = JSON.parse(text); } catch (e) { throw err; }
        if (!KO_REGLER[path](body)) throw err;   // t.ex. "Föreslå veckan" – kräver datorn
        await Ko.add({ path, body, tid: Date.now() });
        markAsleep(null);
        return new Response(JSON.stringify({ koad: true }),
                            { status: 202, headers: { 'Content-Type': 'application/json' } });
    }
}

// Datorn säger nej (403): servern har startats om sedan sidorna sparades (ny hemlig nyckel), eller
// mobilen är inte längre kopplad. Släng de sparade sidorna och be appen ladda om en gång – då hämtas
// färska sidor från datorn. Finns inga sparade sidor händer inget (ingen omladdning i en slinga).
async function staleShells() {
    const cache = await caches.open(CACHE);
    let had = false;
    for (const path of SHELLS) had = (await cache.delete(path)) || had;
    if (had) tell({ bengan: 'ladda-om' });
}

async function tell(message) {
    for (const client of await self.clients.matchAll({ type: 'window', includeUncontrolled: true })) client.postMessage(message);
}

// Notiser (interfaces/push.py). Texten kommer krypterad från Bengan; ett tryck öppnar rätt sida.
self.addEventListener('push', event => {
    let data = {};
    try { data = event.data.json(); } catch (e) { data = { body: event.data && event.data.text() }; }
    event.waitUntil(self.registration.showNotification(data.title || 'Bengan', {
        body: data.body || '', icon: '/ikon.png', data: { url: data.url || '/' },
    }));
});

self.addEventListener('notificationclick', event => {
    event.notification.close();
    const url = (event.notification.data && event.notification.data.url) || '/';
    event.waitUntil((async () => {
        const open = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
        if (open.length) { await open[0].focus(); open[0].postMessage({ bengan: 'oppna', url }); return; }
        await self.clients.openWindow(url);
    })());
});
