/* Stellaris: Willpower DLC-gated Ideology Guide, Ethic Simulator & Galactic Hall Builder. */
(() => {
  let ideologyCampaignKey = '';
  let simEthic = '';
  let placementMode = 'colony';
  let equippedChambers = [];

  const getEl = id => (typeof document !== 'undefined' && document.getElementById ? document.getElementById(id) : null);

  function renderIdeology(snapshot) {
    const tab = getEl('tab-ideology');
    const badge = getEl('ideology-badge');
    const root = getEl('ideology-dashboard');
    const guide = snapshot?.ideology_guide;
    const enabled = Boolean(guide && guide.enabled);

    if (tab) tab.hidden = !enabled;
    if (!enabled) {
      if (badge) {
        badge.textContent = '';
        badge.hidden = true;
      }
      if (root) root.innerHTML = '';
      if (typeof document !== 'undefined' && document.body?.dataset?.view === 'ideology' && typeof window !== 'undefined' && typeof window.StellarisSetView === 'function') {
        window.StellarisSetView('main');
      }
      return;
    }

    const catalog = guide.catalog || {};
    const ethics = Array.isArray(catalog.ethics) ? catalog.ethics : [];
    const chambers = Array.isArray(catalog.chambers) ? catalog.chambers : [];
    const ethById = new Map(ethics.map(e => [e.id, e]));
    const chById = new Map(chambers.map(c => [c.id, c]));

    const cKey = `${snapshot?.campaign?.id || snapshot?.empire || ''}:${guide.detected_ethic || ''}`;
    if (cKey !== ideologyCampaignKey) {
      ideologyCampaignKey = cKey;
      simEthic = guide.detected_ethic || ethics[0]?.id || 'egalitarian';
      placementMode = 'colony';
      equippedChambers = [...(ethById.get(simEthic)?.recommended_chambers || [])];
    }
    if (!ethById.has(simEthic)) {
      simEthic = guide.detected_ethic || ethics[0]?.id || 'egalitarian';
      equippedChambers = [...(ethById.get(simEthic)?.recommended_chambers || [])];
    }

    const eth = ethById.get(simEthic) || {
      id: simEthic, label: simEthic, term: 'Ideology', opposes: null,
      civic_synergy: '', recommended_chambers: [], tenets: [],
      colony_tip: '', border_tip: '', fow_note: '', absolute_payoff: '',
    };

    // Enforce opposing-ethic & gestalt lockout on equipped chambers.
    // Only backfill from recommended_chambers when loadout is empty (so users can unequip slots).
    equippedChambers = equippedChambers.filter(cid => {
      const ch = chById.get(cid);
      if (!ch) return false;
      if (eth.opposes && ch.ethic === eth.opposes) return false;
      if (ch.ethic === 'gestalt' && simEthic !== 'gestalt') return false;
      return true;
    });
    if (!equippedChambers.length) {
      for (const rc of (eth.recommended_chambers || [])) {
        if (equippedChambers.length < 3 && !equippedChambers.includes(rc) && chById.has(rc)) {
          equippedChambers.push(rc);
        }
      }
    }

    const strength = typeof guide.strength === 'number' && Number.isFinite(guide.strength) ? guide.strength : null;
    const share = typeof guide.strength_share === 'number' && Number.isFinite(guide.strength_share) ? guide.strength_share : null;
    const momentum = typeof guide.momentum === 'number' && Number.isFinite(guide.momentum) ? guide.momentum : null;
    const founded = Boolean(guide.founded);
    const sNum = strength ?? 0;
    const shNum = share ?? 0;
    const unlockedSlots = Number(guide.unlocked_hall_slots || 0);
    const isNomad = Boolean(guide.is_nomad);

    if (badge) {
      const showStrength = founded && strength != null;
      badge.textContent = showStrength ? String(Math.round(strength)) : '';
      badge.hidden = !showStrength;
    }
    if (!root) return;

    const ethicPillsHtml = ethics.map(e => {
      const isDet = e.id === guide.detected_ethic;
      const isAct = e.id === simEthic;
      return `<button type="button" class="ethic-pill ${isAct ? 'active' : ''}" data-sim-ethic="${esc(e.id)}" title="${esc(isDet ? `Detected: ${guide.detected_reason || ''}` : `Simulate ${e.label}`)}">${isDet ? '<span class="auto-dot"></span>' : ''}${esc(e.label)}${isDet ? ' <small>(Auto)</small>' : ''}</button>`;
    }).join('');

    const driverPills = (guide.reach_drivers || []).map(d =>
      `<span class="mini-pill ${esc(d.tone || '')}">${esc(d.label)}</span>`
    ).join('');

    const rawThresholds = Array.isArray(catalog.thresholds) && catalog.thresholds.length ? catalog.thresholds : [
      {strength: 0, title: 'Found Ideology', short: '100 Inf + 1,000 Unity after 1st Contact'},
      {strength: 250, title: 'Tenet I & Halls', short: 'Galactic Halls tech + Paragon unlock'},
      {strength: 500, title: 'Tenet II & Proj I', short: 'Ideology Projection I + 2nd Chamber'},
      {strength: 750, title: 'Absolute Ethic', short: 'Tenet III + >75% share embrace'},
      {strength: 1000, title: 'Galactic Mandate', short: 'Tenet IV + Force of Will victory'},
    ];
    const stages = rawThresholds.map(t => {
      const req = Number(t.strength || 0);
      const done = req === 0
        ? founded
        : req === 750
          ? Boolean(guide.is_absolute_ethic) || (founded && strength != null && sNum >= 750 && share != null && shNum > 75)
          : (founded && strength != null && sNum >= req);
      return {req, title: t.title || '', desc: t.short || '', done};
    });
    const firstPending = stages.findIndex(s => !s.done);
    const stagesHtml = stages.map((s, idx) => {
      const cls = s.done ? 'done' : (idx === firstPending ? 'current' : '');
      const b = s.done ? '<span class="stage-badge done">Done ✓</span>' : (idx === firstPending ? '<span class="stage-badge now">Next</span>' : '<span class="stage-badge lock">Locked</span>');
      return `<div class="ideology-stage-card ${cls}"><div class="ideology-stage-top"><span>${esc(s.req)} Str</span>${b}</div><strong>${esc(s.title)}</strong><small>${esc(s.desc)}</small></div>`;
    }).join('');

    const nextAct = guide.next_action || {};
    const techStates = guide.tech_states || {};
    const techChips = [
      ['tech_cultural_envoys', 'Cultural Envoys'],
      ['tech_galactic_halls', 'Galactic Halls'],
      ['tech_ideology_projection_1', 'Projection I'],
      ['tech_ideology_projection_2', 'Projection II'],
    ].map(([tid, label]) => {
      const st = techStates[tid] || 'unmet';
      const mark = st === 'researched' ? '✓' : st === 'researching' ? '●' : st === 'saved_option' ? '★' : '○';
      return `<button type="button" class="inline-tech-btn" data-tech-route="${esc(tid)}">${mark} ${esc(label)} ↗</button>`;
    }).join('');

    const authorityTag = founded
      ? `${guide.is_authority === true ? 'Ideological Authority' : guide.is_authority === false ? 'Ideology Adherent' : 'Ideology Active'}${momentum != null ? ` · Momentum ${momentum >= 0 ? '+' : ''}${number(momentum)}` : ''}`
      : 'Ideology Not Founded Yet';
    const strengthPct = strength != null ? Math.min(100, Math.max(0, Math.round(strength / 10))) : (founded ? 15 : 0);
    const strengthCopy = strength != null ? `${number(strength)} / 1,000` : (founded ? 'Active (check Strength in game)' : '0 / 1,000');
    const shareCopy = share != null ? `${number(share)}%${share > 75 ? ' ✓ (>75% met)' : ' (need >75% for Absolute)'}` : 'Check in game (need >75% for Absolute)';

    const recordedTenets = Array.isArray(guide.recorded_tenets) ? guide.recorded_tenets : [];
    const tenetSlots = (catalog.tenet_slots || []).map((slot, idx) => {
      const reqStr = Number(slot.strength || 250);
      const isOpen = founded && (strength != null ? sNum >= reqStr : idx < recordedTenets.length);
      const val = recordedTenets[idx] || (isOpen ? 'Open Slot — Ready to Codify' : 'Locked');
      return `<div class="tenet-slot ${isOpen ? 'open' : ''}"><span>Intensity ${esc(slot.intensity)} · ${esc(reqStr)} Str</span><strong>${esc(val)}</strong><small>${esc(slot.swap_cost || '')}</small></div>`;
    }).join('');

    const tenetRecs = (eth.tenets || []).map(t =>
      `<div class="tenet-rec"><div class="tenet-rec-head"><strong>${esc(t.name)}</strong><span class="${t.tier === 'S' ? 'tenet-tier-s' : 'tenet-tier-a'}">${esc(t.tier)}-Tier Priority</span></div><p>${esc(t.note)}</p></div>`
    ).join('') + `<div class="tenet-rec"><div class="tenet-rec-head"><strong>Momentum Guardrail</strong><span class="mini-pill watch">Keep Aligned</span></div><p>Stay aligned with codified Tenets and keep 100+ Influence banked for 6-month rerolls — negative Momentum risks colony radicalization.</p></div>`;

    const hallSlotDefs = [
      { label: 'Slot 1 · Base Hall', req: '250 Str + Galactic Halls', open: unlockedSlots >= 1 },
      { label: 'Slot 2 · Projection I', req: '500 Str + Projection I', open: unlockedSlots >= 2 },
      { label: 'Slot 3 · Projection II', req: 'Tier 4 Projection II', open: unlockedSlots >= 3 },
    ];
    const hallSlotsHtml = hallSlotDefs.map((sl, i) => {
      const ch = chById.get(equippedChambers[i]);
      return `<div class="hall-slot ${sl.open ? 'unlocked' : 'locked'}"><span>${esc(sl.label)}</span><strong>${esc(ch ? ch.name : 'Empty Slot')}</strong><small>${esc(sl.open ? (ch ? ch.effect : 'Unlocked') : `Locked · ${sl.req}`)}</small></div>`;
    }).join('');

    const chamberGridHtml = chambers.map(c => {
      const isBlocked = Boolean(eth.opposes && c.ethic === eth.opposes);
      const isGestaltOnly = c.ethic === 'gestalt' && simEthic !== 'gestalt';
      const disabled = isBlocked || isGestaltOnly;
      const eq = equippedChambers.includes(c.id);
      const rec = (eth.recommended_chambers || []).includes(c.id);
      const sub = isBlocked ? `Locked (opposes ${eth.label})` : isGestaltOnly ? 'Gestalt only' : c.effect;
      return `<button type="button" class="chamber-btn ${eq ? 'equipped' : ''} ${rec && !eq ? 'recommended' : ''}" data-hall-chamber="${esc(c.id)}" ${disabled ? 'disabled' : ''}><strong>${esc(c.name)}</strong><small>${esc(sub)}</small></button>`;
    }).join('');

    const placementNote = isNomad
      ? `<strong>Nomad Arkship Adaptation:</strong> Nomads equip Galactic Hall functionality via Arkship &amp; Waystation modules instead of static megastructures — project ${esc(eth.label)} Reach along your Waylines.`
      : placementMode === 'colony'
        ? `<strong>Core Colony Orbit:</strong> ${esc(eth.colony_tip)} <em>(Relocation costs Energy with a 10-year cooldown.)</em>`
        : `<strong>Border Projection Mode:</strong> ${esc(eth.border_tip)} <em>(Pair with Starbase Ideological Beacons &amp; Cultural Envoys.)</em>`;

    const perksCount = Number(guide.perks_count || 0);
    const hasHallTech = techStates.tech_galactic_halls === 'researched';
    const absStrMet = strength != null && sNum >= 750;
    const absShareMet = share != null && shNum > 75;
    const momMet = momentum != null && momentum > 0;
    const isSimulated = simEthic !== guide.detected_ethic;
    const isGestaltView = simEthic === 'gestalt';
    const detectedEth = ethById.get(guide.detected_ethic);
    const roadmapTitle = isSimulated
      ? `Simulating ${eth.label} ${eth.term} Roadmap`
      : (guide.ideology_name ? `${guide.ideology_name} (${eth.label} ${eth.term})` : `${eth.label} ${eth.term} Roadmap`);
    const roadmapSub = founded
      ? `Tracking milestones from founding to ${isGestaltView ? 'Gestalt Peak (750)' : `Absolute ${eth.label} (750)`} and Galactic Mandate (1,000).`
      : (isGestaltView
        ? 'Establish First Contact, build Unity and Amenities, and spend 100 Influence + 1,000 Unity to formalize your Gestalt Instinct / Directive.'
        : `Cultivate a Fanatic ${eth.label} Faction (+50% output), establish First Contact, and spend 100 Influence + 1,000 Unity to found.`);
    const nextActionEyebrow = isSimulated && detectedEth
      ? `NEXT WILLPOWER ACTION · LIVE SAVE (${detectedEth.label.toUpperCase()})`
      : 'NEXT WILLPOWER ACTION';

    root.innerHTML = `
      <section class="ideology-strip" aria-label="Focus ethic simulator and reach drivers">
        <div class="ideology-strip-row">
          <div class="ideology-strip-group"><span class="context-label">Focus Ethic</span>${ethicPillsHtml}</div>
        </div>
        <div class="ideology-strip-row">
          <div class="ideology-strip-group"><span class="context-label">Reach Drivers</span>${driverPills}</div>
          <div class="ideology-strip-group">
            <span class="mini-pill violet">${esc(eth.label)} ${esc(eth.term)}${isSimulated ? ' · Simulating' : ''}</span>
            ${eth.civic_synergy ? `<span class="mini-pill">${esc(eth.civic_synergy)}</span>` : ''}
          </div>
        </div>
      </section>

      <section class="panel ideology-panel">
        <div class="panel-head">
          <div>
            <span class="eyebrow violet">IDEOLOGY PROGRESSION · 0 → 1,000 STRENGTH</span>
            <h2>${esc(roadmapTitle)}</h2>
            <p>${esc(roadmapSub)}</p>
          </div>
          <span class="tag violet">${esc(authorityTag)}</span>
        </div>
        <div class="strength-bar-wrap">
          <div class="strength-bar-head">
            <span>Ideological Strength: <strong>${esc(strengthCopy)}</strong></span>
            <span>Galaxy Share: <strong>${esc(shareCopy)}</strong></span>
          </div>
          <div class="strength-track"><div class="strength-fill" style="width:${strengthPct}%"></div></div>
        </div>
        <div class="ideology-stage-grid">${stagesHtml}</div>
        <div class="recommendation ideology-next-box">
          <span class="eyebrow violet">${esc(nextActionEyebrow)}</span>
          <h3>${esc(nextAct.title || '')}</h3>
          <div class="rule-meta">
            <div class="rule-badges">${nextAct.hotkey ? `<span class="hotkey-pill">${esc(nextAct.hotkey)}</span>` : ''}</div>
            ${nextAct.ui_path ? `<div class="ui-path-line">In-game: ${esc(nextAct.ui_path)}</div>` : ''}
          </div>
          <p>${esc(nextAct.detail || '')}</p>
          <div class="ideology-tech-row">${techChips}</div>
        </div>
      </section>

      <div class="ideology-builder-grid">
        <section class="panel">
          <div class="panel-head">
            <div>
              <span class="eyebrow gold">TENET DRAFTING · INTENSITY I–IV</span>
              <h2>${esc(eth.label)} Tenets</h2>
              <p>Each unlocked slot drafts 3 random options from 95 total tenets (6-month reroll: 100 Influence).</p>
            </div>
          </div>
          <div class="tenet-slots">${tenetSlots}</div>
          <div class="tenet-rec-list">${tenetRecs}</div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <span class="eyebrow">GALACTIC HALLS &amp; CHAMBERS</span>
              <h2>${esc(isNomad ? 'Nomad Arkship & Waystation Hall Modules' : `Galactic Hall Builder (${unlockedSlots} / 3 Slots Unlocked)`)}</h2>
              <p>${esc(isNomad ? 'Nomads equip Galactic Hall effects via Arkship & Waystation modules.' : `Click Chambers to plan your ${eth.label} Hall. Opposing-ethic Chambers are automatically locked.`)}</p>
            </div>
            ${isNomad ? '' : `<div class="segmented" role="group" aria-label="Galactic Hall placement"><button type="button" data-hall-place="colony" class="${placementMode === 'colony' ? 'active' : ''}">Orbit Colony</button><button type="button" data-hall-place="border" class="${placementMode === 'border' ? 'active' : ''}">Border Push</button></div>`}
          </div>
          <div class="hall-slots">${hallSlotsHtml}</div>
          <span class="context-label">Choose Chambers (Opposing Ethic Locked)</span>
          <div class="chamber-grid">${chamberGridHtml}</div>
          <div class="hall-placement-note">${placementNote}</div>
        </section>
      </div>

      <section class="panel">
        <div class="panel-head">
          <div>
            <span class="eyebrow violet">ENDGAME SYNERGIES &amp; VICTORY</span>
            <h2>Absolute Ethic, Paragons &amp; Force of Will</h2>
            <p>Track prerequisites for supercharging ${esc(eth.label)} and launching the soft-power Force of Will victory path.</p>
          </div>
        </div>
        <div class="ideology-checklist-grid">
          <div class="ideology-check-card">
            <span class="eyebrow violet">${esc(isGestaltView ? 'GESTALT PEAK' : 'ABSOLUTE ETHIC')}</span>
            <h3>${esc(isGestaltView ? 'Gestalt Supremacy' : `Absolute ${eth.label}`)}</h3>
            <ul class="ideology-check-list">
              <li class="${absStrMet ? 'met' : ''}">${absStrMet ? '✓' : '○'} Ideological Strength ≥ 750 (${esc(strength != null ? number(strength) : 'check in game')})</li>
              <li class="${absShareMet ? 'met' : ''}">${absShareMet ? '✓' : '○'} Hold &gt; 75% Ideology share (${esc(share != null ? `${number(share)}%` : 'check in game')})</li>
              <li class="${guide.is_absolute_ethic ? 'met' : 'warn'}">${guide.is_absolute_ethic ? '✓ Adopted Absolute Ethic' : (isGestaltView ? '○ Maintain peak Gestalt Instinct / Directive strength' : '○ Embrace Fanatic Faction (uses all 3 ethic points)')}</li>
            </ul>
            <p>${esc(eth.absolute_payoff || '')}</p>
          </div>
          <div class="ideology-check-card">
            <span class="eyebrow gold">IDEOLOGICAL PARAGON</span>
            <h3>${esc(isGestaltView ? 'Gestalt Hall & Momentum' : `${eth.label} Paragon`)}</h3>
            <ul class="ideology-check-list">
              <li class="${hasHallTech ? 'met' : ''}">${hasHallTech ? '✓' : '○'} Galactic Halls unlocked &amp; constructed</li>
              <li class="${momMet ? 'met' : ''}">${momMet ? '✓' : '○'} Positive Ideological Momentum (${esc(momentum != null ? `${momentum >= 0 ? '+' : ''}${number(momentum)}` : 'check in game')})</li>
              <li class="${founded ? 'met' : ''}">${founded ? '✓' : '○'} ${esc(isGestaltView ? 'Active Gestalt Instinct / Directive' : `Active Fanatic ${eth.label} ${eth.term}`)}</li>
            </ul>
            <p>8 Ethic-mapped Ideological Paragons become recruitable once your Galactic Hall and positive Momentum are active.</p>
          </div>
          <div class="ideology-check-card">
            <span class="eyebrow">SOFT-POWER VICTORY</span>
            <h3>Force of Will Perk</h3>
            <ul class="ideology-check-list">
              <li class="${founded ? 'met' : ''}">${founded ? '✓' : '○'} Active Ideology founded</li>
              <li class="${perksCount >= 3 ? 'met' : ''}">${perksCount >= 3 ? '✓' : '○'} 3 prior Ascension Perks (${number(perksCount)} / 3)</li>
              <li class="${guide.has_force_of_will ? 'met' : ''}">${guide.has_force_of_will ? '✓ Force of Will selected' : '○ 1,000 Strength → Galactic Mandate (Tenet IV)'}</li>
            </ul>
            <p>${esc(eth.fow_note || '')}</p>
          </div>
        </div>
      </section>
    `;

    root.querySelectorAll('[data-sim-ethic]').forEach(btn => btn.addEventListener('click', () => {
      const next = btn.dataset.simEthic;
      if (ethById.has(next)) {
        simEthic = next;
        equippedChambers = [...(ethById.get(next)?.recommended_chambers || [])];
        renderIdeology(snapshot);
      }
    }));
    root.querySelectorAll('[data-hall-place]').forEach(btn => btn.addEventListener('click', () => {
      placementMode = btn.dataset.hallPlace === 'border' ? 'border' : 'colony';
      renderIdeology(snapshot);
    }));
    root.querySelectorAll('[data-hall-chamber]').forEach(btn => btn.addEventListener('click', () => {
      if (btn.disabled) return;
      const cid = btn.dataset.hallChamber;
      if (!chById.has(cid)) return;
      if (equippedChambers.includes(cid)) {
        if (equippedChambers.length > 1) equippedChambers = equippedChambers.filter(x => x !== cid);
      } else {
        if (equippedChambers.length >= 3) equippedChambers.shift();
        equippedChambers.push(cid);
      }
      renderIdeology(snapshot);
    }));
  }

  if (typeof window !== 'undefined') window.renderIdeology = renderIdeology;
  if (typeof globalThis !== 'undefined') globalThis.renderIdeology = renderIdeology;
})();
