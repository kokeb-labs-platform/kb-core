// SPDX-License-Identifier: MIT
// Copyright (c) 2026 The kb-core authors
//
// What is known about a driver version with the selected kb-core (ADR-0045): its finding, its badge and the field for
// the written reason to use a refused version. The rules are the shared resolver's (compatOf in resolver.mjs), so
// nothing is said before js/boot.mjs has loaded it. Loaded after the first view (defer).
(function (g) {
  'use strict';
  const KB = (g.KB = g.KB || {});

  // The words and the badge of each state.
  const STATES = {
    shipped: { text: 'shipped', badge: 'ok' },
    verified: { text: 'verified since', badge: 'ok' },
    untested: { text: 'untested', badge: 'warn' },
    refused: { text: 'refused', badge: 'err' },
    undeclared: { text: 'no range declared', badge: 'muted' },
  };

  // {state, why, record} of a driver version with one kb-core release, or null when nothing can be said.
  function of(kb, name, version) {
    return KB.engine && kb ? KB.engine.compatOf(kb, name, version) : null;
  }

  // Reports the finding of one selected driver (docs/configurator-checks.md) and returns its state.
  function check(kb, sel, name, version, { err, warn, info }) {
    const c = of(kb, name, version);
    if (!c) return null;
    const what = `${name} ${version}`;
    const pin = kb.pins[name];
    if (c.state === 'refused' && sel.override) {
      warn('CFG-DRV-022', `kb-core ${kb.version} refuses ${what} (${c.why}). It is used anyway: ${sel.override}`, name);
    } else if (c.state === 'refused') {
      err('CFG-DRV-020', `kb-core ${kb.version} refuses ${what}: ${c.why}. ${pin ? `Use ${pin}, or write` : 'Write'} a reason to use it anyway under Advanced.`, name);
    } else if (c.state === 'untested') {
      warn('CFG-DRV-021', `${what} is in the range kb-core ${kb.version} supports, but no passing test with it is recorded.`, name);
    } else if (c.state === 'verified') {
      info('CFG-DRV-023', `${what} is verified since the release: the handler tests of kb-core ${kb.version} passed with it on the host, and it compiled for the target. This says nothing about hardware.`, name);
    } else if (c.state === 'undeclared') {
      info('CFG-DRV-024', `kb-core ${kb.version} declares no version range for ${name}, so nothing is known about ${version} with it.`, name);
    }
    return c;
  }

  // What to say when every selected driver is the version the release shipped with, else null.
  function shippedSet(kb, chosen) {
    if (!kb || kb.kind === 'dev' || !chosen.length || !chosen.every((c) => c.compat && c.compat.state === 'shipped')) return null;
    return `Every driver is the version kb-core ${kb.version} shipped with, so the test evidence of that release covers these versions. It does not cover your board.`;
  }

  // The state as the end of a version's name in the version list.
  function label(kb, s) {
    const c = of(kb, s.name, s.version);
    return c ? `, ${STATES[c.state].text}` : '';
  }

  function badge(kb, s) {
    const c = of(kb, s.name, s.version);
    if (!c) return null;
    const overridden = c.state === 'refused' && s.override;
    const { text, badge: tone } = STATES[c.state];
    return KB.ui.h('span', { class: `badge ${overridden ? 'warn' : tone}`, title: c.why || null, text: overridden ? `${text}, overridden` : text });
  }

  // The written reason to use a refused version, asked for while the version is refused. It is free text, so
  // js/state.js keeps it out of the share link.
  function reason(kb, s, update) {
    const c = of(kb, s.name, s.version);
    if (!c || c.state !== 'refused') return null;
    const h = KB.ui.h;
    const id = 'why-' + s.name;
    return h('div', { class: 'override' },
      h('label', { for: id, text: 'Reason to use it anyway' }),
      h('input', { type: 'text', id, maxlength: 300, value: s.override || '', 'aria-describedby': id + '-note',
        onchange: (e) => { s.override = e.target.value.trim(); if (!s.override) delete s.override; update(); } }),
      h('p', { class: 'sub', id: id + '-note', text: `Refused: ${c.why}. The reason goes into kb-image.yml and the lock, not into the share link.` }));
  }

  KB.compat = { STATES, of, check, shippedSet, label, badge, reason };
})(typeof window !== 'undefined' ? window : globalThis);
