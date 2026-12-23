/*
 * KVS Result Analyser — local data store (IndexedDB).
 *
 * All result data lives ONLY in this browser on this device. Nothing in this
 * file performs network requests. Data is kept per account ("scope"):
 *   guest | kv:<user id> | ro:<user id>
 * so different accounts using the same browser cannot see each other's data
 * through the application. Local data does not synchronise across devices.
 */
(function () {
    'use strict';

    var DB_NAME = 'kvs-result-analyser';
    var DB_VERSION = 1;
    var SCHEMA = 1;
    var CLASSES = ['CLASS_X', 'CLASS_XII'];
    var dbPromise = null;

    function StoreError(code, message, cause) {
        var e = new Error(message);
        e.name = 'StoreError';
        e.code = code;
        e.cause = cause;
        return e;
    }

    function mapError(err) {
        if (!err) return StoreError('unknown', 'Local storage error.');
        if (err.name === 'StoreError') return err;
        if (err.name === 'QuotaExceededError' || /quota/i.test(err.message || '')) {
            return StoreError('quota', 'Your browser has run out of storage space for this site. ' +
                'Delete datasets you no longer need (or free disk space) and try again. Existing data was not changed.', err);
        }
        if (err.name === 'InvalidStateError' || err.name === 'SecurityError' || err.name === 'UnknownError') {
            return StoreError('unavailable', 'Local storage is not available in this browser window ' +
                '(private browsing or blocked site data). Allow site data to keep results on this device.', err);
        }
        return StoreError('unknown', 'Local storage error: ' + (err.message || err.name), err);
    }

    function open() {
        if (dbPromise) return dbPromise;
        dbPromise = new Promise(function (resolve, reject) {
            var req;
            try {
                if (!('indexedDB' in self)) throw StoreError('unavailable', 'This browser does not support local storage (IndexedDB).');
                req = indexedDB.open(DB_NAME, DB_VERSION);
            } catch (e) { reject(mapError(e)); return; }
            req.onupgradeneeded = function () {
                var db = req.result;
                if (!db.objectStoreNames.contains('workspaces')) db.createObjectStore('workspaces', { keyPath: 'scope' });
                ['kv_years', 'ro_datasets', 'render_cache'].forEach(function (name) {
                    if (!db.objectStoreNames.contains(name)) {
                        var st = db.createObjectStore(name, { keyPath: name === 'render_cache' ? 'key' : 'id' });
                        st.createIndex('scope', 'scope', { unique: false });
                    }
                });
                if (!db.objectStoreNames.contains('settings')) db.createObjectStore('settings', { keyPath: 'key' });
            };
            req.onsuccess = function () {
                var db = req.result;
                db.onversionchange = function () { db.close(); dbPromise = null; };
                resolve(db);
            };
            req.onerror = function () { dbPromise = null; reject(mapError(req.error)); };
            req.onblocked = function () {
                reject(StoreError('blocked', 'Local storage is busy in another tab of this application. Close other tabs and reload.'));
            };
        });
        return dbPromise;
    }

    /* Run fn(tx) in one transaction; resolves only after the transaction COMMITS. */
    function tx(stores, mode, fn) {
        return open().then(function (db) {
            return new Promise(function (resolve, reject) {
                var t, result;
                try {
                    t = db.transaction(stores, mode);
                } catch (e) { reject(mapError(e)); return; }
                t.oncomplete = function () { resolve(result); };
                t.onerror = function (ev) { ev && ev.preventDefault && ev.preventDefault(); };
                t.onabort = function () { reject(mapError(t.error)); };
                try {
                    var r = fn(t);
                    if (r && typeof r.then === 'function') {
                        r.then(function (v) { result = v; }, function (e) { try { t.abort(); } catch (x) {} reject(mapError(e)); });
                    } else {
                        result = r;
                    }
                } catch (e) {
                    try { t.abort(); } catch (x) {}
                    reject(mapError(e));
                }
            });
        });
    }

    function reqP(r) {
        return new Promise(function (resolve, reject) {
            r.onsuccess = function () { resolve(r.result); };
            r.onerror = function () { reject(r.error); };
        });
    }

    function get(store, key) {
        var out;
        return tx([store], 'readonly', function (t) {
            reqP(t.objectStore(store).get(key)).then(function (v) { out = v; });
        }).then(function () { return out; });
    }

    function allByScope(store, scope) {
        var out = [];
        return tx([store], 'readonly', function (t) {
            reqP(t.objectStore(store).index('scope').getAll(IDBKeyRange.only(scope))).then(function (v) { out = v || []; });
        }).then(function () { return out; });
    }

    function deleteByScopeIn(t, store, scope, keepFn) {
        var idx = t.objectStore(store).index('scope');
        var cur = idx.openCursor(IDBKeyRange.only(scope));
        cur.onsuccess = function () {
            var c = cur.result;
            if (!c) return;
            if (!keepFn || !keepFn(c.value)) c.delete();
            c.continue();
        };
    }

    // ----------------------------------------------------------------- utils
    function nowIso() { return new Date().toISOString(); }

    function hashBytes(buf) {
        var bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
        if (self.crypto && self.crypto.subtle && self.crypto.subtle.digest) {
            return self.crypto.subtle.digest('SHA-256', bytes).then(function (d) {
                return 'sha256:' + Array.prototype.map.call(new Uint8Array(d), function (b) {
                    return ('0' + b.toString(16)).slice(-2);
                }).join('');
            });
        }
        // Fallback (insecure contexts): FNV-1a 32-bit — used only for duplicate detection.
        var h = 0x811c9dc5;
        for (var i = 0; i < bytes.length; i++) { h ^= bytes[i]; h = Math.imul(h, 0x01000193) >>> 0; }
        return Promise.resolve('fnv1a:' + h.toString(16) + ':' + bytes.length);
    }

    function isYear(y) { return /^\d{4}$/.test(String(y || '')); }

    // ------------------------------------------------------------ validation
    function checkWorkspace(rec) {
        if (!rec) return null;
        var d = rec.data;
        if (!d || typeof d !== 'object') return 'workspace has no data';
        for (var i = 0; i < CLASSES.length; i++) {
            var c = CLASSES[i];
            if (c in d && !Array.isArray(d[c])) return c + ' is not a list of records';
        }
        if ('students' in d && (typeof d.students !== 'object' || Array.isArray(d.students))) return 'student master is malformed';
        if ('mappings' in d && !Array.isArray(d.mappings)) return 'mapping list is malformed';
        return null;
    }

    function checkCommon(r) {
        if (!r || typeof r !== 'object') return 'record is empty';
        if (r.schema !== SCHEMA) return 'unsupported record version';
        if (!isYear(r.exam_year)) return 'examination year missing';
        if (CLASSES.indexOf(r.class_level) < 0) return 'class missing';
        if (!r.kv || r.kv.id == null) return 'institution missing';
        if (typeof r.student_count !== 'number') return 'student count missing';
        return null;
    }

    /*
     * Result records read with the wrong layout by an earlier version (a marks-only file whose
     * first candidate was absent was taken for a marks + grades file). Signature: a grade that is
     * a number. Such data must be added again from the result file.
     */
    var MISREAD = 'read incorrectly by an earlier version of the analyser — add this result file again';
    function misreadStudents(students) {
        return (students || []).some(function (s) {
            return (s.subjects || []).some(function (sub) { return /^\d+$/.test(String(sub.grade == null ? '' : sub.grade).trim()); });
        });
    }

    function checkKvYear(r) {
        var e = checkCommon(r);
        if (e) return e;
        if (!Array.isArray(r.students) || r.students.length !== r.student_count) return 'student records incomplete';
        if (misreadStudents(r.students)) return MISREAD;
        return null;
    }

    function checkRoDataset(r) {
        var e = checkCommon(r);
        if (e) return e;
        var p = r.profile;
        if (!p || typeof p !== 'object' || !p.totals || !p.subjects) return 'institutional aggregates incomplete';
        // aggregate signature of a misread file: candidates passed, yet every main-subject grade is E
        var g = p.overall && p.overall.T && p.overall.T.grades, tot = 0;
        if (g) Object.keys(g).forEach(function (k) { tot += +g[k] || 0; });
        if (g && tot > 0 && (+g.E || 0) === tot && (+p.totals.passed || 0) > 0) return MISREAD;
        return null;
    }

    function splitValid(records, checker) {
        var valid = [], corrupt = [];
        (records || []).forEach(function (r) {
            var why = checker(r);
            if (why) corrupt.push({ id: r && r.id, reason: why, record: r });
            else valid.push(r);
        });
        return { valid: valid, corrupt: corrupt };
    }

    // ------------------------------------------------------------- workspace
    function getWorkspace(scope) {
        return get('workspaces', scope).then(function (rec) {
            if (!rec) return { scope: scope, version: 0, data: {}, corrupt: null };
            var why = checkWorkspace(rec);
            if (why) return { scope: scope, version: rec.version || 0, data: {}, corrupt: why };
            return { scope: scope, version: rec.version || 0, data: rec.data, corrupt: null, updated_at: rec.updated_at };
        });
    }

    function saveWorkspace(scope, data) {
        var version;
        return tx(['workspaces', 'render_cache'], 'readwrite', function (t) {
            var st = t.objectStore('workspaces');
            return reqP(st.get(scope)).then(function (old) {
                version = ((old && old.version) || 0) + 1;
                st.put({ scope: scope, version: version, data: data, updated_at: nowIso() });
                deleteByScopeIn(t, 'render_cache', scope);
            });
        }).then(function () { return version; });
    }

    function clearWorkspace(scope) {
        return tx(['workspaces', 'render_cache'], 'readwrite', function (t) {
            t.objectStore('workspaces').delete(scope);
            deleteByScopeIn(t, 'render_cache', scope);
        });
    }

    // ---------------------------------------------------------- render cache
    var CACHE_MAX = 60;

    function getCached(key) {
        return get('render_cache', key).catch(function () { return null; });
    }

    function putCached(entry) {
        return tx(['render_cache'], 'readwrite', function (t) {
            var st = t.objectStore('render_cache');
            st.put(entry);
            return reqP(st.index('scope').getAll(IDBKeyRange.only(entry.scope))).then(function (all) {
                all.sort(function (a, b) { return (b.ts || 0) - (a.ts || 0); });
                all.forEach(function (e, i) {
                    if (i >= CACHE_MAX || e.engine !== entry.engine || e.wsv !== entry.wsv) st.delete(e.key);
                });
            });
        }).catch(function () { /* caching is best-effort */ });
    }

    // ---------------------------------------------------- KV results library
    function kvYearId(scope, year, cls) { return scope + '|' + year + '|' + cls; }

    function listKvYears(scope) {
        return allByScope('kv_years', scope).then(function (recs) { return splitValid(recs, checkKvYear); });
    }

    function putKvYear(rec) {
        var why = checkKvYear(rec);
        if (why) return Promise.reject(StoreError('invalid', 'Refusing to store an incomplete dataset: ' + why));
        return tx(['kv_years'], 'readwrite', function (t) { t.objectStore('kv_years').put(rec); });
    }

    function deleteKvYear(id) {
        return tx(['kv_years'], 'readwrite', function (t) { t.objectStore('kv_years').delete(id); });
    }

    // ------------------------------------------------- Regional Office data
    function roDatasetId(scope, year, cls, kvId) { return scope + '|' + year + '|' + cls + '|' + kvId; }

    function listRoDatasets(scope) {
        return allByScope('ro_datasets', scope).then(function (recs) { return splitValid(recs, checkRoDataset); });
    }

    /* Atomically write several datasets (all or nothing). */
    function putRoDatasets(recs) {
        for (var i = 0; i < recs.length; i++) {
            var why = checkRoDataset(recs[i]);
            if (why) return Promise.reject(StoreError('invalid', 'Refusing to store an incomplete dataset: ' + why));
        }
        return tx(['ro_datasets'], 'readwrite', function (t) {
            var st = t.objectStore('ro_datasets');
            recs.forEach(function (r) { st.put(r); });
        });
    }

    function deleteRoDatasets(ids) {
        return tx(['ro_datasets'], 'readwrite', function (t) {
            var st = t.objectStore('ro_datasets');
            ids.forEach(function (id) { st.delete(id); });
        });
    }

    function deleteRaw(store, id) {
        return tx([store], 'readwrite', function (t) { t.objectStore(store).delete(id); });
    }

    // -------------------------------------------------------------- settings
    function getSetting(key, dflt) {
        return get('settings', key).then(function (r) { return r ? r.value : dflt; }).catch(function () { return dflt; });
    }

    function setSetting(key, value) {
        return tx(['settings'], 'readwrite', function (t) { t.objectStore('settings').put({ key: key, value: value }); });
    }

    // ------------------------------------------------------- storage health
    function estimate() {
        if (navigator.storage && navigator.storage.estimate) {
            return navigator.storage.estimate().catch(function () { return null; });
        }
        return Promise.resolve(null);
    }

    function persist() {
        if (navigator.storage && navigator.storage.persist) {
            return navigator.storage.persisted().then(function (p) {
                return p ? true : navigator.storage.persist();
            }).catch(function () { return false; });
        }
        return Promise.resolve(false);
    }

    function isPersisted() {
        if (navigator.storage && navigator.storage.persisted) return navigator.storage.persisted().catch(function () { return false; });
        return Promise.resolve(false);
    }

    function formatBytes(n) {
        if (n == null || isNaN(n)) return '—';
        var u = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0;
        while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
        return (i === 0 ? n : n.toFixed(1)) + ' ' + u[i];
    }

    // -------------------------------------------------------- backup/restore
    var BACKUP_FORMAT = 'kvs-result-analyser-backup';

    /*
     * Everything stored for one user. kind: 'guest' (single-year data only), 'kv' (single-year data and
     * Results Library) or 'ro' (regional datasets). Damaged records are left out.
     */
    var RECORDS = { kv: 'kv_years', ro: 'ro_datasets' };

    function scopeSettings(scope) {
        var out = [], range = IDBKeyRange.bound(scope + '|', scope + '|\uffff');
        return tx(['settings'], 'readonly', function (t) {
            reqP(t.objectStore('settings').getAll(range)).then(function (v) { out = v || []; });
        }).then(function () { return out; });
    }

    function readAll(scope, kind) {
        var lister = kind === 'kv' ? listKvYears : kind === 'ro' ? listRoDatasets : null;
        return Promise.all([kind === 'ro' ? null : getWorkspace(scope), lister ? lister(scope) : { valid: [] }, scopeSettings(scope)])
            .then(function (r) {
                var settings = {};
                r[2].forEach(function (s) {
                    var k = s.key.slice(scope.length + 1);
                    if (k !== 'last_backup') settings[k] = s.value;
                });
                var ws = r[0] && !r[0].corrupt && Object.keys(r[0].data).length ? r[0].data : null;
                var damaged = (r[0] && r[0].corrupt ? 1 : 0) + (r[1].corrupt || []).length;
                return { workspace: ws, records: r[1].valid, settings: settings, damaged: damaged };
            });
    }

    function makeBackup(scope, kind) {
        return readAll(scope, kind).then(function (all) {
            return {
                format: BACKUP_FORMAT, kind: kind, schema: SCHEMA, created_at: nowIso(),
                records: all.records.map(function (r) {
                    var c = Object.assign({}, r);
                    delete c.scope; delete c.id;
                    return c;
                }),
                workspace: all.workspace, settings: all.settings
            };
        });
    }

    /* Names, sections and other text from a file never need angle brackets; dropping them keeps markup out of the pages. */
    function plain(v) {
        if (typeof v === 'string') return v.replace(/[<>]/g, '');
        if (Array.isArray(v)) return v.map(plain);
        if (v && typeof v === 'object') {
            var o = {};
            Object.keys(v).forEach(function (k) { o[k] = plain(v[k]); });
            return o;
        }
        return v;
    }

    function checkRestoredWorkspace(d) {
        var why = checkWorkspace({ data: d });
        if (why) return why;
        function objects(list) { return list.every(function (x) { return x && typeof x === 'object' && !Array.isArray(x); }); }
        for (var i = 0; i < CLASSES.length; i++) {
            var c = d[CLASSES[i]];
            if (c && !(objects(c) && c.every(function (s) { return s.roll_no != null && Array.isArray(s.subjects); }))) return CLASSES[i] + ' records are incomplete';
        }
        if (d.students && !objects(Object.keys(d.students).map(function (k) { return d.students[k]; }))) return 'student master is malformed';
        if (d.teachers && (typeof d.teachers !== 'object' || Array.isArray(d.teachers))) return 'teacher list is malformed';
        if (d.mappings && !objects(d.mappings)) return 'mapping list is malformed';
        return null;
    }

    /*
     * Validate a backup for the given user; returns {workspace, records, settings, notes, errors}. Does not write.
     * Backups made before version 2.0 was complete hold only the library or regional records. A guest's backup can be
     * restored into a KV account and a KV's single-year data by a guest.
     */
    function readBackup(scope, kind, obj) {
        var out = { workspace: null, records: [], settings: {}, notes: [], errors: [], created_at: obj && obj.created_at };
        function fail(why) { out.errors.push(why); return out; }
        if (!obj || obj.format !== BACKUP_FORMAT) return fail('This is not a KVS Result Analyser backup file.');
        if (obj.schema !== SCHEMA) return fail('Unsupported backup version.');
        if (obj.kind !== kind && (obj.kind === 'ro' || kind === 'ro')) {
            return fail('This backup belongs to a different account type (' + obj.kind + ').');
        }
        if (obj.workspace) {
            var why = checkRestoredWorkspace(obj.workspace);
            if (why) fail('Single-year data: ' + why);
            else out.workspace = plain(obj.workspace);
        }
        var recs = Array.isArray(obj.records) ? obj.records : [];
        if (kind === 'guest') {
            if (recs.length) out.notes.push('The Results Library in this backup is left out: log in to your KV account to restore it.');
            return out;
        }
        var checker = kind === 'kv' ? checkKvYear : checkRoDataset;
        recs.forEach(function (r, i) {
            var rec = Object.assign({}, r, { scope: scope });
            rec.id = kind === 'kv' ? kvYearId(scope, rec.exam_year, rec.class_level)
                : roDatasetId(scope, rec.exam_year, rec.class_level, rec.kv && rec.kv.id);
            var bad = checker(rec);
            if (bad) out.errors.push('Record ' + (i + 1) + ': ' + bad);
            else {
                if (kind === 'kv') rec.students = plain(rec.students);
                out.records.push(rec);
            }
        });
        if (obj.kind === kind && obj.settings && typeof obj.settings === 'object') out.settings = plain(obj.settings);
        return out;
    }

    /* Write a validated backup: all of it or nothing. */
    function restoreAll(scope, kind, b) {
        return tx(['workspaces', 'render_cache', 'kv_years', 'ro_datasets', 'settings'], 'readwrite', function (t) {
            if (RECORDS[kind]) b.records.forEach(function (r) { t.objectStore(RECORDS[kind]).put(r); });
            Object.keys(b.settings).forEach(function (k) { t.objectStore('settings').put({ key: scope + '|' + k, value: b.settings[k] }); });
            if (!b.workspace) return null;
            var st = t.objectStore('workspaces');
            return reqP(st.get(scope)).then(function (old) {
                st.put({ scope: scope, version: ((old && old.version) || 0) + 1, data: b.workspace, updated_at: nowIso() });
                deleteByScopeIn(t, 'render_cache', scope);
            });
        });
    }

    /* Delete everything stored for one user, damaged records included. */
    function removeAll(scope) {
        return tx(['workspaces', 'render_cache', 'kv_years', 'ro_datasets', 'settings'], 'readwrite', function (t) {
            t.objectStore('workspaces').delete(scope);
            ['render_cache', 'kv_years', 'ro_datasets'].forEach(function (s) { deleteByScopeIn(t, s, scope); });
            t.objectStore('settings').delete(IDBKeyRange.bound(scope + '|', scope + '|\uffff'));
        });
    }

    self.KVSStore = {
        SCHEMA: SCHEMA, open: open, StoreError: StoreError,
        getWorkspace: getWorkspace, saveWorkspace: saveWorkspace, clearWorkspace: clearWorkspace,
        getCached: getCached, putCached: putCached,
        kvYearId: kvYearId, listKvYears: listKvYears, putKvYear: putKvYear, deleteKvYear: deleteKvYear,
        roDatasetId: roDatasetId, listRoDatasets: listRoDatasets, putRoDatasets: putRoDatasets,
        deleteRoDatasets: deleteRoDatasets, deleteRaw: deleteRaw,
        getSetting: getSetting, setSetting: setSetting, misreadStudents: misreadStudents,
        estimate: estimate, persist: persist, isPersisted: isPersisted, formatBytes: formatBytes,
        hashBytes: hashBytes, makeBackup: makeBackup, readBackup: readBackup,
        readAll: readAll, restoreAll: restoreAll, removeAll: removeAll,
        checkKvYear: checkKvYear, checkRoDataset: checkRoDataset
    };
})();
