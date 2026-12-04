const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const techBranches = {innerHTML: '', querySelectorAll: () => []};
const context = {
  $: id => { assert.equal(id, 'tech-branches'); return techBranches; },
  esc: value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;'),
  number: value => String(value),
  encodeURIComponent,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/tech-overview.js', 'utf8'), context);

context.renderTechOverview({technology: {
  branches: {engineering: {
    current_id: 'tech_current', current: 'Current', alternatives: ['Powered Exoskeletons'],
    alternative_ids: ['tech_powered_exoskeletons'], recommendation: 'Powered Exoskeletons',
  }},
  overview: {
    labels: {tech_current: 'Localized Current', tech_powered_exoskeletons: 'Localized Exoskeletons'},
    gates: {engineering: {status: 'unverified', count: 0, required: 0, display_count: 0}},
  },
}});
assert.match(techBranches.innerHTML, /Localized Exoskeletons/);
assert.match(techBranches.innerHTML, /research-option suggested/);
assert.match(techBranches.innerHTML, /aria-label="Explore route for Localized Exoskeletons"/);
assert.match(techBranches.innerHTML, /No base-game count needed · verify mods/);

context.renderTechOverview({technology: {branches: {}, overview: {}}});
assert.match(techBranches.innerHTML, /Tier rule unavailable/);
assert.match(techBranches.innerHTML, /No alternatives could be read/);

// Gameplay Tech Path strategy strip, roadmap, cross-branch alert, scored cards, dynamic Tier 4 gate, and XSS escaping.
const strategyStrip = {hidden: true, innerHTML: '', querySelectorAll: () => [], querySelector: () => null};
const roadmapPanel = {hidden: true, innerHTML: ''};
context.document = {
  getElementById: id => ({'tech-strategy-strip': strategyStrip, 'tech-roadmap-panel': roadmapPanel}[id] || null),
};
context.renderTechOverview({technology: {
  branches: {
    engineering: {
      current_id: 'tech_cruisers', current: 'Cruisers',
      alternatives: ['Battleships'], alternative_ids: ['tech_battleships'],
    },
  },
  overview: {
    labels: {tech_cruisers: 'Cruisers', tech_battleships: 'Battleships'},
    gates: {engineering: {tier: 4, prev_tier: 3, status: 'closed', count: 4, required: 6, display_count: 4, completed: ['Cruisers'], on_cards: []}},
    plan: {
      selected_playstyle: 'crisis', active_playstyle: 'crisis', active_playstyle_label: 'Crisis / Cosmogenesis',
      detected_playstyle: 'tall_tech', detected_playstyle_reason: 'Test <script>alert(1)</script>',
      selected_ascension: 'psionic', active_ascension: 'psionic', active_ascension_label: 'Psionic / Shroud',
      title: 'Crisis & Cosmogenesis Rush', description: 'Push endgame power.',
      progress: {done: 1, total: 2},
      roadmap: [{id: 'tech_battleships', name: 'Battleships', area: 'engineering', tier: 4, state: 'saved_option', why: 'Core hull', is_ascension: false}],
      cross_blocker: {text: 'Zero-Point Power needed', target_id: 'tech_zero_point_power', target_name: 'Zero-Point Power'},
      signals: [{label: 'Alloys +30/mo', tone: 'good'}],
      tips: {engineering: 'Use Voidcraft scientist.'},
      card_scores: {engineering: [{id: 'tech_battleships', name: 'Battleships', tier: 4, recommended: true, dilute: false, badges: [{kind: 'top', label: 'Crisis Milestone'}], reason: 'Core hull.'}]},
      catalog: {playstyles: [{id: 'crisis', label: 'Crisis / Cosmogenesis', tone: 'crisis'}], ascensions: [{id: 'psionic', label: 'Psionic / Shroud'}]},
    },
  },
}});
assert.equal(strategyStrip.hidden, false);
assert.equal(roadmapPanel.hidden, false);
assert.match(strategyStrip.innerHTML, /Crisis \/ Cosmogenesis/);
assert.doesNotMatch(strategyStrip.innerHTML, /<script>/);
assert.match(roadmapPanel.innerHTML, /Cross-Branch Alert:/);
assert.match(techBranches.innerHTML, /Next tier · Engineering Tier 4/);
assert.match(techBranches.innerHTML, /Tier 4 needs 2 more · 4 \/ 6/);
assert.match(techBranches.innerHTML, /Crisis Milestone/);
assert.match(techBranches.innerHTML, /Use Voidcraft scientist/);
console.log('Tech overview success and missing-data cases passed');
