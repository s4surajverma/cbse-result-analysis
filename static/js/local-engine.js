/*
 * KVS Result Analyser — client for the on-device analysis engine.
 * Starts the Web Worker lazily and exchanges messages with it.
 * Result data passed here stays inside this browser.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {};
    var worker = null, ready = null, seq = 0;
    var pending = new Map();
    var listeners = new Set();
    var lastStage = '';

    function supported() {
        return typeof WebAssembly === 'object' && typeof Worker === 'function' && 'indexedDB' in window;
    }

    function fail(err) {
        pending.forEach(function (p) { p.reject(err); });
        pending.clear();
        if (worker) { try { worker.terminate(); } catch (e) {} }
        worker = null; ready = null;
    }

    function post(cmd, args, transfer) {
        return new Promise(function (resolve, reject) {
            var id = ++seq;
            pending.set(id, { resolve: resolve, reject: reject });
            worker.postMessage({ id: id, cmd: cmd, args: args }, transfer || []);
        });
    }

    function ensure() {
        if (ready) return ready;
        if (!supported()) return Promise.reject(new Error('This browser cannot run the on-device analysis engine. Please use a current version of Chrome, Edge or Firefox.'));
        worker = new Worker(cfg.workerUrl);
        worker.onmessage = function (e) {
            var m = e.data || {};
            if (m.type === 'progress') {
                lastStage = m.stage;
                listeners.forEach(function (fn) { try { fn(m.stage); } catch (x) {} });
                return;
            }
            var p = pending.get(m.id);
            if (!p) return;
            pending.delete(m.id);
            if (m.ok) p.resolve(m.result);
            else {
                var err = new Error(m.error || 'Engine error');
                err.detail = m.detail;
                p.reject(err);
            }
        };
        worker.onerror = function (e) {
            fail(new Error('The on-device analysis engine could not start' + (e && e.message ? ': ' + e.message : '') +
                '. Check your internet connection (the engine is downloaded once) and reload.'));
        };
        ready = post('init', { pyodideBase: cfg.pyodideBase, bundleUrl: cfg.bundleUrl, wheelsBase: cfg.wheelsBase })
            .catch(function (err) { fail(err); throw err; });
        return ready;
    }

    /* call(cmd, args, files) — files: {field: ArrayBuffer} transferred to the worker */
    function call(cmd, args, files) {
        return ensure().then(function () {
            var a = Object.assign({}, args || {});
            var transfer = [];
            if (files) {
                a.__files = files;
                Object.keys(files).forEach(function (k) { transfer.push(files[k]); });
            }
            return post(cmd, a, transfer);
        });
    }

    window.KVSEngine = {
        supported: supported,
        warm: function () { return ensure().catch(function () {}); },
        call: call,
        isStarted: function () { return !!ready; },
        lastStage: function () { return lastStage; },
        onProgress: function (fn) { listeners.add(fn); return function () { listeners.delete(fn); }; }
    };
})();
