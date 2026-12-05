const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function makeMockEl() {
  return {
    hidden: false,
    textContent: '',
    innerHTML: '',
    listeners: {},
    querySelectorAll: () => [],
  };
}

const tab = makeMockEl();
const badge = makeMockEl();
const root = makeMockEl();
let redirectedTo = null;

const context = {
  esc: value => String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c])),
  number: value => String(value),
  document: {
    body: {dataset: {view: 'ideology'}},
    getElementById: id => ({'tab-ideology': tab, 'ideology-badge': badge, 'ideology-dashboard': root}[id] || null),
  },
  window: {
    StellarisSetView: view => { redirectedTo = view; },
  },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/ideology.js', 'utf8'), context);

// 1. Disabled (Willpower DLC off) hides tab, clears root, and redirects away from ideology view.
context.renderIdeology({ideology_guide: {enabled: false}});
assert.equal(tab.hidden, true);
assert.equal(root.innerHTML, '');
assert.equal(redirectedTo, 'main');

// 2. Enabled (Willpower DLC on) — unfounded ideology keeps badge hidden (no "NEW" label).
const catalog = JSON.parse(fs.readFileSync('stellaris_guide/willpower_ideology.json', 'utf8'));
context.renderIdeology({
  campaign: {id: 'demo460unfounded'},
  ideology_guide: {
    enabled: true,
    detected_ethic: 'egalitarian',
    founded: false,
    strength: null,
    strength_share: null,
    momentum: null,
    unlocked_hall_slots: 0,
    tech_states: {},
    reach_drivers: [],
    next_action: {title: 'Found Ideology', detail: 'Advocate faction'},
    catalog,
  },
});
assert.equal(tab.hidden, false);
assert.equal(badge.textContent, '');
assert.equal(badge.hidden, true);

// 2b. Founded ideology shows numeric strength badge, opposing-ethic lockout, Nomad mode, and XSS escaping.
context.renderIdeology({
  campaign: {id: 'demo460wil000003'},
  ideology_guide: {
    enabled: true,
    detected_ethic: 'authoritarian',
    detected_reason: 'Fanatic <script>alert(1)</script>',
    founded: true,
    ideology_name: 'Iron <img src=x onerror=1>',
    strength: 520,
    strength_share: 64,
    momentum: 12.5,
    is_authority: true,
    recorded_tenets: ['Juvenile Employment'],
    has_force_of_will: false,
    is_absolute_ethic: false,
    is_nomad: false,
    is_gestalt: false,
    perks_count: 2,
    tech_states: {tech_cultural_envoys: 'researched', tech_galactic_halls: 'researched', tech_ideology_projection_1: 'researched', tech_ideology_projection_2: 'unmet'},
    unlocked_hall_slots: 2,
    reach_drivers: [{label: 'Unity +140/mo', tone: 'good'}],
    next_action: {title: 'Scale to 750', detail: 'Push reach', hotkey: 'F3', ui_path: 'F3 -> Factions'},
    catalog,
  },
});
assert.equal(tab.hidden, false);
assert.equal(badge.textContent, '520');
assert.match(root.innerHTML, /Galactic Hall Builder \(2 \/ 3 Slots Unlocked\)/);
assert.match(root.innerHTML, /Locked \(opposes Authoritarian\)/);
assert.doesNotMatch(root.innerHTML, /<script>/);
assert.doesNotMatch(root.innerHTML, /<img src=x/);

// 3. Real click dispatch: unequipping an equipped chamber leaves an Empty Slot (never auto-refilled back to 3),
//    switching Focus Ethic updates opposing lockouts, and momentum=null does NOT render green checkmark.
const handlers = {};
const interactiveRoot = {
  innerHTML: '',
  querySelectorAll(selector) {
    if (selector === '[data-hall-chamber]') {
      return [...this.innerHTML.matchAll(/<button[^>]*data-hall-chamber="([^"]+)"([^>]*)>/g)].map(m => ({
        dataset: {hallChamber: m[1]},
        disabled: /\bdisabled\b/.test(m[2]),
        addEventListener: (ev, fn) => { handlers[`chamber:${m[1]}`] = fn; },
      }));
    }
    if (selector === '[data-sim-ethic]') {
      return [...this.innerHTML.matchAll(/data-sim-ethic="([^"]+)"/g)].map(m => ({
        dataset: {simEthic: m[1]},
        addEventListener: (ev, fn) => { handlers[`ethic:${m[1]}`] = fn; },
      }));
    }
    return [];
  },
};
context.document.getElementById = id => ({'tab-ideology': tab, 'ideology-badge': badge, 'ideology-dashboard': interactiveRoot}[id] || null);
const interactiveSnap = {
  campaign: {id: 'demo460click0001'},
  ideology_guide: {
    enabled: true,
    detected_ethic: 'authoritarian',
    founded: true,
    strength: 0,
    strength_share: 0,
    momentum: null,
    is_nomad: false,
    unlocked_hall_slots: 2,
    tech_states: {tech_galactic_halls: 'researched'},
    reach_drivers: [],
    next_action: {title: 'Test', detail: 'Detail'},
    catalog,
  },
};
context.renderIdeology(interactiveSnap);
assert.match(interactiveRoot.innerHTML, /○ Positive Ideological Momentum \(check in game\)/);
assert.doesNotMatch(interactiveRoot.innerHTML, /Empty Slot/);
// Unequip 'authority' -> should now show Empty Slot!
handlers['chamber:authority']();
assert.match(interactiveRoot.innerHTML, /Empty Slot/);
// Switch simulated ethic to 'gestalt' -> no "Fanatic" faction copy, Gestalt chamber enabled.
handlers['ethic:gestalt']();
assert.match(interactiveRoot.innerHTML, /Simulating Gestalt/);
assert.doesNotMatch(interactiveRoot.innerHTML, /Active Fanatic Gestalt/);

// 4. Nomad + Willpower renders Arkship / Waystation Hall adaptation.
context.renderIdeology({
  campaign: {id: 'demo460nom000009'},
  ideology_guide: {
    enabled: true,
    detected_ethic: 'materialist',
    founded: true,
    strength: 300,
    strength_share: 50,
    is_nomad: true,
    unlocked_hall_slots: 1,
    tech_states: {},
    reach_drivers: [],
    next_action: {title: 'Nomad step', detail: 'Arkship modules'},
    catalog,
  },
});
assert.match(interactiveRoot.innerHTML, /Nomad Arkship Adaptation/);
console.log('Willpower Ideology UI gating, opposing lockout, chamber unequip, Nomad mode, and XSS tests passed');
