// Deterministic DOM adapter for the real shared loader; no browser/network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {test} from 'node:test';

const source = readFileSync(new URL('../teaching/templates/teaching/load_batches.js', import.meta.url), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));

function harness(initial = ['1', '2']) {
  const attributes = new Set();
  const handlers = {};
  const requests = [];
  const inserted = [];
  const assignments = [];
  let fragment;
  const button = {
    isConnected: true, dataset: {next: '2', after: 'signed-boundary'},
    getClientRects: () => [], hasAttribute: key => attributes.has(key),
    setAttribute: key => attributes.add(key), removeAttribute: key => attributes.delete(key),
    closest: selector => selector === '.more, [data-more]' ? marker : button,
  };
  const list = {
    isConnected: true, localName: 'tbody', dataset: {section: 'rooms'},
    querySelectorAll: () => initial.map(record => ({dataset: {record}})),
    querySelector: () => button.isConnected ? button : null,
    addEventListener: (name, fn) => {handlers[name] = fn;},
  };
  const marker = {
    parentElement: list, isConnected: true, contains: element => element === button,
    querySelector: () => null,
    replaceWith: (...children) => {
      inserted.push(...children);
      marker.isConnected = button.isConnected = false;
      marker.parentElement = null;
    },
  };
  const main = {querySelectorAll: () => [list], addEventListener() {}};
  const location = {
    href: 'http://127.0.0.1/classes/?tab=history',
    assign: url => assignments.push(String(url)), reload: () => assignments.push('reload'),
  };
  const document = {
    addEventListener: (_, fn) => fn(), getElementById: () => main,
    createElement: () => ({
      set innerHTML(_) {}, get children() {return fragment.rows;},
      querySelectorAll: () => fragment.rows,
      querySelector: selector => selector === 'main,script' ? null : fragment.next || null,
    }),
  };
  const window = {addEventListener: (name, fn) => {handlers[name] = fn;}};
  const fetch = (url, options) => new Promise(resolve => {requests.push({url, options, resolve});});
  runInNewContext(source, {URL, AbortController, setTimeout, clearTimeout, fetch, window, document, location});
  return {
    button, attributes, requests, inserted, assignments, location, list, marker, handlers,
    click: () => handlers.click({target: button, preventDefault() {}}),
    reply: (records, status = 200) => {
      fragment = {rows: records.map(record => ({dataset: {record}}))};
      requests.at(-1).resolve({status, ok: status === 200, text: async () => ''});
    },
  };
}

test('one in-flight request; exact signed continuation; append new records', async () => {
  const h = harness();
  h.click(); h.click();
  assert.equal(h.requests.length, 1);
  assert.equal(h.requests[0].url.searchParams.get('after'), 'signed-boundary');
  assert.equal(h.requests[0].url.searchParams.get('page'), '2');
  assert.equal(h.requests[0].url.searchParams.get('tab'), 'history');
  h.reply(['3', '4']); await settle();
  assert.deepEqual(h.inserted.map(row => row.dataset.record), ['3', '4']);
});

test('late response after filter/navigation change is ignored', async () => {
  const h = harness(); h.click();
  h.location.href = 'http://127.0.0.1/classes/?tab=history&q=new';
  h.reply(['3']); await settle();
  assert.equal(h.inserted.length, 0);
});

test('detached marker cannot be updated by stale response', async () => {
  const h = harness(); h.click();
  h.marker.parentElement = null;
  h.reply(['3']); await settle();
  assert.equal(h.inserted.length, 0);
});

test('changed boundary and overlapping record prompt first-page refresh', async () => {
  for (const [rows, status] of [[[], 404], [['2', '3'], 200]]) {
    const h = harness(); h.click(); h.reply(rows, status); await settle();
    assert.equal(h.inserted.length, 0);
    assert(h.attributes.has('data-refresh'));
    h.click();
    assert.equal(h.requests.length, 1);
    assert.equal(h.assignments[0], 'http://127.0.0.1/classes/?tab=history');
  }
});

test('oversized fragment cannot append; failed request is retryable', async () => {
  const h = harness(); h.click(); h.reply(Array.from({length: 21}, (_, i) => String(i + 3))); await settle();
  assert.equal(h.inserted.length, 0);
  assert(h.attributes.has('data-failed'));
  assert(!h.attributes.has('aria-busy'));
  h.click(); h.reply(['3']); await settle();
  assert.equal(h.inserted.length, 1);
});

test('pagehide aborts the request and a delayed response cannot append', async () => {
  const h = harness(); h.click(); h.handlers.pagehide();
  assert(h.requests[0].options.signal.aborted);
  h.reply(['3']); await settle();
  assert.equal(h.inserted.length, 0);
});
