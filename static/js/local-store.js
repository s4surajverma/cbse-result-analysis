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

    function makeBackup(scope, kind) {
        var lister = kind === 'kv' ? listKvYears : listRoDatasets;
        return lister(scope).then(function (res) {
            return {
                format: BACKUP_FORMAT, kind: kind, schema: SCHEMA, created_at: nowIso(),
                records: res.valid.map(function (r) {
                    var c = Object.assign({}, r);
                    delete c.scope; delete c.id;
                    return c;
                })
            };
        });
    }

    /* Validate a backup for the given scope; returns {records, errors}. Does not write. */
    function readBackup(scope, kind, obj) {
        var errors = [];
        if (!obj || obj.format !== BACKUP_FORMAT) return { records: [], errors: ['This is not a KVS Result Analyser backup file.'] };
        if (obj.kind !== kind) return { records: [], errors: ['This backup belongs to a different account type (' + obj.kind + ').'] };
        if (obj.schema !== SCHEMA) return { records: [], errors: ['Unsupported backup version.'] };
        var checker = kind === 'kv' ? checkKvYear : checkRoDataset;
        var records = [];
        (obj.records || []).forEach(function (r, i) {
            var rec = Object.assign({}, r, { scope: scope });
            rec.id = kind === 'kv' ? kvYearId(scope, rec.exam_year, rec.class_level)
                : roDatasetId(scope, rec.exam_year, rec.class_level, rec.kv && rec.kv.id);
            var why = checker(rec);
            if (why) errors.push('Record ' + (i + 1) + ': ' + why);
            else records.push(rec);
        });
        return { records: records, errors: errors };
    }

    function putMany(store, recs) {
        return tx([store], 'readwrite', function (t) {
            var st = t.objectStore(store);
            recs.forEach(function (r) { st.put(r); });
        });
    }

    self.KVSStore = {
        SCHEMA: SCHEMA, open: open, StoreError: StoreError,
        getWorkspace: getWorkspace, saveWorkspace: saveWorkspace, clearWorkspace: clearWorkspace,
        getCached: getCached, putCached: putCached,
        kvYearId: kvYearId, listKvYears: listKvYears, putKvYear: putKvYear, deleteKvYear: deleteKvYear,
        roDatasetId: roDatasetId, listRoDatasets: listRoDatasets, putRoDatasets: putRoDatasets,
        deleteRoDatasets: deleteRoDatasets, deleteRaw: deleteRaw, putMany: putMany,
        getSetting: getSetting, setSetting: setSetting, misreadStudents: misreadStudents,
        estimate: estimate, persist: persist, isPersisted: isPersisted, formatBytes: formatBytes,
        hashBytes: hashBytes, makeBackup: makeBackup, readBackup: readBackup,
        checkKvYear: checkKvYear, checkRoDataset: checkRoDataset
    };
})();
