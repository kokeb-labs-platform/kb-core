// SPDX-License-Identifier: MIT
// Copyright (c) 2026 The kb-core authors
//
// The site checks against their own vectors (tests/vectors/resolver), the shared resolver against the shared
// vectors of kb-core (tests/resolver/vectors at the repository root, or KB_SHARED_VECTORS), and the two against
// each other: the site never accepts what the shared rules refuse.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { load, root } from './load.mjs';

const ctx = await load();
const own = join(root, 'tests', 'vectors', 'resolver');
const shared = process.env.KB_SHARED_VECTORS || join(root, '..', 'tests', 'resolver', 'vectors');
const json = (p) => JSON.parse(readFileSync(p, 'utf8'));

function subset(actual, expected, path) {
  if (expected === null || typeof expected !== 'object' || Array.isArray(expected)) {
    assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, path);
    return;
  }
  for (const k of Object.keys(expected)) subset(actual ? actual[k] : undefined, expected[k], `${path}.${k}`);
}

for (const file of readdirSync(own).filter((f) => f.endsWith('.json')).sort()) {
  const vec = json(join(own, file));
  const catalog = json(join(own, vec.catalog));
  test(`site vector ${file}`, () => {
    const r = ctx.KB.resolver.resolve(catalog, JSON.parse(JSON.stringify(vec.image)));
    assert.equal(r.ok, vec.expect.ok, 'ok');
    assert.deepEqual([...r.errors], vec.expect.errors, 'errors');
    assert.deepEqual([...r.warnings], vec.expect.warnings, 'warnings');
    if (vec.expect.infos) assert.deepEqual([...r.infos], vec.expect.infos, 'infos');
    if (vec.expect.resolved) subset(r.resolved, vec.expect.resolved, 'resolved');
    for (const f of r.findings) assert.ok(f.message.length > 10 && !/undefined|\[object|NaN/.test(f.message), `plain message for ${f.code}: ${f.message}`);
  });
  test(`site and shared rules agree on ${file}`, () => {
    const both = ctx.KB.shared.run(catalog, JSON.parse(JSON.stringify(vec.image)));
    const s = both.shared;
    if (!s.ok) assert.equal(both.ok, false, `shared refuses (${s.errors.map((e) => e.code).join(', ')}) but the site would offer the download`);
    // Every shared refusal a site check mirrors is reported by that check.
    const mirrors = new Set(Object.values(ctx.KB.resolver.MIRRORS));
    const site = new Set(both.findings.filter((f) => !f.shared).map((f) => f.mirrors).filter(Boolean));
    const unexplained = s.errors.filter((e) => mirrors.has(e.code) && !site.has(e.code) && !both.findings.some((f) => f.shared && f.code === e.code));
    assert.deepEqual(unexplained, []);
    if (s.ok) {
      // The lock the page offers is exactly the shared resolver's.
      const out = ctx.KB.generate.generate(catalog, vec.image, both);
      assert.equal(out.files.find((f) => f.id === 'lock').text, s.files['kb-image.lock.yml']);
    }
  });
}

const sharedFiles = existsSync(shared) ? readdirSync(shared).filter((f) => f.endsWith('.json')).sort() : [];
test('shared vectors present', { skip: sharedFiles.length ? false : `none at ${shared} (kb-core's tests/resolver/vectors/ lands with the kb tool)` }, () => {});
for (const file of sharedFiles) {
  test(`shared vector ${file} through resolver.mjs`, () => {
    const vec = json(join(shared, file));
    const catalog = typeof vec.catalog === 'string' ? json(join(dirname(join(shared, file)), vec.catalog)) : vec.catalog;
    const engine = ctx.KB.engine;
    if ('selection' in vec) {
      assert.equal(engine.canonicalJson(engine.availability(catalog, vec.selection)), engine.canonicalJson(vec.expect));
      return;
    }
    const got = engine.resolve(catalog, vec.image);
    const pick = (list) => list.map((e) => ({ code: e.code, subject: e.subject, ...("alternative" in e ? { alternative: e.alternative } : {}) }));
    const actual = { ok: got.ok, errors: pick(got.errors), warnings: pick(got.warnings) };
    if (got.ok) {
      actual.lock = got.lock;
      actual.files = engine.files(got.lock);
    }
    assert.equal(engine.canonicalJson(actual), engine.canonicalJson(vec.expect));
  });
}

test('every site code in the specification is exercised, and none is used unspecified', () => {
  const spec = readFileSync(join(root, '..', 'docs', 'configurator-checks.md'), 'utf8');
  const codes = [...new Set([...spec.matchAll(/^\| `(CFG-[A-Z]+-\d{3})` \|/gm)].map((m) => m[1]))];
  assert.ok(codes.length > 30, 'the specification lists the codes');
  const seen = new Set();
  for (const f of readdirSync(own)) {
    const v = json(join(own, f));
    for (const c of [...v.expect.errors, ...v.expect.warnings, ...(v.expect.infos || [])]) seen.add(c);
  }
  const extra = new Set(['CFG-BUS-013', 'CFG-GPIO-003', 'CFG-DRV-012', 'CFG-PORT-004',
    'CFG-DRV-020', 'CFG-DRV-021', 'CFG-DRV-022', 'CFG-DRV-023', 'CFG-DRV-024', 'CFG-SET-003']); // unit tests below and the sample catalogue
  assert.deepEqual(codes.filter((c) => !seen.has(c) && !extra.has(c)), []);
  assert.deepEqual([...seen].filter((c) => !codes.includes(c)), [], 'codes used but not specified');
  const src = ['resolver.js', 'compat.js'].map((f) => readFileSync(join(root, 'js', f), 'utf8')).join();
  const inCode = new Set([...src.matchAll(/'(CFG-[A-Z]+-\d{3})'/g)].map((m) => m[1]));
  assert.deepEqual([...inCode].filter((c) => !codes.includes(c)), [], 'codes in resolver.js but not specified');
  for (const [site, kb] of Object.entries(ctx.KB.resolver.MIRRORS)) {
    assert.match(spec, new RegExp('\\| `' + site + '` \\|[^\\n]*\\| `' + kb + '` \\|'), `${site} mirrors ${kb} in the specification`);
  }
});

test('ADC channel budget (CFG-BUS-013) and kb_core_min note (CFG-DRV-012)', () => {
  const catalog = json(join(root, 'tests', 'vectors', 'catalog-fixture.json'));
  catalog.families.find((f) => f.id === 'esp32').targets.find((t) => t.id === 'esp32c3').buses.adc = 1;
  const image = { image: 'x', kb_core: null, port: null, mcu: { family: 'esp32', target: 'esp32c3', board: 'esp32c3-devkitm' }, rtos: 'freertos',
    drivers: [{ name: 'mcp9700', version: '0.1.0', via: 'adc', bus: 'adc0' }, { name: 'ntc_thermistor', version: '0.1.0', via: 'adc', bus: 'adc0' },
      { name: 'pf1550', version: '0.2.0', via: 'i2c', bus: 'i2c0' }], buses: { adc0: { model: 'guarded' }, i2c0: { model: 'guarded' } } };
  const r = ctx.KB.resolver.resolve(catalog, image);
  assert.ok(r.errors.includes('CFG-BUS-013'));
  assert.ok(r.infos.includes('CFG-DRV-012'));
});

test('the sample catalogue resolves a first selection with warnings and notes only, in both rule sets', () => {
  const cat = ctx.KB_CATALOG;
  const bmp = cat.drivers.find((d) => d.name === 'bmp581');
  const image = { image: 'my-image', kb_core: cat.kb_core.releases[0].version, port: null, mcu: { family: 'esp32', target: 'esp32s3', board: 'generic-esp32s3' }, rtos: 'freertos',
    drivers: [{ name: 'bmp581', version: ctx.KB.resolver.latestVersion(bmp, ctx.KB.resolver.pinOf(cat, cat.kb_core.releases[0].version, bmp)).version, via: 'i2c', bus: 'i2c0' }], buses: { i2c0: { model: 'guarded' } } };
  const r = ctx.KB.shared.run(cat, image);
  assert.equal(r.ok, true, JSON.stringify(r.findings));
  assert.ok(r.infos.includes('CFG-GPIO-003'));
  // The ESP32 port is published (an rc), so it is pinned and warned about like a driver, not noted as inside kb-core.
  assert.ok(!r.infos.includes('CFG-PORT-004'), 'the ESP32 port has its own release');
  assert.equal(r.shared.ok, true);
  // kb-core warns as a release candidate (W01) or, before its first tag, as a development revision (W03).
  const kbWarn = cat.kb_core.releases[0].kind === 'dev' ? 'KB-RES-W03' : 'KB-RES-W01';
  assert.deepEqual(r.shared.warnings.map((w) => w.code).sort(), ['KB-RES-W01', 'KB-RES-W01', kbWarn].sort());
});

test('an older kb-core release gives its own driver pins, on the page and in the shared resolver', () => {
  const cat = ctx.KB_CATALOG;
  const mcp = cat.drivers.find((d) => d.name === 'mcp9700');
  const { pinOf, latestVersion } = ctx.KB.resolver;
  for (const [kb, want] of [['0.1.0-rc.5', '0.1.0-rc.1'], ['0.1.0-rc.6', '0.1.0-rc.3']]) {
    assert.equal(latestVersion(mcp, pinOf(cat, kb, mcp)).version, want);
    const r = ctx.KB.engine.resolve(ctx.KB.shared.kbCatalog(cat), { schema: 1, kb_core: { version: kb }, mcu: { family: 'host' }, drivers: ['mcp9700'] });
    assert.equal(r.lock.drivers[0].version, want);
  }
  // Every released kb-core records its pins, and each is catalogued.
  for (const release of cat.kb_core.releases) {
    for (const [name, version] of Object.entries(release.pins)) {
      assert.ok(cat.drivers.find((d) => d.name === name).versions.some((v) => v.version === version), `${release.version}: ${name} ${version}`);
    }
  }
  // A release that does not pin the driver has no pin; without recorded pins the catalogue-wide pin applies.
  assert.equal(pinOf({ kb_core: { releases: [{ version: '1.0.0', pins: {} }] } }, '1.0.0', { name: 'x', pinned: '2.0.0' }), null);
  assert.equal(pinOf({ kb_core: { releases: [{ version: '1.0.0' }] } }, '1.0.0', { name: 'x', pinned: '2.0.0' }), '2.0.0');
});

test('the page shows each driver state and the override, as the shared resolver decides them (ADR-0045)', () => {
  const cat = JSON.parse(JSON.stringify(ctx.KB_CATALOG));
  const kb = cat.kb_core.releases.find((r) => r.version === '0.1.0-rc.6');
  const pins = kb.pins;
  const run = (name, version, override) => {
    const image = { image: 'x', kb_core: kb.version, port: null, mcu: { family: 'host', target: 'host', board: null }, rtos: 'host',
      drivers: [{ name, version, via: 'i2c', bus: 'i2c0', ...(override ? { override } : {}) }], buses: { i2c0: { model: 'guarded' } } };
    const r = ctx.KB.shared.run(cat, image);
    const codes = r.findings.filter((f) => /^CFG-(DRV|SET)|^KB-RES/.test(f.code)).map((f) => f.code);
    return { codes, files: ctx.KB.generate.generate(cat, image, r), lock: r.shared.lock, ok: r.ok };
  };
  const text = (r, id) => r.files.files.find((f) => f.id === id).text;
  // rc.6 was released before the ranges: its pin only.
  const shipped = run('se05x', pins.se05x);
  assert.deepEqual([...shipped.codes], ['CFG-SET-003']);
  assert.match(text(shipped, 'status'), /shipped with[^]*\| shipped \|/);
  const refused = run('se05x', '0.1.0-rc.3');
  assert.deepEqual([...refused.codes], ['CFG-DRV-020', 'CFG-SET-001']);
  assert.equal(refused.files.ready, false);
  const overridden = run('se05x', '0.1.0-rc.3', 'Needed for "T=1": tested on our bench');
  assert.deepEqual([...overridden.codes], ['CFG-DRV-022', 'CFG-SET-001']);
  assert.equal(overridden.ok, true);
  assert.equal(overridden.lock.drivers[0].compat.override, 'Needed for "T=1": tested on our bench');
  // The reason survives kb-image.yml and the lock, and stays out of the share link.
  const image = ctx.KB.project.parseYaml(text(overridden, 'image'));
  for (const source of [image, ctx.KB.project.imageFromLock(overridden.lock)]) {
    assert.equal(ctx.KB.project.toSelection(cat, source, null).selection.drivers[0].override, 'Needed for "T=1": tested on our bench');
  }
  const { selection } = ctx.KB.project.toSelection(cat, image, null);
  assert.ok(!ctx.KB.state.encode(selection).includes('bench'));
  image.drivers[0].version = pins.se05x;
  const other = ctx.KB.project.toSelection(cat, image, null);
  assert.equal(other.selection.drivers[0].override, undefined);
  assert.match(other.notes.join(), /override of se05x/);
  // A release with ranges: untested, verified since, and a driver without a range.
  kb.ranges = { se05x: '>=0.1.0-rc.2 <0.2.0' };
  kb.compat = {};
  assert.deepEqual([...run('se05x', '0.1.0-rc.3').codes], ['CFG-DRV-021', 'CFG-SET-001']);
  kb.compat = { se05x: { '0.1.0-rc.3': { result: 'pass', run: 'https://example.invalid/1', sha256: 'a'.repeat(64) } } };
  assert.deepEqual([...run('se05x', '0.1.0-rc.3').codes], ['CFG-SET-001', 'CFG-DRV-023']);
  const other1 = cat.drivers.find((d) => d.name === 'bmp581').versions.find((v) => v.version !== pins.bmp581);
  const undeclared = run('bmp581', other1.version);
  assert.deepEqual([...undeclared.codes], ['CFG-SET-001', 'CFG-DRV-024']);
  assert.equal(undeclared.ok, true);
});

test('address assignment search', () => {
  const a = ctx.KB.resolver.assignAddresses([{ name: 'a', addresses: [1, 2] }, { name: 'b', addresses: [1] }, { name: 'c', addresses: [2, 3] }]);
  assert.deepEqual(JSON.parse(JSON.stringify(a)), { a: 2, b: 1, c: 3 });
  assert.equal(ctx.KB.resolver.assignAddresses([{ name: 'a', addresses: [1] }, { name: 'b', addresses: [1] }]), null);
});
