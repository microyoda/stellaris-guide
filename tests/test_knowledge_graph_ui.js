'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');

const codex = require('../static/knowledge-graph.js');
const graphJson = JSON.parse(
  fs.readFileSync(path.join(__dirname, '..', 'stellaris_guide', 'wiki_knowledge_graph.json'), 'utf8')
);

function testUrlAndColorSafety() {
  assert.strictEqual(codex.safeColor('#58ded7'), '#58ded7');
  assert.strictEqual(codex.safeColor('#ABCDEF'), '#ABCDEF');
  for (const badColor of [
    '"><svg onload=alert(1)>',
    '#fff;background:url(javascript:alert(1))',
    'red',
    '#12345',
    null,
    123,
  ]) {
    assert.strictEqual(codex.safeColor(badColor), '#58ded7', `Expected unsafe color sanitized: ${String(badColor)}`);
  }

  assert.strictEqual(codex.isSafeWikiUrl('https://stellaris.paradoxwikis.com/Ethics#Xenophobe_-_Xenophile'), true);
  assert.strictEqual(codex.isSafeWikiUrl('https://stellaris.paradoxwikis.com/The_Shroud'), true);
  for (const bad of [
    '',
    null,
    undefined,
    'https://stellaris.paradoxwikis.com/',
    'http://stellaris.paradoxwikis.com/Ethics',
    'javascript:alert(1)',
    'https://evil.example/https://stellaris.paradoxwikis.com/Ethics',
    'https://stellaris.paradoxwikis.com/Ethics"><script>alert(1)</script>',
    'https://stellaris.paradoxwikis.com/Ethics foo',
    'https://stellaris.paradoxwikis.com/Ethics\x00bar',
    'https://stellaris.paradoxwikis.com/Ethics\x1fbar',
    'https://stellaris.paradoxwikis.com/Ethics\x7fbar',
  ]) {
    assert.strictEqual(codex.isSafeWikiUrl(bad), false, `Expected unsafe URL rejected: ${String(bad)}`);
  }
}

function testNeighborhoodAndEdgeFiltering() {
  const all = codex.buildNeighborhood(graphJson, 'xenophobe');
  assert.strictEqual(all.focus.id, 'xenophobe');
  assert.ok(all.neighbors.length >= 6, 'Xenophobe should have multiple connected concepts');
  assert.ok(all.neighbors.some(n => n.node.id === 'xenophile'), 'Should connect to Xenophile');
  assert.ok(all.neighbors.some(n => n.node.id === 'ethics_attraction'), 'Should connect to Ethics Attraction');

  const opposesOnly = codex.buildNeighborhood(graphJson, 'xenophobe', new Set(['opposes']));
  assert.ok(opposesOnly.links.length >= 2);
  assert.ok(opposesOnly.links.every(l => l.group === 'opposes'));

  // High-degree node exposes full totalNeighbors for Inspector even when radial view caps at 12.
  const eth = codex.buildNeighborhood(graphJson, 'ethics');
  assert.ok(eth.totalNeighbors > 12, 'Ethics hub should expose >12 totalNeighbors');
  assert.strictEqual(eth.allNeighbors.length, eth.totalNeighbors);
  assert.strictEqual(eth.neighbors.length, 12);
}

function testSaveContext() {
  const idx = codex.buildIndex(graphJson);
  const uneSnap = {
    empire: 'United Nations of Earth',
    campaign: {dlc_summary: {known: true, active_ids: ['utopia', 'galactic_paragons']}},
    player: {
      empire_size: 168,
      colonies: 3,
      profile: {ethics: ['ethic_fanatic_egalitarian', 'ethic_xenophile'], is_nomad: false},
    },
    planets: [
      {name: 'Earth', stability: 72, free_amenities: 8, crime: 0},
      {name: 'Saldar Prime', stability: 42, free_amenities: -4, crime: 35},
    ],
  };

  const xenoCtx = codex.computeSaveContext(idx.byId.get('xenophobe'), uneSnap);
  assert.strictEqual(xenoCtx.level, 'warn');
  assert.ok(xenoCtx.text.includes('conflicts with your Xenophile'));

  const xphileCtx = codex.computeSaveContext(idx.byId.get('xenophile'), uneSnap);
  assert.strictEqual(xphileCtx.level, 'info');
  assert.ok(xphileCtx.text.includes('aligns with your governing doctrine'));

  const stabCtx = codex.computeSaveContext(idx.byId.get('stability'), uneSnap);
  assert.strictEqual(stabCtx.level, 'warn');
  assert.ok(stabCtx.text.includes('Saldar Prime'));

  const crimeCtx = codex.computeSaveContext(idx.byId.get('crime'), uneSnap);
  assert.strictEqual(crimeCtx.level, 'warn');
  assert.ok(crimeCtx.text.includes('Saldar Prime'));

  const dlcCtx = codex.computeSaveContext(idx.byId.get('astral_rift'), uneSnap);
  assert.strictEqual(dlcCtx.level, 'warn');
  assert.ok(dlcCtx.text.includes('Astral Planes'));

  // Galactic Paragons is active in uneSnap -> must NOT warn inactive.
  const paraCtx = codex.computeSaveContext(idx.byId.get('paragons'), uneSnap);
  assert.strictEqual(paraCtx, null);

  assert.strictEqual(codex.computeSaveContext(idx.byId.get('xenophobe'), null), null);
}

async function testRenderXssAndAccessibility() {
  const rootEl = {
    innerHTML: '',
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  const badgeEl = {textContent: ''};
  global.document = {
    body: {dataset: {view: 'codex'}},
    activeElement: null,
    getElementById: id => (id === 'codex-dashboard' ? rootEl : id === 'codex-badge' ? badgeEl : null),
  };

  // Tamper one category color to verify SVG injection is completely blocked.
  const tamperedGraph = JSON.parse(JSON.stringify(graphJson));
  tamperedGraph.categories[3].color = '"><svg onload=alert(1)>';

  global.window = {
    STELLARIS_API: {
      async getWikiGraph() {
        return tamperedGraph;
      },
    },
    StellarisSetView: () => {},
  };

  await codex.openCodexConcept('xenophobe');
  codex.renderCodex({
    empire: '<img src=x onerror=alert(1)>',
    player: {profile: {ethics: ['ethic_xenophile']}},
    planets: [],
  }, {force: true});

  assert.strictEqual(badgeEl.textContent, '106');
  assert.ok(rootEl.innerHTML.includes('<svg class="codex-svg"'), 'Should render pure-SVG graph');
  assert.ok(rootEl.innerHTML.includes('role="group"'), 'SVG should use role="group" for interactive child accessibility');
  assert.ok(rootEl.innerHTML.includes('aria-label="Search Stellaris concepts"'), 'Search input should have aria-label');
  assert.ok(rootEl.innerHTML.includes('https://stellaris.paradoxwikis.com/Ethics#Xenophobe_-_Xenophile'));
  assert.ok(rootEl.innerHTML.includes('rel="noopener noreferrer"'));
  assert.ok(!rootEl.innerHTML.includes('<img src=x'), 'XSS payload in empire name must be escaped');
  assert.ok(!rootEl.innerHTML.includes('onload=alert(1)'), 'SVG color injection must be stripped');
  assert.ok(rootEl.innerHTML.includes('&lt;img src=x'), 'Escaped empire name should be present');
}

(async () => {
  testUrlAndColorSafety();
  testNeighborhoodAndEdgeFiltering();
  testSaveContext();
  await testRenderXssAndAccessibility();
  console.log('test_knowledge_graph_ui.js: ALL PASSED');
})().catch(err => {
  console.error(err);
  process.exit(1);
});
