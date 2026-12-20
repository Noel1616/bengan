// ko.js – ändringar som väntar på att datorn vaknar (bara i mobilen, se sw.js).
//
// Sover datorn sparar sw.js (eller sidan själv, om sw.js inte hann) ändringen här, i IndexedDB i
// mobilen, i stället för att den försvinner. Sidorna (Plan, Studiecoach, Mat) läser kön för att
// visa ändringen direkt, och appen skickar den till datorn när den vaknar och appen är öppen. Bara sådant som står i KO_REGLER köas;
// ekonomin, chatten och allt som behöver Gemini eller nätet gör det aldrig.
//
// Används både av sw.js (importScripts) och av sidorna (<script src="/ko.js">).

const KO_REGLER = {
    '/api/plan': b => ['klar', 'flytta', 'andra', 'ta_bort'].includes(b.gor),
    '/api/studier/klar': () => true,
    '/api/mat/lagg_in': () => true,
    '/api/mat/egen': () => true,
    '/api/mat/ta_bort': () => true,
};

const Ko = (() => {
    function open() {
        return new Promise((resolve, reject) => {
            const req = indexedDB.open('bengan', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('ko', { keyPath: 'nr', autoIncrement: true });
            req.onsuccess = () => resolve(req.result);
            req.onerror = () => reject(req.error);
        });
    }
    async function run(mode, action) {
        const db = await open();
        return new Promise((resolve, reject) => {
            const tx = db.transaction('ko', mode);
            const req = action(tx.objectStore('ko'));
            tx.oncomplete = () => { db.close(); resolve(req.result); };
            tx.onerror = () => { db.close(); reject(tx.error); };
        });
    }
    // Finns det en offlinedel alls? (Bara i mobilen via Tailscale; på datorn är kön alltid tom.)
    const active = () => typeof window === 'undefined' || !['localhost', '127.0.0.1'].includes(location.hostname);

    return {
        add: item => run('readwrite', store => store.add(item)),
        all: () => run('readonly', store => store.getAll()),
        remove: nr => run('readwrite', store => store.delete(nr)),
        // Ändringarna som väntar för en viss sida, äldst först
        async items(path) {
            if (!active()) return [];
            try { return (await this.all()).filter(i => i.path === path); } catch (e) { return []; }
        },
        // Var svaret en köad ändring? (sw.js svarar 202 och { koad: true })
        queued: answer => !!(answer && answer.koad),
        // Reserv i sidan: nådde ändringen inte fram (nätfel) och får den köas, spara den här.
        // Returnerar true om den köades. Bara i mobilen, aldrig på datorn.
        async fallback(path, body) {
            const remote = typeof location !== 'undefined' && !['localhost', '127.0.0.1'].includes(location.hostname);
            if (!remote || !KO_REGLER[path] || !KO_REGLER[path](body)) return false;
            try { await this.add({ path, body, tid: Date.now() }); return true; } catch (e) { return false; }
        },
        // Anropas när kön har skickats till datorn (från vilken sida som helst), så att sidan kan läsa om
        listen(callback) {
            if (typeof BroadcastChannel !== 'undefined')
                new BroadcastChannel('bengan-ko').addEventListener('message', ev => callback(ev.data));
        },
        // Skickar kön till datorn i ordning, med sidans nyckel. Ett lås gör att bara en sida
        // i taget skickar, och varje ändring tas bort ur kön direkt när den sparats – så inget
        // skickas två gånger. Somnar datorn igen stannar den; resten väntar till nästa gång.
        async sendNow(token) {
            if (!active() || !navigator.locks) return;
            return navigator.locks.request('bengan-ko', async () => {
                let items;
                try { items = await this.all(); } catch (e) { return; }
                let sent = 0;
                const failed = [];
                for (const item of items) {
                    const { beskrivning, ...body } = item.body;
                    let res;
                    try {
                        res = await fetch(item.path, {
                            method: 'POST', body: JSON.stringify(body),
                            headers: { 'X-Jarvis-Token': token, 'Content-Type': 'application/json', 'X-Bengan-Ko': '1' },
                        });
                    } catch (e) { break; }
                    if (res.status === 202 || res.status === 403) break;   // fortfarande sovande, eller ny nyckel
                    await this.remove(item.nr);
                    if (res.ok) sent++;
                    else failed.push(beskrivning || 'En ändring');   // t.ex. kortet fanns inte längre
                }
                if (sent || failed.length) {
                    const message = { antal: sent, fel: failed };
                    new BroadcastChannel('bengan-ko').postMessage(message);   // de andra sidorna läser om
                    return message;
                }
            });
        },
    };
})();
