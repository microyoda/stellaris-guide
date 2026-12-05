const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
let state = null;
let token = '';
let activeView = 'main';
let trendMetric = 'military';
let galaxyMetric = 'military';
let watchlistItems = [];
let watchlistIndex = 0;
let watchlistTimer = null;
let selectedPlanet = null;
let selectedEmpire = null;
let empireCategory = 'military';
let selectedShip = null;
let techRouteWindow = null;
let flagStamp = '';
let lastRenderKey = '';
let questionHistory = {recent:[], frequent:[]};
let attachedImage = null;
let cropOrigin = null;
let cropBox = null;
const defaultChatHint = 'Tab completes a command · Enter sends';
function campaignPinId(snapshot) {
  const id = snapshot?.campaign?.id;
  return typeof id === 'string' && /^[a-f0-9]{16}$/.test(id) ? id : null;
}

function pinnedGoal(snapshot, value = state?.pin) {
  const id = campaignPinId(snapshot);
  return id && value?.campaign_id === id && typeof value.key === 'string' && value.key.length <= 100 &&
    typeof value.title === 'string' && value.title.length <= 160 ? value : null;
}

function goalDisplay(snapshot, advice, savedPin = state?.pin) {
  if (!snapshot) return {goals:[], pin:null, matchedPin:null, dormant:false};
  const pin = pinnedGoal(snapshot, savedPin);
  const catalog = advice?.goal_catalog || advice?.goals || [];
  const matchedPin = pin && catalog.find(goal => goal.key === pin.key);
  const goals = matchedPin ? [matchedPin, ...(advice?.goals || []).filter(goal => goal.key !== pin.key)].slice(0, 5) : (advice?.goals || []);
  return {goals, pin, matchedPin, dormant:Boolean(pin && !matchedPin)};
}

function criticalResources(snapshot) {
  return Object.entries(snapshot?.resource_runway || {}).filter(([, cover]) => cover.urgency === 'urgent');
}

const viewCopy = {
  main: ['Your command center', 'Clear priorities from your latest autosave.'],
  planets: ['Your colonies', 'See which colony needs attention and what to consider building.'],
  ideology: ['Ideology & Willpower', 'Build your Ethic doctrine, draft Tenets, configure Galactic Hall Chambers, and track Force of Will.'],
  empires: ['Known empires', 'Compare your position and what your intelligence actually reveals.'],
  tech: ['Your research path', 'Compare visible choices with the bottleneck in your empire.'],
  ships: ['Your fleet', 'See your saved fleets, compare designs, and plan the next build.'],
  codex: ['Stellaris Wiki & Concept Graph', 'Explore all 13 official Stellaris Wiki concept categories and see how game systems connect.']
};
const quickQuestions = {
  main: ["What's my economy looking like?", 'Am I on track for this year?', 'Who should I be worried about?', 'Should I attack the fallen empire?'],
  planets: ['Which colony needs attention first?', 'Luxury residence or gene clinic?', 'Best tech for pop growth?', 'Do I have an amenities problem?'],
  ideology: ['How do Ideologies and Galactic Halls work?', 'How do I unlock Absolute Ethics?', 'What drives Ideological Reach and Momentum?', 'How does Force of Will work?'],
  empires: ['Who should I be worried about?', 'Which excavations give good relics?', 'Why is my vassal loyalty dropping?', 'How does my fleet compare?'],
  tech: ['What technology should I choose next?', 'Best tech for pop growth?', 'What Traditions and Perks should I pick?', 'Which branch needs attention?'],
  ships: ['Where should I build border defenses?', 'What armor or shield configuration should I build on my ships?', 'How to increase naval capacity?', 'What ships should I build now?'],
  codex: ['What is xenophobia?', 'What is the Shroud?', 'What are Holdings?', 'What is the L-Cluster?']
};

function dynamicQuickQuestions(snapshot, advice, view) {
  const items = [];
  const seen = new Set();
  const push = (text, urgent = false) => {
    const key = String(text || '').trim().toLowerCase();
    if (!key || seen.has(key)) return;
    seen.add(key);
    items.push({text, urgent});
  };
  if (snapshot) {
    const player = snapshot.player || {};
    const profile = player.profile || {};
    const net = player.net || {};
    const netKnown = player.net_known || {};
    const planets = snapshot.planets || [];
    const contacts = snapshot.contacts || [];
    const bench = advice?.benchmark || {};
    const year = Number(bench.year || String(snapshot.date || '').split('.')[0] || 0);

    // 1. Contacted active crisis (spoiler-safe: only from visible contacts).
    for (const crisis of (bench.contacted_crises || []).slice(0, 1)) {
      if (crisis?.label) push(`How to counter ${crisis.label}?`, true);
    }

    // 2. Revolt risk or urgent unstable colony.
    const unstable = planets
      .filter(p => p && p.name && typeof p.stability === 'number' && Number.isFinite(p.stability) && p.stability < 40)
      .sort((a, b) => a.stability - b.stability);
    if (unstable.length) {
      const worst = unstable[0];
      if (worst.stability < 25) push(`How do I stop ${worst.name} revolt?`, true);
      else if (view === 'main' || view === 'planets') push(`How do I fix stability on ${worst.name}?`, true);
    }

    // 3. Largest tracked resource deficit.
    const deficits = ['consumer_goods', 'trade', 'energy', 'minerals', 'alloys', 'food']
      .filter(k => typeof net[k] === 'number' && Number.isFinite(net[k]) && netKnown[k] !== false && net[k] < 0)
      .sort((a, b) => net[a] - net[b]);
    if (deficits.length && (view === 'main' || view === 'planets' || view === 'ships')) {
      const resLabel = deficits[0].replaceAll('_', ' ');
      push(`How to increase ${resLabel}?`, true);
    }

    // 4. Starbase overcap.
    if (typeof player.starbase_used === 'number' && typeof player.starbase_capacity === 'number' &&
        player.starbase_capacity > 0 && player.starbase_used > player.starbase_capacity) {
      push('How to increase starbase capacity?', true);
    }

    // 5. Active war against the player.
    const atWar = contacts.some(c => c && (c.wars || []).some(w => w && w.against_player));
    if (atWar && (view === 'main' || view === 'ships' || view === 'empires')) {
      push('What armor or shield configuration should I build on my ships?', true);
    }

    // 6. Tab-specific live cues.
    if (view === 'tech') {
      const research = player.research || {};
      const branches = ['physics', 'society', 'engineering'].filter(b => typeof research[b] === 'number');
      if (branches.length) {
        const weakest = branches.sort((a, b) => research[a] - research[b])[0];
        push(`How is my ${weakest} research?`, false);
      }
      if (year >= 2280) push('What are the Dangerous Technology risks?', false);
    }

    // 7. Year & DLC milestones.
    if (view === 'main') {
      if (year >= 2400) push('How to prepare for the endgame crisis?', false);
      else if (year >= 2300) push('How to prepare for a midgame crisis?', false);
      if (profile.is_nomad) push('How do Nomad Arkships and Waylines work?', false);
      const versionStr = String(snapshot.campaign?.save_version || snapshot.version || '');
      const dlcs = snapshot.campaign?.dlc_summary?.active_ids || [];
      if (/4\.6\./.test(versionStr) && dlcs.includes('willpower')) {
        push('How do Ideologies and Galactic Halls work?', false);
      }
    }
  }
  for (const fallback of (quickQuestions[view] || quickQuestions.main)) {
    push(fallback, false);
  }
  return items.slice(0, 5);
}

function number(value) { return Number(value || 0).toLocaleString(undefined, {maximumFractionDigits: 1}); }
function signed(value) { const n = Number(value || 0); return `${n >= 0 ? '+' : ''}${number(n)}`; }
function valueClass(value) { return Number(value || 0) < 0 ? 'negative' : 'positive'; }
function providerName(value) { return ({off:'Built-in guide', ollama:'Ollama', lmstudio:'LM Studio', openrouter:'OpenRouter'})[value] || 'Built-in guide'; }

async function post(path, body = {}) {
  if (window.STELLARIS_API?.post) return await window.STELLARIS_API.post(path, body);
  const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json','X-Guide-Token':token}, body:JSON.stringify(body)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'The request failed');
  return result;
}

function showNotice(message, kind = '') {
  $('notice').hidden = !message;
  $('notice').textContent = message || '';
  $('notice').className = `notice ${kind}`;
}

function setText(id, value) { $(id).textContent = value; }

function renderIndicators(snapshot) {
  const p = snapshot.player;
  const energy = p.net.energy || 0, alloys = p.net.alloys || 0;
  setText('metric-energy', signed(energy)); $('metric-energy').className = valueClass(energy);
  setText('stock-energy', `stock ${number(p.stock.energy)}`);
  setText('metric-alloys', signed(alloys)); $('metric-alloys').className = valueClass(alloys);
  setText('stock-alloys', `stock ${number(p.stock.alloys)}`);
  setText('metric-fleet', number(p.military));
  setText('metric-naval', `naval use ${number(p.naval_used)}`);
  setText('metric-colonies', number(p.colonies));
  setText('metric-size', `empire size ${number(p.empire_size)}`);
}

function renderHealth(snapshot) {
  const p = snapshot.player || {};
  const coreResources = ['energy','minerals','food','consumer_goods','alloys'];
  const deficits = coreResources.filter(key => Number(p.net?.[key] || 0) < 0 && p.net_known?.[key] !== false);
  const unavailable = coreResources.filter(key => snapshot.resource_runway?.[key]?.status === 'unknown' || p.net_known?.[key] === false || p.net?.[key] === undefined);
  const science = ['physics','society','engineering'].reduce((sum,key) => sum + Number(p.research?.[key] || 0), 0);
  const economyPreview = deficits.length ? `${deficits.length} deficit${deficits.length === 1 ? '' : 's'}: ${deficits.map(key => key.replaceAll('_',' ')).join(', ')}` : unavailable.length ? 'Resource data incomplete' : 'No monthly deficit recorded';
  setText('health-preview', `${economyPreview}${unavailable.length ? ` · ${unavailable.length} unknown` : ''} · Science ${number(science)}/mo · Starbases ${p.starbase_capacity ? `${number(p.starbase_used)}/${number(p.starbase_capacity)}` : 'unknown'} · Expand`);
  const resource = (key, label, icon) => {
    if (p.net?.[key] === undefined && p.stock?.[key] === undefined && !snapshot.resource_runway?.[key]) return '';
    const cover = snapshot.resource_runway?.[key];
    const net = cover ? cover.net : p.net?.[key];
    const tone = cover?.urgency === 'urgent' ? 'urgent' : cover?.urgency === 'watch' ? 'watch' : cover?.status === 'unknown' ? 'unknown' : 'healthy';
    const runway = cover?.status === 'depleting' ? `About ${number(cover.months)} months cover · ${esc(cover.date || 'save date unknown')}`
      : cover?.status === 'no_depletion' ? 'No depletion at saved rate'
      : 'Runway unknown';
    const stock = cover ? cover.stock : p.stock?.[key];
    return `<div class="health-item ${tone}"><span>${icon} ${label}</span><strong>${net == null ? 'Unknown' : `${signed(net)}/mo`}</strong><small>Stock ${stock == null ? 'unknown' : number(stock)} · ${runway}</small></div>`;
  };
  const research = ['physics','society','engineering'].map(key =>
    `<div class="health-item"><span>${esc(key[0].toUpperCase()+key.slice(1))}</span><strong>${p.research?.[key] === undefined ? 'Unknown' : `${number(p.research[key])}/mo`}</strong></div>`).join('');
  const starbase = p.starbase_capacity ? `${number(p.starbase_used)} / ${number(p.starbase_capacity)}` : 'Unknown';
  const dlcSummary = snapshot.campaign?.dlc_summary;
  const dlcItems = dlcSummary?.display || [];
  const dlcPills = dlcItems.length
    ? dlcItems.map(item => `<span class="health-dlc-pill" title="${esc((item.source === 'base_game' ? 'Base game (4.5+): ' : 'Active in save: ') + (item.impact || ''))}">${esc(item.name)}</span>`).join('')
    : `<span class="health-dlc-pill">${dlcSummary?.known ? 'Base game only' : 'DLC list not recorded'}</span>`;
  const dlcImpactHtml = dlcItems.length
    ? `<details class="health-dlc-details"><summary>Active DLCs: ${dlcItems.length} detected · click for gameplay impact</summary><div class="health-dlc-impact-list">${dlcItems.map(item => `<div class="health-dlc-impact-row"><strong>${esc(item.name)}</strong><small>${esc(item.source === 'base_game' ? 'Included in 4.5+ base game' : 'Recorded in save')}</small>${item.impact ? `<p>${esc(item.impact)}</p>` : ''}</div>`).join('')}</div></details>`
    : '';
  const profile = p.profile || {};
  const styleLabel = profile.is_machine ? 'Machine Intelligence'
    : profile.is_hive ? 'Hive Mind'
    : profile.is_gestalt ? 'Gestalt'
    : profile.profile_confidence === 'unknown' ? 'Profile unverified'
    : profile.authority ? profile.authority.replace(/^auth_/, '').replaceAll('_', ' ') : 'Individualist';
  const profileBits = [
    styleLabel,
    profile.is_nomad ? 'Nomadic' : 'Settled',
    profile.species_class && ['MACHINE', 'LITHOID'].includes(profile.species_class) && !profile.is_machine ? `${profile.species_class.toLowerCase()} species` : null,
    profile.shipset_kind && profile.shipset_kind !== 'mechanical' ? `${profile.shipset_kind} ships` : null,
    profile.ideology_active ? 'Ideology active' : null,
  ].filter(Boolean);
  $('health-groups').innerHTML = `
    <div class="health-group"><h3>Economy</h3><div class="health-items">${resource('energy','Energy','⚡')}${resource('minerals','Minerals','◆')}${resource('food','Food','◉')}${resource('consumer_goods','Consumer goods','▣')}${resource('alloys','Alloys','⬡')}${resource('trade','Trade','⇄')}</div></div>
    <div class="health-group"><h3>Progress</h3><div class="health-items">${research}${resource('unity','Unity','✦')}</div></div>
    <div class="health-group"><h3>Capacity &amp; DLCs</h3><div class="health-items"><div class="health-item"><span>Empire size</span><strong>${number(p.empire_size)}</strong></div><div class="health-item"><span>Naval use / limit</span><strong>${number(p.naval_used)} / ${p.naval_capacity == null ? 'unknown' : number(p.naval_capacity)}</strong></div><div class="health-item ${p.starbase_capacity && p.starbase_used > p.starbase_capacity ? 'urgent' : ''}"><span>Starbases</span><strong>${starbase}</strong></div>${profileBits.length ? `<div class="health-item"><span>Empire profile</span><strong>${esc(profileBits.join(' · '))}</strong></div>` : ''}</div><div class="health-dlc-pills">${dlcPills}</div>${dlcImpactHtml}</div>`;
  $('spoiler-banner').hidden = !state?.config?.spoilers_active;
}

function formatRuleMeta(item) {
  if (!item) return '';
  const bits = [];
  const elig = item.eligibility;
  if (elig && elig.status) {
    const costText = Object.entries(elig.cost || {}).map(([k, v]) => `${number(v)} ${k.replaceAll('_', ' ')}`).join(', ');
    const badgeText = elig.status === 'ready'
      ? `Ready${costText ? ` · ${costText}` : ''}${elig.mod_caveat ? ' · verify mods' : ''}`
      : elig.status === 'insufficient_resources'
      ? `Short stock${costText ? ` (${costText})` : ''}`
      : elig.status === 'blocked_tech'
      ? 'Tech required'
      : elig.status === 'blocked_dlc'
      ? 'DLC required'
      : 'Verify in game';
    const srcLabel = elig.source === 'local_install' ? 'Local files' : elig.source === 'bundled_baseline' ? 'Baseline' : '';
    bits.push(`<span class="rule-badge status-${esc(elig.status)}" title="${esc(elig.reason || '')}">${esc(badgeText)}${srcLabel ? ` · ${esc(srcLabel)}` : ''}</span>`);
  }
  if (item.hotkey) bits.push(`<span class="hotkey-pill">${esc(item.hotkey)}</span>`);
  const pathHtml = item.ui_path ? `<div class="ui-path-line"><strong>In-game:</strong> ${esc(item.ui_path)}</div>` : '';
  const techBtn = item.tech_route_target
    ? `<button type="button" class="inline-tech-btn" data-tech-route="${esc(item.tech_route_target)}">Open required Tech Route ↗</button>`
    : '';
  return (bits.length || pathHtml || techBtn)
    ? `<div class="rule-meta">${bits.length ? `<div class="rule-badges">${bits.join('')}</div>` : ''}${pathHtml}${techBtn}</div>`
    : '';
}

function renderMain(snapshot, advice) {
  const ecoMode = advice?.economy_mode?.label;
  setText('plan-window', ecoMode ? `${advice?.window || 'Next 5–10 years'} · ${ecoMode}` : (advice?.window || 'Next 5–10 years'));
  const {goals, pin, matchedPin, dormant} = goalDisplay(snapshot, advice);
  const risk = criticalResources(snapshot);
  $('critical-risk').hidden = !risk.length;
  $('critical-risk').textContent = risk.length ? `Resource stock risk: ${risk.map(([key, cover]) => `${key.replaceAll('_',' ')} about ${number(cover.months)} months cover`).join('; ')} at the saved rate. Check the current in-game balance.` : '';
  $('pin-notice').hidden = !dormant;
  $('pin-notice').innerHTML = dormant ? `Pinned goal “${esc(pin.title)}” is unavailable in the latest save. The current suggestion stays first. <button type="button" id="clear-dormant-pin">Clear pin</button>` : '';
  const expandedDetails = new Set([...document.querySelectorAll('#goals details[open][data-detail-key]')].map(item => item.dataset.detailKey));
  $('goals').innerHTML = goals.length ? goals.map((goal, index) => {
    const progress = goal.progress || {};
    const percent = Math.max(0, Math.min(100, Number(progress.percent || 0)));
    const steps = goal.steps || [];
    const pbKey = `pb:${goal.key}`;
    const actKey = `act:${goal.key}`;
    const moreKey = `more:${goal.key}`;
    const graphPill = goal.codex_concept ? `<button type="button" class="goal-graph-btn" data-codex-jump="${esc(goal.codex_concept)}" title="Explore this mechanic in the Codex Graph">Graph ↗</button>` : '';
    return `<div class="goal ${index === 0 ? 'lead-goal' : 'support-goal'}"><span class="number">${index + 1}</span><div class="goal-body">
      ${index === 0 ? `<span class="eyebrow">${pin && pin.key === goal.key ? 'PINNED CAMPAIGN FOCUS' : 'SUGGESTED FOCUS'}</span>` : ''}
      <div class="goal-heading"><strong>${esc(goal.title)}</strong><div class="goal-heading-actions">${graphPill}${campaignPinId(snapshot) ? `<button type="button" class="goal-pin" data-pin-goal="${esc(goal.key)}" aria-pressed="${Boolean(pin && pin.key === goal.key)}">${pin && pin.key === goal.key ? 'Pinned' : 'Pin goal'}</button>` : ''}</div></div><p>${esc(goal.detail)}</p><small class="goal-priority">${esc(goal.rank_reason || '')}</small>
      ${goal.playbook ? `<details class="goal-playbook" data-detail-key="${esc(pbKey)}" ${expandedDetails.has(pbKey) ? 'open' : ''}><summary>Strategy playbook · ${esc(goal.playbook.match === 'matched' ? 'Conditions match' : 'Check missing facts')} · Rules: ${esc(goal.playbook.rules_status)} · Strategy: ${esc(goal.playbook.strategy_status)}</summary><p>${esc(goal.playbook.rules_status === 'needs recheck' ? 'This playbook was checked for a different game version or checksum. Verify it against your current game before using it.' : goal.playbook.match === 'investigate' ? 'The save lacks a fact needed to confirm this playbook. Check the situation in game first.' : goal.playbook.title)}</p>${goal.playbook.rules_status === 'conditional' ? '<p>Rule details may vary with your game or mods. Confirm in game.</p>' : ''}${goal.playbook.strategy_status === 'untested' ? '<p>This strategy has not yet been validated as an effective build.</p>' : ''}${formatRuleMeta(goal.playbook)}<p>Trade-off: ${esc(goal.playbook.trade_off)}</p><p>Change course if: ${esc(goal.playbook.change_course_if)}</p><small>Checked against ${esc(goal.playbook.validated_release)} · ${esc(goal.playbook.id)} rev ${esc(goal.playbook.revision)}</small><small>Sources: ${(goal.playbook.sources || []).map(source => `${esc(source.kind)} (${esc(source.ref)})`).join('; ')}</small></details>` : ''}
      <div class="goal-progress"><span>Progress ${esc(progress.label || 'check next autosave')}</span><b>${percent}%</b></div>
      <div class="goal-progress-track"><i style="width:${percent}%"></i></div>
      ${steps.length ? `<details class="goal-actions" data-goal-key="${esc(goal.key)}" data-detail-key="${esc(actKey)}" ${expandedDetails.has(actKey) ? 'open' : ''}>
        <summary>How to achieve this <span>${steps.length} ${steps.length === 1 ? 'step' : 'steps'}</span></summary>
        <div class="goal-steps">
        ${steps.slice(0, 2).map((step, i) => { const stepKey = `step:${goal.key}:${i}`; return `<div class="goal-step"><b>${i+1}</b><div><strong>${esc(step.action)}</strong>${formatRuleMeta(step)}<details data-detail-key="${esc(stepKey)}" ${expandedDetails.has(stepKey) ? 'open' : ''}><summary>Why and what to check</summary><small>${esc(step.reason)}</small><em>Check: ${esc(step.check)}</em></details></div></div>`; }).join('')}
        ${steps.length > 2 ? `<details data-detail-key="${esc(moreKey)}" ${expandedDetails.has(moreKey) ? 'open' : ''}><summary>Show ${steps.length - 2} more step(s)</summary>${steps.slice(2).map(step => `<p>${esc(step.action)} ${esc(step.check)}</p>${formatRuleMeta(step)}`).join('')}</details>` : ''}
        </div></details>` : ''}
      <div class="card-feedback-row" data-card-key="${esc(goal.key)}" data-playbook-id="${esc(goal.playbook?.id || '')}" data-playbook-rev="${esc(goal.playbook?.revision || '')}">
        <span>Did this fit your game?</span>
        <button type="button" class="card-fb-btn" data-card-rating="useful" data-card-reason="helpful">Helpful</button>
        <button type="button" class="card-fb-btn" data-card-rating="not_useful" data-card-reason="not_clickable">Not clickable</button>
        <button type="button" class="card-fb-btn" data-card-rating="not_useful" data-card-reason="wrong_for_profile">Wrong for empire</button>
        <small class="card-fb-status" aria-live="polite"></small>
      </div></div><time>BY ${esc(goal.due)}</time></div>`;
  }).join('') : '<div class="empty">No plan is available from this save yet.</div>';
  watchlistItems = advice?.alerts || [];
  renderBenchmark(snapshot, advice);
  renderWatchlist();
  renderChart(state.history || []);
  renderEmpires(snapshot);
}

function renderBenchmark(snapshot, advice) {
  const card = $('campaign-benchmark');
  const body = $('benchmark-body');
  if (!card || !body) return;
  const bench = advice?.benchmark;
  if (!bench) { card.hidden = true; return; }
  card.hidden = false;
  const stageLabel = `STAGE ${bench.stage} OF 4 · ${String(bench.stage_name || '').toUpperCase()}`;
  const eyebrow = $('benchmark-stage-eyebrow');
  const title = $('benchmark-title');
  const preview = $('benchmark-preview');
  if (eyebrow) eyebrow.textContent = stageLabel;
  if (title) title.textContent = bench.before_first
    ? `Year ${bench.year} · Building toward Year ${bench.current_year}`
    : `Year ${bench.year || '—'} · Checkpoint Year ${bench.current_year}`;
  const metrics = bench.metrics || [];
  const onTrack = metrics.filter(m => m.status === 'on_track').length;
  const warnCount = (bench.checks || []).filter(c => !c.ok).length;
  if (preview) {
    const nextText = bench.next ? ` · Next: Year ${bench.next.year}` : '';
    const warnText = warnCount ? ` · ${warnCount} readiness warning(s)` : ' · Checks healthy';
    preview.textContent = `${onTrack}/${metrics.length} baseline ranges met${warnText}${nextText} · expand`;
  }
  const statusLabel = s => ({on_track: 'On track', building: 'Building', behind: 'Behind', unknown: 'Unknown'}[s] || s);
  const metricsHtml = metrics.map(m => {
    const val = typeof m.current === 'number' ? `${number(m.current)}${m.unit}` : 'Unknown';
    return `<div class="benchmark-metric status-${esc(m.status)}"><span>${esc(m.label)}</span><strong>${esc(val)}</strong><small>1× target: ${number(m.target_low)}–${number(m.target_high)}${esc(m.unit)} · ${esc(statusLabel(m.status))}</small></div>`;
  }).join('');
  const checksHtml = (bench.checks || []).map(c =>
    `<li class="${c.ok ? 'ok' : 'warn'}"><b>${c.ok ? '✓' : '!'}</b><span><strong>${esc(c.label)}:</strong> ${esc(c.detail)}</span></li>`
  ).join('');
  const nextHtml = bench.next
    ? `<div class="benchmark-next"><span class="eyebrow">NEXT MILESTONE · YEAR ${esc(bench.next.year)} (${esc(bench.next.stage_name)})</span><p>${esc(bench.next.focus)}</p></div>`
    : '';
  body.innerHTML = `<p class="benchmark-focus">${esc(bench.focus || '')}${bench.is_nomad ? ' (Nomads: focus on Arkship modules & Waylines rather than fixed colonies.)' : ''}</p>`
    + `<div class="benchmark-metrics">${metricsHtml}</div>`
    + `<ul class="benchmark-checks">${checksHtml}</ul>`
    + nextHtml
    + `<small class="benchmark-caveat">${esc(bench.caveat || '')}</small>`;
}

function renderWatchlist() {
  const ticker = $('watchlist-ticker');
  if (!watchlistItems.length) { ticker.hidden = true; return; }
  watchlistIndex %= watchlistItems.length;
  const item = watchlistItems[watchlistIndex];
  ticker.hidden = false;
  $('watchlist-position').textContent = `${watchlistIndex + 1}/${watchlistItems.length}`;
  $('watchlist-current').innerHTML = `<strong>${esc(item.title)}</strong><span>${esc(item.detail)}</span>`;
  $('watchlist-current').title = `${item.title}: ${item.detail}`;
}

function moveWatchlist(direction, manual = true) {
  if (!watchlistItems.length) return;
  watchlistIndex = (watchlistIndex + direction + watchlistItems.length) % watchlistItems.length;
  renderWatchlist();
  if (manual) scheduleWatchlistAdvance();
}

function scheduleWatchlistAdvance() {
  clearTimeout(watchlistTimer);
  watchlistTimer = setTimeout(() => {
    if (!document.hidden) moveWatchlist(1, false);
    scheduleWatchlistAdvance();
  }, 7000);
}

function renderChart(history) {
  const svg = $('trend-chart');
  const points = history.map(item => ({date:item.date, value:Number(item.player?.[trendMetric] || 0)}));
  if (!points.length) { svg.innerHTML = '<text x="20" y="80" class="chart-label">No history yet. More autosaves will build this chart.</text>'; return; }
  const width = 700, height = 260, left = 55, right = 20, top = 20, bottom = 38;
  const values = points.map(p => p.value); let min = Math.min(...values), max = Math.max(...values);
  if (min === max) { min -= Math.max(1, min * .05); max += Math.max(1, max * .05); }
  const x = i => left + i * ((width - left - right) / Math.max(points.length - 1, 1));
  const y = v => top + (max - v) * ((height - top - bottom) / (max - min));
  const coords = points.map((p,i) => `${x(i)},${y(p.value)}`).join(' ');
  const area = `${left},${height-bottom} ${coords} ${x(points.length-1)},${height-bottom}`;
  svg.innerHTML = `<defs><linearGradient id="trendGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#58ded7" stop-opacity=".27"/><stop offset="1" stop-color="#58ded7" stop-opacity="0"/></linearGradient></defs>` +
    [0,.5,1].map(step => { const gy=top+step*(height-top-bottom), val=max-step*(max-min); return `<line x1="${left}" y1="${gy}" x2="${width-right}" y2="${gy}" class="axis-line"/><text x="4" y="${gy+4}" class="chart-label">${number(val)}</text>`; }).join('') +
    `<polygon points="${area}" class="trend-area"/><polyline points="${coords}" class="trend-line"/>` +
    points.map((p,i) => `<circle cx="${x(i)}" cy="${y(p.value)}" r="4" class="trend-point"><title>${esc(p.date)}: ${number(p.value)}</title></circle>`).join('') +
    `<text x="${left}" y="${height-8}" class="chart-label">${esc(points[0].date)}</text><text text-anchor="end" x="${width-right}" y="${height-8}" class="chart-label">${esc(points.at(-1).date)}</text>`;
}

function renderEmpires(snapshot) {
  document.querySelectorAll('#galaxy-tabs button').forEach(button => {
    const active = button.dataset.galaxyMetric === galaxyMetric;
    button.classList.toggle('active', active);
    button.setAttribute('aria-selected', String(active));
  });
  const contacts = snapshot.contacts || [];
  const list = $('empires');
  const previousScroll = list.scrollTop;
  const previousMetric = list.dataset.metric;
  const previousKnown = list.dataset.complete;
  const previousCount = list.dataset.count;
  if (galaxyMetric === 'opinion') {
    $('galaxy-summary').textContent = 'Their opinion of you · most negative first';
    $('galaxy-note').textContent = 'Opinion describes a relationship. It is not a measure of military, economy, or technology strength.';
    const ordered = [...contacts].sort((a, b) => (a.opinion ?? Infinity) - (b.opinion ?? Infinity));
    const scale = Math.max(1, ...ordered.map(c => Math.abs(Number(c.opinion) || 0)));
    list.innerHTML = ordered.length ? ordered.map(c => {
      const known = typeof c.opinion === 'number' && Number.isFinite(c.opinion);
      const width = known ? Math.max(2, Math.abs(c.opinion) / scale * 100) : 0;
      return `<div class="galaxy-rank-row ${known && c.opinion < 0 ? 'opinion-negative' : 'opinion-positive'}"><span class="galaxy-name">${esc(c.name)}</span><span class="galaxy-value">${known ? `${signed(c.opinion)} opinion` : 'Unknown opinion'}</span><div class="galaxy-bar"><i style="width:${width}%"></i></div></div>`;
    }).join('') : '<div class="empty">No contacted empires are readable from this save.</div>';
    list.scrollTop = previousMetric === 'opinion' ? previousScroll : 0;
    Object.assign(list.dataset, {metric:'opinion', complete:'', count:String(contacts.length)});
    return;
  }
  const ownScore = snapshot.player?.[galaxyMetric];
  const entries = [{name:snapshot.empire, value:ownScore, you:true}, ...contacts.map(c => ({name:c.name, value:c[galaxyMetric], you:false}))];
  const known = value => typeof value === 'number' && Number.isFinite(value);
  const complete = entries.every(entry => known(entry.value));
  entries.sort((a,b) => (known(b.value) ? b.value : -Infinity) - (known(a.value) ? a.value : -Infinity) || (a.you ? -1 : b.you ? 1 : a.name.localeCompare(b.name)));
  const ownRank = complete ? 1 + entries.filter(entry => entry.value > ownScore).length : null;
  $('galaxy-summary').innerHTML = `Your empire: <strong>${esc(snapshot.empire)}</strong> · ${ownRank ? `Rank #${ownRank} of ${entries.length}` : 'Rank unavailable'} · ${known(ownScore) ? number(ownScore) : 'Unknown'}`;
  $('galaxy-note').textContent = complete ? 'Strength values recorded in the save; exact foreign figures may be hidden in game and need in-game verification.' : 'Exact rival strengths are unavailable at current intel. Enable spoilers in Settings to compare save-recorded values.';
  const max = Math.max(1, ...entries.filter(entry => known(entry.value)).map(entry => entry.value));
  list.innerHTML = entries.map(entry => {
    const value = known(entry.value) ? entry.value : null;
    const rank = complete ? `#${1 + entries.filter(other => other.value > value).length}` : '—';
    const ratio = entry.you ? 'baseline' : value == null || !known(ownScore) || ownScore <= 0 ? 'comparison unavailable' : `${(value / ownScore).toFixed(1)}× yours`;
    const width = value == null ? 0 : Math.max(2, Math.min(100, value / max * 100));
    return `<div class="galaxy-rank-row ${entry.you ? 'you' : ''}"><span class="galaxy-rank">${rank}</span><span class="galaxy-name">${entry.you ? 'YOU · ' : ''}${esc(entry.name)}</span><span class="galaxy-value">${value == null ? 'Unknown' : `${number(value)} · ${ratio}`}</span><div class="galaxy-bar"><i style="width:${width}%"></i></div></div>`;
  }).join('');
  const ownRow = list.querySelector('.galaxy-rank-row.you');
  const shouldCenter = previousMetric !== galaxyMetric || previousKnown !== String(complete) || previousCount !== String(contacts.length);
  if (shouldCenter && ownRow) list.scrollTop = Math.max(0, ownRow.offsetTop - list.offsetTop - list.clientHeight / 2);
  else list.scrollTop = previousScroll;
  Object.assign(list.dataset, {metric:galaxyMetric, complete:String(complete), count:String(contacts.length)});
}

function empireKindLabel(kind) { return kind === 'default' ? 'Regular empire' : (kind || 'Empire').replaceAll('_', ' '); }
function renderEmpiresView(snapshot) {
  const contacts = [...(snapshot.contacts || [])];
  const metric = ['military','economy','technology'].includes(empireCategory) ? empireCategory : null;
  if (metric) contacts.sort((a,b) => (b[metric] ?? -1) - (a[metric] ?? -1));
  else if (empireCategory === 'diplomacy') contacts.sort((a,b) => (a.opinion ?? 999) - (b.opinion ?? 999));
  else contacts.sort((a,b) => (b.intel ?? -1) - (a.intel ?? -1));
  if (!contacts.some(c => c.id === selectedEmpire)) selectedEmpire = contacts[0]?.id ?? null;
  document.querySelectorAll('#empire-category-tabs button').forEach(button => {
    button.classList.toggle('active', button.dataset.category === empireCategory);
    button.setAttribute('aria-selected', button.dataset.category === empireCategory ? 'true' : 'false');
  });
  const knownValues = metric && contacts.every(c => c[metric] !== undefined);
  const ownRank = knownValues ? 1 + contacts.filter(c => c[metric] > snapshot.player[metric]).length : null;
  const ownValue = metric ? number(snapshot.player[metric]) : empireCategory === 'intel' ? 'Your perspective' : 'Your empire';
  $('empire-list').innerHTML = `<div class="select-item own-empire pinned-empire"><header><strong>${esc(snapshot.empire)} · You</strong><span>${ownRank ? `#${ownRank}` : 'Reference'}</span></header><p>${ownValue}</p></div>` +
    (contacts.length ? contacts.map(c => `<button class="select-item ${selectedEmpire === c.id ? 'selected' : ''}" data-empire="${c.id}"><header><strong>${esc(c.name)}</strong><span>${metric ? (c[metric] === undefined ? 'Unknown' : number(c[metric])) : empireCategory === 'intel' ? (c.intel == null ? 'Unknown intel' : `${number(c.intel)} intel`) : (c.opinion == null ? 'Unknown opinion' : signed(c.opinion))}</span></header><p>${esc(empireKindLabel(c.kind))}${c.spy_network ? ' · Your spy network' : ''}</p></button>`).join('') : '<div class="empty">No contacted empires in this save.</div>');
  document.querySelectorAll('[data-empire]').forEach(button => button.onclick = () => { selectedEmpire = Number(button.dataset.empire); renderEmpiresView(snapshot); });
  const empire = contacts.find(c => c.id === selectedEmpire);
  if (!empire) { $('empire-detail').innerHTML = '<div class="empty">Choose a contacted empire.</div>'; return; }
  const visible = key => empire[key] === undefined ? 'Unknown at current intel' : number(empire[key]);
  const ratio = key => empire[key] === undefined || !snapshot.player[key] ? '' : ` · ${(empire[key] / snapshot.player[key]).toFixed(1)}× yours`;
  let categoryHtml = '';
  if (metric) {
    categoryHtml = `<div class="comparison"><span>${esc(empireCategory)} strength</span><strong>${visible(metric)}${ratio(metric)}</strong><small>${empire[metric] === undefined ? 'Exact foreign power is hidden in normal mode. Check in-game Contacts and intel.' : 'From save · hidden in game · spoilers enabled'}</small></div>`;
    if (empireCategory === 'military' && empire.wars?.length) categoryHtml += `<div class="job-advice"><h3>Wars</h3>${empire.wars.map(war => `<p>${war.against_player ? 'At war with you' : 'Recorded war · spoiler'} · ${esc(war.side)} side · war exhaustion ${war.exhaustion == null ? 'unknown' : `${number(war.exhaustion)}%`}</p>`).join('')}<small>Exhaustion belongs to a war side, not an empire's overall strength.</small></div>`;
    if (empireCategory === 'economy' && empire.hidden) categoryHtml += `<details class="spoiler-details"><summary>Hidden stockpiles and monthly balances</summary>${Object.entries(empire.hidden.stock || {}).filter(([key]) => ['energy','minerals','food','consumer_goods','alloys'].includes(key)).map(([key,value]) => `<p>${esc(key.replaceAll('_',' '))}: ${number(value)} stock · ${signed(empire.hidden.net?.[key])}/mo</p>`).join('') || '<p>Not recorded in this save.</p>'}<small>From save · hidden in game</small></details>`;
  } else if (empireCategory === 'diplomacy') {
    const persKey = String(empire.personality || '').toLowerCase();
    const persLabel = persKey ? persKey.replaceAll('_', ' ').replace(/\b\w/g, c => c.toUpperCase()) : 'Unknown at current intel';
    const persHint = persKey === 'fanatical_befrienders'
      ? ' Warning: Fanatical Befrienders have +100 base opinion yet 2× Aggressiveness and 1.5× Bravery (willing to attack Superior empires).'
      : ['fanatic_purifiers', 'devouring_swarm', 'exterminators', 'metalhead'].includes(persKey)
      ? ' Warning: Total-war / extreme-aggression AI personality; friendly diplomacy is restricted or unreliable.'
      : ['hegemonic_imperialists', 'democratic_crusaders', 'slaving_despots', 'honorbound_warriors'].includes(persKey)
      ? ' Note: Expansionist / aggressive AI personality; check borders and defensive pacts even if opinion is neutral.'
      : '';
    categoryHtml = `<div class="detail-stats"><div><span>Opinion of you</span><strong>${empire.opinion == null ? 'Unknown' : signed(empire.opinion)}</strong></div><div><span>AI personality</span><strong>${esc(persLabel)}</strong></div><div><span>Known stance</span><strong>${empire.relation?.hostile ? 'Hostile' : 'Not verified'}</strong></div><div><span>Embassy</span><strong>${empire.relation?.embassy ? 'Yes' : 'No record'}</strong></div></div><p class="detail-note">Subject ties, claims, treaties and diplomatic weight need validated save fields. Opinion alone does not predict war.${esc(persHint)}</p>`;
  } else {
    categoryHtml = `<div class="detail-stats"><div><span>Intel</span><strong>${empire.intel == null ? 'Unknown' : number(empire.intel)}</strong></div><div><span>Your spy network</span><strong>${empire.spy_network ? 'Recorded' : 'No record'}</strong></div></div><p class="detail-note">Unknown figures are not zero. Further espionage details will appear after their save fields have been verified.</p>`;
  }
  $('empire-detail').innerHTML = `<div class="detail-hero"><div><span class="eyebrow">CONTACTED EMPIRE</span><h2>${esc(empire.name)}</h2><p>${esc(empireKindLabel(empire.kind))} · Intel ${empire.intel == null ? 'unknown' : number(empire.intel)}</p></div></div>${categoryHtml}`;
}

let colonyFilter = 'all';
let colonySearch = '';
let colonySort = 'priority';
let colonyView = 'split';
let colonyCampaignKey = '';
const COLONY_VERDICT_RANK = { fix_now: 0, rebalance: 1, build_for_empire: 2, keep_as_is: 3 };
const COLONY_VERDICT_LABELS = {
  fix_now: 'Attention Needed',
  rebalance: 'Optimize Job/Role',
  build_for_empire: 'Contribute to Empire',
  keep_as_is: 'Stable',
};

function colonyVerdictOf(planet) {
  const rec = planet?.recommendation || {};
  if (rec.verdict && Object.prototype.hasOwnProperty.call(COLONY_VERDICT_LABELS, rec.verdict)) return rec.verdict;
  if (rec.level === 'urgent') return 'fix_now';
  if (rec.level === 'watch') return 'rebalance';
  if (rec.level === 'growth') return 'build_for_empire';
  return 'keep_as_is';
}

function renderColonyContextStrip(snapshot, planets, isNomad) {
  const strip = $('colony-context-strip');
  if (!strip) return;
  const player = snapshot.player || {};
  const net = player.net || {};
  const netKnown = player.net_known || null;
  const profile = player.profile || {};
  const usesFood = profile.uses_food != null ? Boolean(profile.uses_food) : !profile.is_machine;
  const usesCg = profile.uses_consumer_goods != null ? Boolean(profile.uses_consumer_goods) : !profile.is_gestalt;
  const needs = [];
  if (isNomad && !planets.length) {
    needs.push(`<span class="mini-pill good">Nomad Fleet Focus Active</span>`);
  } else {
    const checks = [
      ['food', 'Food', 0, usesFood],
      ['energy', 'Energy', 0, true],
      ['minerals', 'Minerals', 0, true],
      ['consumer_goods', 'CG', 0, usesCg],
      ['exotic_gases', 'Exotic Gases', 0, true],
      ['volatile_motes', 'Volatile Motes', 0, true],
      ['rare_crystals', 'Rare Crystals', 0, true],
      ['trade', 'Trade', 15, true],
      ['alloys', 'Alloys', 25, true],
    ];
    for (const [key, label, minVal, enabled] of checks) {
      if (!enabled || typeof net[key] !== 'number') continue;
      if (netKnown && !netKnown[key]) continue;
      if (net[key] < 0) needs.push(`<span class="mini-pill urgent">${esc(label)} ${signed(net[key])}/mo</span>`);
      else if (net[key] < minVal) needs.push(`<span class="mini-pill watch">${esc(label)} ${signed(net[key])}/mo</span>`);
    }
    if (!usesFood) needs.push(`<span class="mini-pill">Food skipped</span>`);
    if (!needs.length) needs.push(`<span class="mini-pill good">Core balances healthy</span>`);
  }
  const factions = snapshot.factions || [];
  const ethics = (profile.ethics || []).map(e => e.replace(/^ethic_/, '').replaceAll('_', ' '));
  let politicsLabel = 'Factions';
  const politicsPills = [];
  if (profile.is_gestalt) {
    politicsLabel = 'Gestalt';
    politicsPills.push(`<span class="mini-pill good">${esc(profile.is_machine ? 'Machine Intelligence' : profile.is_hive ? 'Hive Mind' : 'Gestalt')} · No Political Factions</span>`);
  } else {
    if (profile.ideology_active) {
      politicsLabel = 'Ideology & Factions';
      politicsPills.push(`<span class="mini-pill violet">Willpower 4.6 Ideology Active</span>`);
    }
    if (factions.length) {
      for (const f of factions.slice(0, 3)) {
        const app = typeof f.approval === 'number' ? `${number(f.approval)}%` : 'approval unknown';
        const tone = typeof f.approval === 'number' && f.approval < 50 ? 'watch' : 'good';
        politicsPills.push(`<span class="mini-pill ${tone}" title="Political faction affects colony stability">${esc(f.name)} ${esc(app)}</span>`);
      }
    } else if (ethics.length) {
      politicsLabel = profile.ideology_active ? 'Ideology & Ethics' : 'Ethics';
      politicsPills.push(`<span class="mini-pill">${esc(ethics.join(' · '))}</span>`);
    }
  }
  const toggleHtml = !(isNomad && !planets.length) && planets.length
    ? `<div class="segmented colony-view-toggle" role="group" aria-label="Colony layout"><button type="button" data-colony-view="split" class="${colonyView === 'split' ? 'active' : ''}">Split</button><button type="button" data-colony-view="matrix" class="${colonyView === 'matrix' ? 'active' : ''}">Table (${planets.length})</button></div>`
    : '';
  strip.hidden = false;
  strip.innerHTML = `<div class="context-group"><span class="context-label">Empire needs</span>${needs.slice(0, 5).join('')}</div>`
    + `<div class="context-group">${politicsPills.length ? `<span class="context-label">${esc(politicsLabel)}</span>${politicsPills.join('')}` : ''}${toggleHtml}</div>`;
  strip.querySelectorAll('[data-colony-view]').forEach(btn => btn.addEventListener('click', () => {
    colonyView = btn.dataset.colonyView;
    renderPlanets(snapshot);
  }));
}

function renderPlanets(snapshot) {
  const planets = snapshot.planets || [];
  const profile = snapshot.player?.profile || {};
  const isNomad = Boolean(profile.is_nomad);
  const isGestalt = Boolean(profile.is_gestalt);
  const crimeLabel = isGestalt ? 'Deviancy' : 'Crime';
  const attentionCount = planets.filter(p => ['fix_now', 'rebalance'].includes(colonyVerdictOf(p))).length;
  setText('planet-count', isNomad && !planets.length ? 'Nomad fleet focus' : `${planets.length} colonies`);
  setText('planet-badge', attentionCount ? String(attentionCount) : '');
  renderColonyContextStrip(snapshot, planets, isNomad);
  const splitWrap = $('planets-split-wrap');
  const matrixPanel = $('planet-matrix-panel');
  const controlsWrap = $('planet-controls');

  if (isNomad && !planets.length) {
    if (splitWrap) splitWrap.hidden = false;
    if (matrixPanel) matrixPanel.hidden = true;
    if (controlsWrap) controlsWrap.hidden = true;
    const designs = (snapshot.ship_builds?.designs || []).filter(d => String(d.size_key || '').includes('arkship'));
    const policies = (snapshot.ship_builds?.policy_details || []).filter(p => String(p.key || '').startsWith('arkship_') || String(p.key || '').startsWith('waystation_'));
    $('planet-list').innerHTML = `<div class="empty"><strong>Nomadic empire · No fixed colonies</strong><p>Nomads operate from mobile Arkships, Waystations, and Waylines rather than settled planets.</p></div>`;
    $('planet-detail').innerHTML = `<div class="detail-hero"><div><span class="eyebrow">NOMADS GAMEPLAY FOCUS</span><h2>Arkships, Waystations &amp; Waylines</h2><p>Planetary district recommendations are disabled for Nomads so advice stays focused on onboard modules, fleet mobility, and Waystation logistics.</p></div></div>` +
      `<div class="recommendation"><span class="eyebrow">IN-GAME NAVIGATION</span><h3>Manage your mobile empire</h3><p>Open Outliner → Fleets → Select your Arkship to adjust onboard modules, Governors, and Captains. Open <strong>Left Sidebar → Government → Policies (X)</strong> to verify Arkship Weapon Preference and Waystation Defense Preference.</p>${designs.length ? `<p>Saved Arkship designs: ${designs.map(d => esc(d.name)).join(', ')}.</p>` : ''}${policies.length ? `<p>Recorded Nomad policies: ${policies.map(p => `${esc(p.policy_label)}: ${esc(p.selected_label)}`).join(' · ')}.</p>` : ''}<button type="button" class="button" id="nomad-jump-ships">Open Ship Builds &amp; Policies →</button></div>`;
    const jump = $('nomad-jump-ships');
    if (jump) jump.addEventListener('click', () => setView('ships'));
    return;
  }

  const counts = { all: planets.length, fix_now: 0, rebalance: 0, build_for_empire: 0, keep_as_is: 0 };
  for (const p of planets) counts[colonyVerdictOf(p)] = (counts[colonyVerdictOf(p)] || 0) + 1;
  const q = colonySearch.trim().toLowerCase();
  const filtered = planets
    .filter(p => colonyFilter === 'all' || colonyVerdictOf(p) === colonyFilter)
    .filter(p => !q || `${p.name || ''} ${p.system || ''} ${p.designation || ''} ${p.recommendation?.purpose?.recommended || ''}`.toLowerCase().includes(q))
    .sort((a, b) => {
      if (colonySort === 'stability') return (a.stability ?? 100) - (b.stability ?? 100);
      if (colonySort === 'workforce') return (b.recommendation?.kpis?.workforce_pct ?? -1) - (a.recommendation?.kpis?.workforce_pct ?? -1);
      if (colonySort === 'pops') return (b.pops ?? 0) - (a.pops ?? 0);
      if (colonySort === 'name') return String(a.name || '').localeCompare(String(b.name || ''));
      return (COLONY_VERDICT_RANK[colonyVerdictOf(a)] - COLONY_VERDICT_RANK[colonyVerdictOf(b)])
        || ((a.stability ?? 100) - (b.stability ?? 100))
        || String(a.name || '').localeCompare(String(b.name || ''));
    });

  const controlsHtml = planets.length ? `
    <div class="colony-filter-pills">
      ${[
        ['all', `All ${counts.all}`, 'All colonies'],
        ['fix_now', `Attention ${counts.fix_now}`, 'Attention Needed'],
        ['rebalance', `Optimize ${counts.rebalance}`, 'Optimize Job/Role'],
        ['build_for_empire', `Contribute ${counts.build_for_empire}`, 'Contribute to Empire'],
        ['keep_as_is', `Stable ${counts.keep_as_is}`, 'Stable'],
      ].map(([key, label, title]) => `<button type="button" class="colony-filter-pill ${colonyFilter === key ? 'active' : ''}" data-colony-filter="${key}" title="${esc(title)}">${esc(label)}</button>`).join('')}
    </div>
    <div class="colony-list-tools">
      <input type="search" class="colony-search-input" value="${esc(colonySearch)}" placeholder="Filter colony, system, or role…" aria-label="Filter colonies">
      <select class="colony-sort-select" aria-label="Sort colonies">
        <option value="priority" ${colonySort === 'priority' ? 'selected' : ''}>Priority</option>
        <option value="stability" ${colonySort === 'stability' ? 'selected' : ''}>Stability ↑</option>
        <option value="workforce" ${colonySort === 'workforce' ? 'selected' : ''}>Workforce ↓</option>
        <option value="pops" ${colonySort === 'pops' ? 'selected' : ''}>Pops ↓</option>
        <option value="name" ${colonySort === 'name' ? 'selected' : ''}>Name</option>
      </select>
    </div>` : '';

  const bindControls = container => {
    if (!container) return;
    container.querySelectorAll('[data-colony-filter]').forEach(btn => btn.addEventListener('click', () => {
      colonyFilter = btn.dataset.colonyFilter;
      renderPlanets(snapshot);
    }));
    const searchEl = container.querySelector('.colony-search-input');
    if (searchEl) searchEl.addEventListener('input', e => {
      colonySearch = e.target.value;
      const pos = e.target.selectionStart;
      renderPlanets(snapshot);
      const next = container.querySelector('.colony-search-input');
      if (next && !next.closest('[hidden]')) { next.focus(); if (pos != null) next.setSelectionRange(pos, pos); }
    });
    const sortEl = container.querySelector('.colony-sort-select');
    if (sortEl) sortEl.addEventListener('change', e => {
      colonySort = e.target.value;
      renderPlanets(snapshot);
    });
  };

  if (colonyView === 'matrix' && planets.length && matrixPanel) {
    if (splitWrap) splitWrap.hidden = true;
    matrixPanel.hidden = false;
    matrixPanel.innerHTML = `<div class="panel-head"><div><span class="eyebrow">ALL COLONIES OVERVIEW</span><h2>One-page colony matrix</h2></div><span class="tag">${filtered.length} of ${planets.length} colonies</span></div>`
      + controlsHtml
      + `<div class="colony-matrix-scroll"><table class="colony-matrix-table"><thead><tr><th>Colony</th><th>Verdict</th><th>Designation → Purpose</th><th class="num">Stab</th><th class="num">Amen</th><th class="num">${esc(crimeLabel)}</th><th class="num">Workforce</th><th>Recommended Action</th></tr></thead><tbody>`
      + (filtered.length ? filtered.map(p => {
          const v = colonyVerdictOf(p);
          const vLabel = p.recommendation?.verdict_label || COLONY_VERDICT_LABELS[v];
          const kpis = p.recommendation?.kpis || {};
          const purpose = p.recommendation?.purpose;
          const wfText = kpis.workforce_pct == null ? '—' : `${number(kpis.workforce_pct)}%${kpis.open_jobs != null ? ` (${number(kpis.open_jobs)} open)` : ''}`;
          const roleCell = purpose && !purpose.aligned
            ? `${esc(p.designation)} → <strong class="warn">${esc(String(purpose.recommended || '').split(' (')[0])}</strong>`
            : esc(p.designation);
          const stabCell = p.stability == null ? '—' : `${number(p.stability)}%`;
          const amenCell = p.free_amenities == null ? '—' : signed(p.free_amenities);
          const crimeCell = p.crime == null ? '—' : `${number(p.crime)}%`;
          return `<tr data-matrix-planet="${esc(p.id)}"><td><strong>${esc(p.name)}</strong><span class="subline">${p.system ? `${esc(p.system)} · ` : ''}Size ${p.size_known ? number(p.size) : '?'} · ${number(p.pops)} pops</span></td><td><span class="status verdict-${esc(v)}">${esc(vLabel)}</span></td><td>${roleCell}</td><td class="num ${p.stability != null && p.stability < 50 ? 'negative' : 'positive'}"><strong>${esc(stabCell)}</strong></td><td class="num ${p.free_amenities != null && p.free_amenities < 0 ? 'negative' : p.free_amenities != null && p.free_amenities > 20 ? 'warn' : ''}">${esc(amenCell)}</td><td class="num ${p.crime != null && p.crime >= 30 ? 'negative' : ''}">${esc(crimeCell)}</td><td class="num">${esc(wfText)}</td><td>${esc(p.recommendation?.action || p.recommendation?.title || '')}</td></tr>`;
        }).join('') : `<tr><td colspan="8" class="empty">No colonies match this filter.</td></tr>`)
      + `</tbody></table></div>`;
    bindControls(matrixPanel);
    matrixPanel.querySelectorAll('[data-matrix-planet]').forEach(row => row.addEventListener('click', () => {
      selectedPlanet = Number(row.dataset.matrixPlanet);
      colonyView = 'split';
      renderPlanets(snapshot);
    }));
    return;
  }

  if (splitWrap) splitWrap.hidden = false;
  if (matrixPanel) matrixPanel.hidden = true;
  if (controlsWrap) {
    controlsWrap.hidden = !planets.length;
    controlsWrap.innerHTML = controlsHtml;
    bindControls(controlsWrap);
  }

  if (!filtered.some(p => p.id === selectedPlanet)) selectedPlanet = filtered[0]?.id ?? planets[0]?.id ?? null;
  $('planet-list').innerHTML = filtered.length ? filtered.map(planet => {
    const v = colonyVerdictOf(planet);
    const vLabel = planet.recommendation?.verdict_label || COLONY_VERDICT_LABELS[v];
    const wfPct = planet.recommendation?.kpis?.workforce_pct;
    return `<button class="select-item ${planet.id === selectedPlanet ? 'active' : ''}" data-planet="${esc(planet.id)}"><header><strong>${esc(planet.name)}</strong><span class="status verdict-${esc(v)}">${esc(vLabel)}</span></header><p><span>${esc(planet.designation)} · ${number(planet.pops)} pops</span><span>${planet.stability == null ? '—' : `${number(planet.stability)}%`}${wfPct != null ? ` · WF ${number(wfPct)}%` : ''}</span></p></button>`;
  }).join('') : `<div class="empty">${planets.length ? 'No colonies match this filter.' : 'No owned colonies could be read.'}</div>`;
  document.querySelectorAll('[data-planet]').forEach(button => button.addEventListener('click', () => { selectedPlanet = Number(button.dataset.planet); renderPlanets(snapshot); }));
  const planet = filtered.find(p => p.id === selectedPlanet) || planets.find(p => p.id === selectedPlanet);
  if (!planet) { $('planet-detail').innerHTML = '<div class="empty">Choose a colony to see its details.</div>'; return; }
  const rec = planet.recommendation || {};
  const verdict = colonyVerdictOf(planet);
  const verdictLabel = rec.verdict_label || COLONY_VERDICT_LABELS[verdict];
  const kpis = rec.kpis || {};
  const purpose = rec.purpose || null;
  const profitEntries = Object.entries(planet.profits || {}).filter(([,v]) => v !== 0).slice(0,8);
  const planetSvg = window.StellarisArt?.planetSvg ? window.StellarisArt.planetSvg(planet.class_key || planet.class) : '';
  const planetArt = window.STELLARIS_WEB_MODE
    ? `<img hidden data-local-art-kind="planet" data-local-art-key="${esc(planet.class_key || '')}" alt="" onerror="this.hidden=true">${planetSvg}`
    : `<img src="/api/planet-icon?id=${encodeURIComponent(planet.class_key || '')}" alt="" onerror="this.hidden=true">${planetSvg}`;
  const eyebrowTone = verdict === 'fix_now' ? 'coral' : verdict === 'rebalance' ? 'gold' : '';
  const wfDisplay = kpis.workforce_pct == null ? '—' : `${number(kpis.workforce_pct)}%`;
  const wfSub = kpis.open_jobs == null ? 'workforce unknown' : `${number(kpis.open_jobs)} open jobs`;
  const stabDisplay = planet.stability == null ? '—' : `${number(planet.stability)}%`;
  const stabTone = planet.stability == null ? '' : (planet.stability < 50 ? 'negative' : 'positive');
  const stabSub = planet.stability == null ? 'Unknown' : (planet.stability < 25 ? 'Revolt risk' : planet.stability < 50 ? 'Output penalty' : 'Healthy');
  const housDisplay = planet.free_housing == null ? '—' : signed(planet.free_housing);
  const housTone = planet.free_housing != null && planet.free_housing < 2 ? 'negative' : '';
  const housSub = planet.free_housing == null ? 'Unknown' : (planet.free_housing < 0 ? 'Overcrowded' : planet.free_housing < 2 ? 'Tight' : 'Healthy');
  const amenDisplay = planet.free_amenities == null ? '—' : signed(planet.free_amenities);
  const amenTone = planet.free_amenities == null ? '' : (planet.free_amenities < 0 ? 'negative' : planet.free_amenities > 20 ? 'warn' : '');
  const amenSub = planet.free_amenities == null ? 'Unknown' : (planet.free_amenities < 0 ? 'Deficit' : planet.free_amenities > 20 ? 'Excess' : 'Balanced');
  const crimeDisplay = planet.crime == null ? '—' : `${number(planet.crime)}%`;
  const crimeTone = planet.crime != null && planet.crime >= 30 ? 'negative' : '';
  const crimeSub = planet.crime == null ? 'Unknown' : (planet.crime >= 30 ? 'Event risk' : 'Safe');
  const whyChips = (purpose?.reasons || []).map(r => `<span class="why-chip">${esc(r)}</span>`).join('');
  const habHtml = purpose?.habitability?.note ? `<div class="colony-smart-line"><strong>Habitability &amp; Species:</strong> ${esc(purpose.habitability.note)}</div>` : '';
  const growthTip = purpose?.growth_tip;
  const growthHtml = growthTip?.building
    ? `<div class="colony-growth-box"><div><strong>Pop Growth Building: ${esc(growthTip.building)}</strong> <button type="button" class="goal-graph-btn" data-codex-jump="population">Graph ↗</button></div><p>${esc(growthTip.why || '')}</p><small>${esc(growthTip.comparison || '')}</small></div>`
    : '';
  const purposeHtml = purpose ? `<div class="purpose-divider">
    <div class="purpose-head-row"><div><strong class="purpose-label">Smart Designation:</strong> ${esc(purpose.current)} → <strong class="${purpose.aligned ? 'positive' : 'warn'}">${esc(purpose.recommended)}</strong></div><button type="button" class="goal-graph-btn" data-codex-jump="designation">Graph ↗</button></div>
    ${whyChips ? `<div class="why-chip-row">${whyChips}</div>` : ''}
    ${habHtml}
    ${purpose.trade_warning ? `<div class="warn"><strong>4.5 Trade note:</strong> ${esc(purpose.trade_warning)}</div>` : ''}
    ${growthHtml}
  </div>` : '';
  $('planet-detail').innerHTML = `<div class="detail-hero"><div><span class="eyebrow ${eyebrowTone}">COLONY ${esc(planet.id)} · ${esc(verdictLabel.toUpperCase())}</span><h2>${esc(planet.name)}</h2><p>${esc(planet.class)} · Size ${planet.size_known ? number(planet.size) : 'unknown'} · ${esc(planet.designation)}${planet.system ? ` · ${esc(planet.system)} system` : ''}${planet.ascension_tier ? ` · Ascension ${number(planet.ascension_tier)}` : ''}</p></div><div class="planet-orb">${planetArt}</div></div>` +
    `<div class="detail-stats colony-kpi-grid"><div><span>Stability</span><strong class="${stabTone}">${esc(stabDisplay)}</strong><small>${esc(stabSub)}</small></div><div><span>Workforce</span><strong class="${kpis.workforce_pct != null && kpis.workforce_pct < 80 ? 'warn' : 'positive'}">${esc(wfDisplay)}</strong><small>${esc(wfSub)}</small></div><div><span>Free housing</span><strong class="${housTone}">${esc(housDisplay)}</strong><small>${esc(housSub)}</small></div><div><span>Free amenities</span><strong class="${amenTone}">${esc(amenDisplay)}</strong><small>${esc(amenSub)}</small></div><div><span>${esc(crimeLabel)}</span><strong class="${crimeTone}">${esc(crimeDisplay)}</strong><small>${esc(crimeSub)}</small></div><div><span>Empire share</span><strong>${esc(kpis.share_label || `${number(planet.pops)} pops`)}</strong><small>${number(planet.pops)} pops</small></div></div>` +
    `<div class="recommendation verdict-${esc(verdict)}"><span class="eyebrow ${eyebrowTone}">${esc(verdictLabel.toUpperCase())}${rec.empire_need ? ` · ${esc(rec.empire_need)}` : ''}</span><h3>${esc(rec.action || rec.title || '')}</h3>${formatRuleMeta(rec)}<p>${esc(rec.reason || '')}</p>${rec.secondary ? `<p class="detail-note">${esc(rec.secondary)}</p>` : ''}${purposeHtml}</div>` +
    `<div class="resource-row"><span class="resource-pill">${number(planet.districts)} districts</span><span class="resource-pill">${number(planet.buildings)} buildings</span><span class="resource-pill">${esc(crimeLabel)} ${esc(crimeDisplay)}</span>${profitEntries.map(([key,value]) => `<span class="resource-pill">${esc(key.replaceAll('_',' '))} ${signed(value)}</span>`).join('')}</div>`;
  window.StellarisLocalArt?.hydrate?.($('planet-detail'));
  const jobs = planet.jobs || [];
  const jobAdvice = planet.job_advice || [];
  $('planet-detail').insertAdjacentHTML('beforeend', `<details class="planet-jobs" open><summary>Jobs &amp; controls <span>${jobs.length} types</span></summary>
    <p class="detail-note">Cygnus workforce is grouped. Values below are workforce equivalents from the save; check the in-game Jobs panel before changing a setting.</p>
    <div class="job-list">${jobs.length ? jobs.map(job => `<div class="job-row"><strong>${esc(job.type.replaceAll('_',' '))}</strong><span>${number(job.filled)} filled · ${job.capacity == null ? 'capacity unknown' : `${number(job.capacity)} capacity`}${job.limit == null ? '' : ` · ${number(job.limit)} allowed`}${job.disabled ? ' · disabled' : ''}</span></div>`).join('') : '<p>No job settings could be read.</p>'}</div>
    ${jobAdvice.length ? `<div class="job-advice"><h3>Job suggestions</h3>${jobAdvice.map(item => `<div><strong>${esc(item.action)}</strong><p>${esc(item.observation)} ${esc(item.tradeoff)}</p><small>${esc(item.check)} ${esc(item.confidence)}</small></div>`).join('')}</div>` : '<p class="detail-note">No specific job change is supported by this save. Review unemployment and priorities in game.</p>'}
    </details>`);
}

function renderTraditionsPanel(advice) {
  const panel = $('tech-traditions-panel');
  if (!panel) return;
  const tg = advice?.traditions_guide;
  if (!tg) { panel.hidden = true; panel.innerHTML = ''; return; }
  panel.hidden = false;
  const adoptedTxt = (tg.adopted || []).length
    ? tg.adopted.map(t => `${t.name} (${t.finished ? 'Done' : `${t.picks}/5`})`).join(', ')
    : 'None adopted yet';
  const tradCards = (tg.recommended_traditions || []).map(t =>
    `<div class="trad-rec-card"><div class="trad-rec-head"><strong>${esc(t.name)}</strong><span class="mini-pill">${esc(t.tag)}</span></div><p>${esc(t.why)}</p></div>`
  ).join('') || '<p class="detail-note">Core trees adopted — focus on your Ascension Path.</p>';
  const perkCards = (tg.recommended_perks || []).map(p =>
    `<div class="trad-rec-card"><div class="trad-rec-head"><strong>${esc(p.name)}</strong><span class="mini-pill">${esc(p.tag)}</span></div><p>${esc(p.why)}</p></div>`
  ).join('') || '<p class="detail-note">Core stage perks adopted — save for Ascension or Megastructures.</p>';
  panel.innerHTML = `<summary class="panel-head"><div><span class="eyebrow">TRADITIONS &amp; PERKS</span><h2>Tradition Trees (${number(tg.tree_count)}/7) &amp; Ascension Perks (${number(tg.perk_count)}/8)</h2></div><span class="health-preview">${tg.war_or_crisis ? 'War/Crisis priorities active · ' : ''}${esc((tg.recommended_traditions?.[0]?.name || 'Review picks'))} · Expand</span></summary>
    <div class="traditions-body">
      <div class="trad-status-line"><strong>Adopted:</strong> ${esc(adoptedTxt)} ${tg.perk_names?.length ? ` · <strong>Perks:</strong> ${esc(tg.perk_names.join(', '))}` : ''} <button type="button" class="goal-graph-btn" data-codex-jump="traditions">Graph ↗</button></div>
      ${tg.slot_warning ? `<div class="trad-slot-warn">${esc(tg.slot_warning)}</div>` : ''}
      <div class="trad-grid">
        <div><h3>Recommended Next Traditions</h3><div class="trad-list">${tradCards}</div></div>
        <div><h3>Recommended Ascension Perks</h3><div class="trad-list">${perkCards}</div></div>
      </div>
    </div>`;
}

function renderTech(snapshot) {
  renderTraditionsPanel(state?.advice);
  if (typeof renderTechOverview === 'function') {
    renderTechOverview(snapshot);
    return;
  }
  const branches = snapshot.technology?.branches || {};
  const symbols = {physics:'⚛',society:'♧',engineering:'⚙'};
  $('tech-branches').innerHTML = ['physics','society','engineering'].map(name => { const branch=branches[name] || {}; return `<article class="panel tech-card"><div class="tech-icon">${branch.current_id && !window.STELLARIS_WEB_MODE ? `<img src="/api/tech-icon?id=${encodeURIComponent(branch.current_id)}" alt="" onerror="this.hidden=true">` : symbols[name]}</div><span class="eyebrow">${name.toUpperCase()}</span><h2>${esc(name[0].toUpperCase()+name.slice(1))} research</h2><div class="tech-current"><span>CURRENT PROJECT</span><strong>${esc(branch.current || 'Choose research')}</strong><small>${branch.progress_known ? `${number(branch.progress)} saved progress` : 'Progress unknown'}${branch.started ? ` · since ${esc(branch.started)}` : ''}</small><small class="tech-trend">${esc(branch.trend?.observation || 'No comparable save yet.')}${branch.trend?.from_date ? ` ${esc(branch.trend.from_date)} → ${esc(branch.trend.to_date)}` : ''}</small></div><div class="tech-pick"><span class="eyebrow">SUGGESTED NEXT PICK</span><strong>${esc(branch.recommendation || 'Review options')}</strong><p>${esc(branch.reason || 'Compare the in-game effects with your current goal.')}</p></div>${branch.focus_path ? `<div class="tech-path"><span class="eyebrow">FOCUSED PATH · ${esc(branch.focus_path.target)}</span><div>${(branch.focus_path.steps || []).map(item => `<span class="path-node ${item.visible ? 'visible' : ''}">${esc(item.name)}</span>`).join('<span class="path-arrow">→</span>')}</div><small>${esc(branch.focus_path.caveat)}</small></div>` : ''}
      <div class="pill-row">${(branch.alternatives || []).map(item => `<span class="pill">${esc(item)}</span>`).join('')}</div></article>`; }).join('');
  ['physics','society','engineering'].forEach((name, index) => {
    const branch = branches[name] || {};
    const target = branch.focus_path?.target_id || branch.current_id || branch.alternative_ids?.[0];
    if (target) $('tech-branches').children[index]?.insertAdjacentHTML('beforeend', `<button type="button" class="button" data-tech-route="${esc(target)}">Explore ${esc(branch.focus_path?.target || branch.current || name + ' research')} route ↗</button>`);
  });
}

function renderShips(snapshot) {
  renderFleet(snapshot, state?.config || {});
}

function renderQuickActions() {
  const items = dynamicQuickQuestions(state?.snapshot, state?.advice, activeView);
  $('quick-actions').innerHTML = items.map(item =>
    `<button type="button" class="${item.urgent ? 'quick-urgent' : ''}" data-quick="${esc(item.text)}">${esc(item.text)}</button>`
  ).join('');
  document.querySelectorAll('[data-quick]').forEach(button => button.addEventListener('click', () => {
    $('question').value = `/ask ${button.dataset.quick}`;
    $('question').focus();
    updateCommandMenu();
  }));
}

function renderSignature(data) {
  const s = data?.snapshot;
  return JSON.stringify([
    data?.status, data?.error, data?.demo_preset, data?.save_token,
    s?.path, s?.modified, s?.date, s?.version, s?.campaign?.id,
    s?.campaign?.required_dlcs, s?.technology?.overview?.status,
    s?.technology?.overview?.plan?.active_playstyle,
    s?.technology?.overview?.plan?.active_ascension,
    s?.ideology_guide?.enabled, s?.ideology_guide?.strength,
    data?.config?.game_folder, data?.config?.provider, data?.config?.spoilers_active,
    data?.config?.fleet_limit, data?.pin?.key, (data?.history || []).length,
  ]);
}

function render(data, force = false) {
  state = data; token = data.token || token;
  setText('provider-label', providerName(data.config?.provider));
  $('spoiler-toggle').checked = Boolean(data.config?.spoilers_active);
  const sig = renderSignature(data);
  if (!force && sig === lastRenderKey && data.status === 'ready') {
    if ($('notice').textContent === 'Checking the save folder now…') showNotice('');
    return;
  }
  lastRenderKey = sig;
  if (data.status !== 'ready' || !data.snapshot) {
    setText('sync-title', data.status === 'error' ? 'Save check failed' : 'Waiting for a save');
    setText('sync-detail', data.web_mode ? 'Drop a .sav file or pick a demo' : 'Automatic every 15 seconds');
    $('goals').innerHTML = '<div class="empty">Choose a readable save to see your next moves.</div>';
    $('critical-risk').hidden = true;
    $('pin-notice').hidden = true;
    $('watchlist-ticker').hidden = true;
    if ($('campaign-benchmark')) $('campaign-benchmark').hidden = true;
    if ($('colony-context-strip')) $('colony-context-strip').hidden = true;
    if ($('planet-controls')) $('planet-controls').hidden = true;
    if ($('planet-matrix-panel')) $('planet-matrix-panel').hidden = true;
    if ($('tech-strategy-strip')) $('tech-strategy-strip').hidden = true;
    if ($('tech-roadmap-panel')) $('tech-roadmap-panel').hidden = true;
    if ($('tech-traditions-panel')) $('tech-traditions-panel').hidden = true;
    if (typeof renderIdeology === 'function') renderIdeology(null);
    else if ($('tab-ideology')) $('tab-ideology').hidden = true;
    if (typeof renderCodex === 'function') renderCodex(null);
    if (activeView === 'ideology') setView('main');
    showNotice(data.error || 'Start Stellaris or choose the correct save folder in Settings.');
    return;
  }
  const snapshot = data.snapshot;
  const nextCampaignKey = `${data.demo_preset || ''}:${snapshot.campaign?.id || snapshot.empire || snapshot.path || ''}`;
  if (nextCampaignKey !== colonyCampaignKey) {
    colonyCampaignKey = nextCampaignKey;
    colonyFilter = 'all';
    colonySearch = '';
  }
  showNotice('');
  setText('sync-title', data.web_mode ? 'Browser local mode' : 'Synced to latest autosave');
  setText('sync-detail', data.web_mode ? 'Saves stay in your browser' : 'Automatic every 15 seconds');
  const initialMessage = $('chat-log').querySelector('.message:only-child');
  if (initialMessage && initialMessage.textContent.startsWith('Your latest save will')) initialMessage.textContent = `Save ${snapshot.date} is ready. Ask about the page you are viewing.`;
  setText('campaign-label', snapshot.empire);
  const stamp = `${snapshot.path || ''}:${snapshot.modified || ''}:${JSON.stringify(snapshot.flag?.colors || [])}`;
  if (stamp !== flagStamp) {
    flagStamp = stamp;
    const flag = $('empire-flag');
    if (data.web_mode) {
      if (window.StellarisArt?.flagDataUrl) {
        flag.hidden = false;
        flag.src = window.StellarisArt.flagDataUrl(snapshot.flag);
      } else {
        flag.hidden = true;
      }
    } else {
      flag.hidden = false;
      flag.onerror = () => {
        flag.onerror = null;
        if (window.StellarisArt?.flagDataUrl) flag.src = window.StellarisArt.flagDataUrl(snapshot.flag);
        else flag.hidden = true;
      };
      flag.src = `/api/flag?v=${encodeURIComponent(stamp)}`;
    }
  } setText('game-date', `${snapshot.date} · ${snapshot.version}`);
  renderIndicators(snapshot); renderHealth(snapshot); renderMain(snapshot, data.advice || {});
  renderPlanets(snapshot); if (typeof renderIdeology === 'function') renderIdeology(snapshot);
  renderEmpiresView(snapshot); renderTech(snapshot); renderShips(snapshot);
  if (typeof renderCodex === 'function') renderCodex(snapshot);
  renderQuickActions();
}

async function fetchState() {
  try {
    if (window.STELLARIS_API?.getState) { render(await window.STELLARIS_API.getState()); return; }
    const response = await fetch('/api/state', {cache:'no-store'}); render(await response.json());
  }
  catch (error) { showNotice(`The local guide is not responding: ${error.message}`); }
}

function setView(view, options = null) {
  if (view === 'ideology' && !state?.snapshot?.ideology_guide?.enabled) view = 'main';
  if (!viewCopy[view]) view = 'main';
  activeView = view;
  document.body.dataset.view = view;
  document.querySelectorAll('.tab').forEach(tab => tab.classList.toggle('active', tab.dataset.view === view));
  document.querySelectorAll('.view').forEach(panel => panel.classList.toggle('active', panel.id === `view-${view}`));
  setText('page-title', viewCopy[view][0]); setText('page-subtitle', viewCopy[view][1]);
  if (view === 'codex' && !options?.skipCodexRender && typeof renderCodex === 'function') {
    renderCodex(state?.snapshot || null, {force: true});
  }
  renderQuickActions();
}
window.StellarisSetView = setView;

function appendInlineText(parent, text) {
  const str = String(text ?? '');
  const urlRe = /(https:\/\/stellaris\.paradoxwikis\.com\/[^\x00-\x20\x7f<>"'`\\]+)/g;
  const appendSafeText = segment => {
    urlRe.lastIndex = 0;
    let last = 0;
    let match;
    while ((match = urlRe.exec(segment)) !== null) {
      if (match.index > last) parent.appendChild(document.createTextNode(segment.slice(last, match.index)));
      const rawUrl = match[1].replace(/[.,;!?)]+$/, '');
      const trailing = match[1].slice(rawUrl.length);
      const ok = rawUrl.length > 'https://stellaris.paradoxwikis.com/'.length &&
        rawUrl.length <= 240 && !/[\x00-\x20\x7f<>"'`\\]/.test(rawUrl);
      if (ok) {
        const a = document.createElement('a');
        a.className = 'msg-wiki-url';
        a.href = rawUrl;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = rawUrl;
        parent.appendChild(a);
      } else {
        parent.appendChild(document.createTextNode(rawUrl));
      }
      if (trailing) parent.appendChild(document.createTextNode(trailing));
      last = match.index + match[1].length;
    }
    if (last < segment.length) parent.appendChild(document.createTextNode(segment.slice(last)));
  };
  const parts = str.split(/(\*\*[^*]+\*\*)/g);
  parts.forEach(part => {
    if (!part) return;
    if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) {
      const strong = document.createElement('strong');
      strong.textContent = part.slice(2, -2);
      parent.appendChild(strong);
    } else {
      appendSafeText(part);
    }
  });
}

function renderFormattedMessage(container, text, type) {
  container.textContent = '';
  const raw = String(text ?? '');
  if (type === 'user' || type === 'thinking' || type === 'warning') {
    container.textContent = raw;
    return;
  }
  const lines = raw.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  const hasBullets = lines.some(line => /^[-•]\s+/.test(line));
  if (!hasBullets && lines.length <= 1) {
    appendInlineText(container, raw);
    return;
  }
  let list = null;
  lines.forEach((line, idx) => {
    const bulletMatch = line.match(/^[-•]\s+(.*)$/);
    if (bulletMatch) {
      if (!list) {
        list = document.createElement('ul');
        list.className = 'msg-list';
        container.appendChild(list);
      }
      const li = document.createElement('li');
      const body = bulletMatch[1];
      const labelMatch = body.match(/^([^:]{2,44}):\s+(.+)$/);
      if (labelMatch && !labelMatch[1].includes('**')) {
        const label = document.createElement('strong');
        label.className = 'msg-label';
        label.textContent = `${labelMatch[1]}: `;
        li.appendChild(label);
        appendInlineText(li, labelMatch[2]);
      } else {
        appendInlineText(li, body);
      }
      list.appendChild(li);
      return;
    }
    list = null;
    if (/^Check:\s+/i.test(line)) {
      const note = document.createElement('div');
      note.className = 'msg-note';
      appendInlineText(note, line);
      container.appendChild(note);
      return;
    }
    const block = document.createElement('div');
    block.className = idx === 0 && hasBullets ? 'msg-title' : 'msg-para';
    appendInlineText(block, line);
    container.appendChild(block);
  });
}

function addMessage(text, type, meta = null) {
  const div = document.createElement('div');
  div.className = `message ${type}`;
  renderFormattedMessage(div, text, type);
  const concept = type === 'assistant' ? meta?.wiki_concept : null;
  if (concept && typeof concept.id === 'string' && concept.id) {
    const actions = document.createElement('div');
    actions.className = 'msg-actions';
    const graphBtn = document.createElement('button');
    graphBtn.type = 'button';
    graphBtn.className = 'msg-graph-btn';
    graphBtn.dataset.codexJump = concept.id;
    graphBtn.textContent = `Explore ${concept.title || 'concept'} in Graph ↗`;
    actions.appendChild(graphBtn);
    const wikiUrl = concept.wiki_url;
    const urlSafe = window.StellarisCodex?.isSafeWikiUrl
      ? window.StellarisCodex.isSafeWikiUrl(wikiUrl)
      : (typeof wikiUrl === 'string' &&
         wikiUrl.startsWith('https://stellaris.paradoxwikis.com/') &&
         wikiUrl.length > 'https://stellaris.paradoxwikis.com/'.length &&
         wikiUrl.length <= 240 &&
         !/[\x00-\x20\x7f<>"'`\\]/.test(wikiUrl));
    if (urlSafe) {
      const link = document.createElement('a');
      link.className = 'msg-wiki-btn';
      link.href = wikiUrl;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = 'Stellaris Wiki ↗';
      actions.appendChild(link);
    }
    div.appendChild(actions);
  }
  $('chat-log').appendChild(div);
  $('chat-log').scrollTop = $('chat-log').scrollHeight;
  return div;
}

function renderQuestionHistory(data) {
  questionHistory = data || {recent:[], frequent:[]};
  const sections = [
    ['Recent', 'recent', questionHistory.recent || []],
    ['Often asked', 'frequent', questionHistory.frequent || []]
  ];
  $('history-content').innerHTML = sections.map(([title, key, items]) => items.length
    ? `<div class="history-section">${title}</div>${items.map((item, index) => `<button class="history-item" type="button" data-history-section="${key}" data-history-index="${index}" title="Fill chat with this question"><span>${item.has_image ? '▣ ' : ''}${esc(item.question)}</span>${key === 'frequent' ? `<small>×${number(item.count)}</small>` : ''}</button>`).join('')}`
    : '').join('') || '<p class="empty">Questions you ask will appear here.</p>';
  $('clear-history').hidden = !(questionHistory.recent || []).length;
}

async function fetchQuestionHistory() {
  try { renderQuestionHistory(await post('/api/history')); }
  catch (error) { $('history-content').textContent = `History unavailable: ${error.message}`; }
}

function closeQuestionHistory() {
  $('question-history').hidden = true;
  $('history-toggle').setAttribute('aria-expanded', 'false');
}

function renderAttachment() {
  $('attachment-preview').hidden = !attachedImage;
  $('attachment-image').src = attachedImage || '';
  $('chat-hint').textContent = attachedImage
    ? state?.config?.provider === 'openrouter'
      ? 'Screenshot ready · Send uploads this image and question to OpenRouter'
      : 'Screenshot ready · Send shares this image with your selected local model'
    : defaultChatHint;
}

function closeScreenshot() {
  $('screenshot-overlay').hidden = true;
  $('capture-canvas').width = 0;
  $('capture-canvas').height = 0;
  $('crop-selection').hidden = true;
  $('use-crop').disabled = true;
  cropOrigin = null;
  cropBox = null;
}

function openCapturePreview(image, imageWidth, imageHeight) {
  const canvas = $('capture-canvas');
  canvas.width = imageWidth; canvas.height = imageHeight;
  canvas.getContext('2d').drawImage(image, 0, 0);
  const width = Math.max(100, Math.min(canvas.width, window.innerWidth - 80, 1100, Math.floor(window.innerHeight * .62 * canvas.width / canvas.height)));
  $('capture-stage').style.width = `${width}px`;
  $('capture-stage').style.height = `${Math.round(width * canvas.height / canvas.width)}px`;
  cropOrigin = null; cropBox = null;
  $('crop-selection').hidden = true; $('use-crop').disabled = true;
  $('screenshot-overlay').hidden = false;
  $('close-screenshot').focus();
}

async function captureNativeTarget(target) {
  const result = await post('/api/capture', {target});
  const image = new Image();
  await new Promise((resolve, reject) => {
    image.onload = resolve;
    image.onerror = () => reject(new Error('The captured frame could not be opened'));
    image.src = result.image;
  });
  openCapturePreview(image, image.naturalWidth, image.naturalHeight);
  $('capture-choice-overlay').hidden = true;
}

function showCaptureChoice(targets, reason = '') {
  $('capture-choice-hint').textContent = reason || (targets.stellaris?.length ? 'Choose a Stellaris window.' : 'No visible Stellaris window was found. Restore the game if minimized, or use borderless/windowed mode, then try again. You can also choose another window or the screen.');
  const windows = targets.windows || [];
  $('capture-choices').innerHTML = windows.map(item => `<button type="button" data-capture-target="${item.id}"><strong>${item.stellaris ? '★ Stellaris · ' : ''}${esc(item.title)}</strong><small>${esc(item.app || 'Window')}</small></button>`).join('') + '<button type="button" data-capture-target="screen"><strong>Entire screen</strong><small>All monitors; review before attaching</small></button>';
  document.querySelectorAll('[data-capture-target]').forEach(button => button.onclick = async () => {
    button.disabled = true;
    try { await captureNativeTarget(button.dataset.captureTarget); }
    catch (error) { $('capture-choice-hint').textContent = `Capture failed: ${error.message}. Choose another source.`; }
    finally { button.disabled = false; }
  });
  $('capture-choice-overlay').hidden = false;
}

async function captureScreenshot() {
  try {
    const targets = await post('/api/capture-targets');
    if (targets.native) {
      if (targets.stellaris?.length === 1) {
        try { await captureNativeTarget(targets.stellaris[0].id); return; }
        catch (error) { showCaptureChoice(targets, `Stellaris capture failed: ${error.message}. Choose a window or screen.`); return; }
      }
      showCaptureChoice(targets);
      return;
    }
  } catch (_) { /* Source mode may use the browser capture picker. */ }
  await captureBrowserScreenshot();
}

async function captureBrowserScreenshot() {
  if (!navigator.mediaDevices?.getDisplayMedia) {
    addMessage('This browser cannot capture the screen. Open Stellaris Guide in an up-to-date browser and try again.', 'warning');
    return;
  }
  let stream;
  try {
    // The browser asks the player which screen or window to share.
    stream = await navigator.mediaDevices.getDisplayMedia({video:true, audio:false});
    const video = document.createElement('video');
    video.muted = true;
    video.srcObject = stream;
    const ready = new Promise((resolve, reject) => {
      if (video.readyState >= 2 && video.videoWidth) resolve();
      else {
        video.addEventListener('loadeddata', resolve, {once:true});
        video.addEventListener('error', () => reject(new Error('The captured screen could not be read.')), {once:true});
      }
    });
    await video.play();
    await ready;
    if (!video.videoWidth || !video.videoHeight) throw new Error('The chosen screen has no image yet. Try again.');
    openCapturePreview(video, video.videoWidth, video.videoHeight);
  } catch (error) {
    if (!['NotAllowedError', 'AbortError'].includes(error.name)) addMessage(`Screenshot capture failed: ${error.message}`, 'warning');
  } finally {
    stream?.getTracks().forEach(track => track.stop());
  }
}

function cropPoint(event) {
  const bounds = $('capture-canvas').getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(bounds.width, event.clientX - bounds.left)),
    y: Math.max(0, Math.min(bounds.height, event.clientY - bounds.top))
  };
}

function updateCropSelection(point) {
  if (!cropOrigin) return;
  const x = Math.min(cropOrigin.x, point.x), y = Math.min(cropOrigin.y, point.y);
  cropBox = {x, y, width:Math.abs(point.x - cropOrigin.x), height:Math.abs(point.y - cropOrigin.y)};
  const selection = $('crop-selection');
  selection.hidden = false;
  Object.assign(selection.style, {left:`${x}px`, top:`${y}px`, width:`${cropBox.width}px`, height:`${cropBox.height}px`});
  $('use-crop').disabled = cropBox.width < 16 || cropBox.height < 16;
}

function useScreenshotRegion(fullImage = false) {
  const source = $('capture-canvas');
  const bounds = source.getBoundingClientRect();
  if (!source.width || !source.height || (!fullImage && !cropBox)) return;
  const area = fullImage ? {x:0, y:0, width:bounds.width, height:bounds.height} : cropBox;
  const sx = Math.round(area.x * source.width / bounds.width);
  const sy = Math.round(area.y * source.height / bounds.height);
  const sw = Math.max(1, Math.round(area.width * source.width / bounds.width));
  const sh = Math.max(1, Math.round(area.height * source.height / bounds.height));
  const scale = Math.min(1, 1600 / Math.max(sw, sh));
  const crop = document.createElement('canvas');
  crop.width = Math.max(1, Math.round(sw * scale));
  crop.height = Math.max(1, Math.round(sh * scale));
  crop.getContext('2d').drawImage(source, sx, sy, sw, sh, 0, 0, crop.width, crop.height);
  const image = crop.toDataURL('image/jpeg', .82);
  if (image.length > 5_000_000) {
    addMessage('That image is too large. Select a smaller region and try again.', 'warning');
    return;
  }
  attachedImage = image;
  renderAttachment();
  closeScreenshot();
  $('question').focus();
}

async function sendQuestion(explicitText = null, {ignoreAttachment = false} = {}) {
  const image = ignoreAttachment ? null : attachedImage;
  let question = explicitText != null ? String(explicitText).trim() : $('question').value.trim();
  if (!question && !image) return;
  if (!question) question = 'What is shown in this screenshot, and what should I do next?';
  if (image && (state?.config?.provider === 'off' || !state?.config?.model)) {
    addMessage('Screenshot analysis needs a vision-capable model. Choose Ollama, LM Studio, or OpenRouter in Settings, then try again.', 'warning');
    return;
  }
  addMessage(`${question}${image ? '\n▣ Selected screenshot attached' : ''}`, 'user');
  if (explicitText == null) { $('question').value = ''; updateCommandMenu(); }
  const thinking = addMessage(`${providerName(state?.config?.provider)} is thinking…`, 'thinking');
  $('send-btn').disabled = true; $('capture-btn').disabled = true;
  try {
    const result = await post('/api/ask', {question, context:activeView, image});
    const wikiConcept = result.wiki_concept || (window.StellarisMatchWikiConcept ? window.StellarisMatchWikiConcept(question) : null);
    thinking.remove(); addMessage(result.answer, 'assistant', {wiki_concept: wikiConcept}); setText('provider-label', result.source);
    if (result.history) renderQuestionHistory(result.history);
    if (result.warning) addMessage(`AI provider issue: ${result.warning}`, 'warning');
    if (image && result.image_analyzed) { attachedImage = null; renderAttachment(); }
    else if (image && !result.image_analyzed && explicitText == null) $('question').value = question;
  } catch (error) { thinking.remove(); addMessage(error.message, 'warning'); if (explicitText == null) $('question').value = question; }
  finally { $('send-btn').disabled = false; $('capture-btn').disabled = false; if (explicitText == null) $('question').focus(); }
}
window.StellarisAskText = text => sendQuestion(text, {ignoreAttachment: true});

function updateCommandMenu() {
  const value = $('question').value;
  $('command-menu').hidden = !(value.startsWith('/') && !value.includes(' '));
}

function providerChanged() {
  const value = $('provider').value;
  $('key-wrap').hidden = value !== 'openrouter';
  setText('model-help', value === 'off' ? 'Common save questions work without AI. Screenshots need a vision-capable model.' : value === 'lmstudio' ? 'Start the LM Studio server on port 1234. Choose a vision-capable model for screenshots.' : value === 'ollama' ? 'Use an installed Ollama model. Screenshots need a vision-capable model.' : 'Use an OpenRouter model ID with image support for screenshots. Availability and free limits vary.');
  renderAttachment();
}

function openSettings() {
  const config = state?.config || {};
  $('save-folder').value = config.save_folder || ''; $('game-folder').value = config.game_folder || ''; $('provider').value = config.provider || 'off'; $('model').value = config.model || ''; $('api-key').value = ''; providerChanged();
  $('spoiler-toggle').checked = Boolean(config.spoilers_active);
  $('settings-overlay').hidden = false; $('save-folder').focus();
}

document.querySelectorAll('.tab').forEach(tab => tab.addEventListener('click', () => setView(tab.dataset.view)));
let techPlanRequestSeq = 0;
window.StellarisSelectTechPlan = async function selectTechPlan(playstyle, ascension) {
  const campaignId = state?.snapshot?.campaign?.id;
  if (!campaignId) return;
  const seq = ++techPlanRequestSeq;
  try {
    setText('tech-route-status', 'Updating gameplay tech path…');
    const result = await post('/api/tech-plan', {
      campaign_id: campaignId,
      playstyle: playstyle || 'auto',
      ascension: ascension || 'auto',
    });
    if (seq !== techPlanRequestSeq || state?.snapshot?.campaign?.id !== campaignId) return;
    if (result?.overview && state?.snapshot?.technology) {
      state.snapshot.technology.overview = result.overview;
      lastRenderKey = renderSignature(state);
      renderTech(state.snapshot);
    }
    setText('tech-route-status', '');
  } catch (error) {
    if (seq !== techPlanRequestSeq) return;
    setText('tech-route-status', error.message || 'Could not update gameplay tech path.');
  }
};
async function openTechRouteTarget(target) {
  const campaign = state?.snapshot?.campaign?.id;
  if (!target || !campaign) return;
  if (window.STELLARIS_WEB_MODE && window.STELLARIS_API?.openTechRouteModal) {
    setText('tech-route-status', '');
    window.STELLARIS_API.openTechRouteModal(target);
    return;
  }
  if (/Edg\//.test(navigator.userAgent) && !window.chrome?.webview) {
    const url = `/tech-route.html?campaign=${encodeURIComponent(campaign)}&target=${encodeURIComponent(target)}`;
    techRouteWindow = window.open(url, 'StellarisGuideTechRoute', 'popup=yes,width=1080,height=780');
    if (techRouteWindow) techRouteWindow.focus();
    else {
      const msg = 'The route window was blocked. Allow popups for this local Guide and try again.';
      setText('tech-route-status', msg);
      showNotice(msg);
    }
  } else {
    try {
      await post('/api/tech-route/open', {campaign_id:campaign, target});
      setText('tech-route-status', 'Technology route opened in Microsoft Edge.');
    } catch (error) {
      setText('tech-route-status', error.message);
      showNotice(error.message);
    }
  }
}
document.addEventListener('click', async event => {
  const codexBtn = event.target.closest('[data-codex-jump]');
  if (codexBtn) {
    if (typeof window.StellarisOpenCodex === 'function') {
      await window.StellarisOpenCodex(codexBtn.dataset.codexJump);
    }
    return;
  }
  const routeBtn = event.target.closest('[data-tech-route]');
  if (routeBtn) {
    await openTechRouteTarget(routeBtn.dataset.techRoute);
    return;
  }
  const fbBtn = event.target.closest('[data-card-rating]');
  if (fbBtn) {
    const row = fbBtn.closest('.card-feedback-row');
    if (!row) return;
    const statusEl = row.querySelector('.card-fb-status');
    const rev = Number(row.dataset.playbookRev);
    try {
      fbBtn.disabled = true;
      await post('/api/feedback', {
        rating: fbBtn.dataset.cardRating,
        reason: fbBtn.dataset.cardReason || '',
        view: activeView,
        card_key: row.dataset.cardKey || '',
        playbook_id: row.dataset.playbookId || '',
        playbook_rev: Number.isInteger(rev) && rev > 0 ? rev : undefined,
        local_only: true,
      });
      if (statusEl) statusEl.textContent = 'Saved locally';
      row.querySelectorAll('.card-fb-btn').forEach(b => b.classList.toggle('active', b === fbBtn));
    } catch (error) {
      if (statusEl) statusEl.textContent = error.message;
    } finally {
      fbBtn.disabled = false;
    }
  }
});
$('export-outcomes-btn')?.addEventListener('click', () => {
  const payload = {
    exported_at: new Date().toISOString(),
    campaign_id: state?.snapshot?.campaign?.id || null,
    save_version: state?.snapshot?.version || null,
    outcome_summary: state?.advice?.outcome_summary || {resolved: 0, active: 0, expired: 0, by_playbook: {}, records: []},
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], {type: 'application/json'});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  const safeId = String(payload.campaign_id || 'local').replace(/[^a-zA-Z0-9_-]/g, '') || 'local';
  a.download = `stellaris-guide-outcomes-${safeId}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showNotice('Exported local outcomes JSON.', 'success');
});
document.querySelectorAll('#empire-category-tabs button').forEach(button => button.addEventListener('click', () => {
  empireCategory = button.dataset.category;
  if (state?.snapshot) renderEmpiresView(state.snapshot);
}));
document.querySelectorAll('#galaxy-tabs button').forEach(button => button.addEventListener('click', () => {
  galaxyMetric = button.dataset.galaxyMetric;
  if (state?.snapshot) renderEmpires(state.snapshot);
}));
$('watchlist-prev').addEventListener('click', () => moveWatchlist(-1));
$('watchlist-next').addEventListener('click', () => moveWatchlist(1));
$('goals').addEventListener('click', async event => {
  const button = event.target.closest('[data-pin-goal]');
  const snapshot = state?.snapshot;
  if (!button || !snapshot) return;
  const goal = (state.advice?.goal_catalog || state.advice?.goals || []).find(item => item.key === button.dataset.pinGoal);
  if (!goal) return;
  const current = pinnedGoal(snapshot);
  try {
    const result = await post('/api/pin', {campaign_id:campaignPinId(snapshot), goal_key:current?.key === goal.key ? null : goal.key});
    state.pin = result.pin;
    renderMain(snapshot, state.advice || {});
  } catch (error) {
    showNotice(error.message);
    await fetchState();
  }
});
$('pin-notice').addEventListener('click', async event => {
  if (event.target.id !== 'clear-dormant-pin' || !state?.snapshot) return;
  try {
    const result = await post('/api/pin', {campaign_id:campaignPinId(state.snapshot), goal_key:null});
    state.pin = result.pin;
    renderMain(state.snapshot, state.advice || {});
  } catch (error) { showNotice(error.message); }
});
scheduleWatchlistAdvance();
$('open-empires').addEventListener('click', () => setView('empires'));
document.querySelectorAll('#trend-switch button').forEach(button => button.addEventListener('click', () => { trendMetric = button.dataset.metric; document.querySelectorAll('#trend-switch button').forEach(item => item.classList.toggle('active', item === button)); renderChart(state?.history || []); }));
$('history-toggle').addEventListener('click', () => {
  const opening = $('question-history').hidden;
  $('question-history').hidden = !opening;
  $('history-toggle').setAttribute('aria-expanded', String(opening));
});
$('history-content').addEventListener('click', event => {
  const button = event.target.closest('[data-history-section]');
  if (!button) return;
  const item = questionHistory[button.dataset.historySection]?.[Number(button.dataset.historyIndex)];
  if (!item) return;
  $('question').value = item.question;
  $('chat-hint').textContent = item.has_image && !attachedImage ? 'Attach a new screenshot with the camera before sending.' : defaultChatHint;
  updateCommandMenu(); closeQuestionHistory(); $('question').focus();
});
$('clear-history').addEventListener('click', async () => {
  if (!window.confirm('Clear saved question history on this PC?')) return;
  try { renderQuestionHistory(await post('/api/history/clear')); }
  catch (error) { addMessage(`Could not clear history: ${error.message}`, 'warning'); }
});
document.addEventListener('click', event => { if (!event.target.closest('.history-wrap')) closeQuestionHistory(); });
$('capture-btn').addEventListener('click', captureScreenshot);
$('remove-attachment').addEventListener('click', () => { attachedImage = null; renderAttachment(); });
$('close-screenshot').addEventListener('click', closeScreenshot);
$('screenshot-overlay').addEventListener('click', event => { if (event.target === $('screenshot-overlay')) closeScreenshot(); });
$('use-full-screenshot').addEventListener('click', () => useScreenshotRegion(true));
$('use-crop').addEventListener('click', () => useScreenshotRegion(false));
$('capture-canvas').addEventListener('pointerdown', event => {
  if (event.button !== 0) return;
  cropOrigin = cropPoint(event);
  updateCropSelection(cropOrigin);
  $('capture-canvas').setPointerCapture(event.pointerId);
});
$('capture-canvas').addEventListener('pointermove', event => { if (cropOrigin) updateCropSelection(cropPoint(event)); });
$('capture-canvas').addEventListener('pointerup', event => {
  if (cropOrigin) updateCropSelection(cropPoint(event));
  cropOrigin = null;
  if ($('capture-canvas').hasPointerCapture(event.pointerId)) $('capture-canvas').releasePointerCapture(event.pointerId);
});
$('capture-canvas').addEventListener('pointercancel', () => { cropOrigin = null; });
$('ask-form').addEventListener('submit', event => { event.preventDefault(); sendQuestion(); });
$('question').addEventListener('input', updateCommandMenu);
$('question').addEventListener('keydown', event => {
  if (event.key === 'Tab' && !$('command-menu').hidden) { event.preventDefault(); $('question').value = '/ask '; $('command-menu').hidden = true; }
  else if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); sendQuestion(); }
});
$('command-menu').querySelector('button').addEventListener('click', () => { $('question').value='/ask '; $('command-menu').hidden=true; $('question').focus(); });
$('refresh-btn').addEventListener('click', async () => { try { showNotice('Checking the save folder now…'); await post('/api/refresh'); await fetchState(); } catch (error) { showNotice(error.message); } });
const FEEDBACK_MAX_BYTES = 4 * 1024 * 1024;
const FEEDBACK_ALLOWED_EXT = /\.(png|jpe?g|webp|txt|sav)$/i;
function clearFeedbackAttachment() {
  const input = $('feedback-file');
  const preview = $('feedback-file-preview');
  const clearBtn = $('feedback-file-clear');
  if (input) input.value = '';
  if (preview) { preview.innerHTML = ''; preview.hidden = true; }
  if (clearBtn) clearBtn.hidden = true;
}
function readFeedbackFile(file) {
  return new Promise((resolve, reject) => {
    if (!FEEDBACK_ALLOWED_EXT.test(file.name || '')) {
      reject(new Error('Unsupported file type. Allowed: PNG, JPG, WebP, TXT, or SAV.')); return;
    }
    if (!file.size) {
      reject(new Error('Attached file is empty.')); return;
    }
    if (file.size > FEEDBACK_MAX_BYTES) {
      reject(new Error('Attachment is larger than 4 MB. Please attach a smaller image or file.')); return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || '');
      const comma = result.indexOf(',');
      if (comma < 0) { reject(new Error('Could not read the attached file.')); return; }
      resolve({name: file.name, type: file.type || 'application/octet-stream', size: file.size, data_base64: result.slice(comma + 1)});
    };
    reader.onerror = () => reject(new Error('Could not read the attached file.'));
    reader.readAsDataURL(file);
  });
}
$('feedback-file')?.addEventListener('change', () => {
  const file = $('feedback-file').files?.[0];
  const preview = $('feedback-file-preview');
  const clearBtn = $('feedback-file-clear');
  setText('feedback-error', '');
  if (!file) { clearFeedbackAttachment(); return; }
  if (!FEEDBACK_ALLOWED_EXT.test(file.name || '')) {
    clearFeedbackAttachment();
    setText('feedback-error', 'Unsupported file type. Allowed: PNG, JPG, WebP, TXT, or SAV.');
    return;
  }
  if (!file.size) {
    clearFeedbackAttachment();
    setText('feedback-error', 'Attached file is empty.');
    return;
  }
  if (file.size > FEEDBACK_MAX_BYTES) {
    clearFeedbackAttachment();
    setText('feedback-error', 'Attachment exceeds 4 MB limit.');
    return;
  }
  if (clearBtn) clearBtn.hidden = false;
  if (preview) {
    preview.hidden = false;
    preview.innerHTML = `<span>${esc(file.name)} (${number(file.size / 1024)} KB)</span>`;
    if (/^image\/(png|jpeg|webp)$/i.test(file.type)) {
      const reader = new FileReader();
      reader.onload = () => {
        if ($('feedback-file')?.files?.[0] !== file) return;
        const src = String(reader.result || '');
        if (!/^data:image\/(png|jpeg|webp);base64,/i.test(src)) return;
        const img = document.createElement('img');
        img.alt = 'Attachment preview';
        img.src = src;
        preview.prepend(img);
      };
      reader.readAsDataURL(file);
    }
  }
});
$('feedback-file-clear')?.addEventListener('click', clearFeedbackAttachment);
$('feedback-btn').addEventListener('click', () => {
  $('feedback-overlay').hidden = false;
  $('feedback-rating').value = '';
  document.querySelectorAll('[data-feedback-rating]').forEach(button => button.classList.remove('active'));
  $('feedback-error').textContent = '';
  clearFeedbackAttachment();
  const ghBox = $('feedback-gh-fallback');
  if (ghBox) ghBox.hidden = true;
});
$('close-feedback').addEventListener('click', () => $('feedback-overlay').hidden = true);
document.querySelectorAll('[data-feedback-rating]').forEach(button => button.addEventListener('click', () => {
  $('feedback-rating').value = button.dataset.feedbackRating;
  document.querySelectorAll('[data-feedback-rating]').forEach(item => item.classList.toggle('active', item === button));
}));
$('feedback-form').addEventListener('submit', async event => {
  event.preventDefault();
  setText('feedback-error', '');
  const submitBtn = $('feedback-submit');
  const origLabel = submitBtn ? submitBtn.textContent : 'Save feedback';
  try {
    const file = $('feedback-file')?.files?.[0];
    const attachment = file ? await readFeedbackFile(file) : null;
    if (submitBtn) { submitBtn.disabled = true; submitBtn.textContent = 'Sending…'; }
    const res = await post('/api/feedback', {
      rating: $('feedback-rating').value,
      reason: $('feedback-reason').value,
      comment: $('feedback-comment').value,
      view: activeView,
      attachment,
      website: $('feedback-hp')?.value || '',
    });
    if (res?.github_issue_url && /^https:\/\/github\.com\//.test(res.github_issue_url) && $('feedback-gh-fallback') && $('feedback-gh-link')) {
      $('feedback-gh-link').href = res.github_issue_url;
      $('feedback-gh-fallback').hidden = false;
      showNotice(res.message || 'Feedback saved locally. You can also submit via GitHub Issue.', 'success');
    } else {
      $('feedback-overlay').hidden = true;
      $('feedback-form').reset();
      clearFeedbackAttachment();
      showNotice(res?.message || 'Thanks — your feedback was saved on this PC.', 'success');
    }
  } catch (error) {
    setText('feedback-error', error.message);
  } finally {
    if (submitBtn) { submitBtn.disabled = false; submitBtn.textContent = origLabel; }
  }
});
$('settings-btn').addEventListener('click', openSettings);
$('close-settings').addEventListener('click', () => $('settings-overlay').hidden=true);
$('spoiler-toggle').addEventListener('change', async event => {
  if (event.target.checked) {
    event.target.checked = false;
    $('spoiler-ack').checked = false;
    $('spoiler-enable').disabled = true;
    $('spoiler-overlay').hidden = false;
    $('spoiler-ack').focus();
  } else {
    try { await post('/api/spoilers', {enable:false}); await fetchState(); }
    catch (error) { setText('settings-error', error.message); event.target.checked = true; }
  }
});
$('spoiler-ack').addEventListener('change', () => { $('spoiler-enable').disabled = !$('spoiler-ack').checked; });
function cancelSpoilerConsent() { $('spoiler-overlay').hidden = true; $('spoiler-toggle').checked = false; }
$('spoiler-cancel').addEventListener('click', cancelSpoilerConsent);
$('spoiler-overlay').addEventListener('click', event => { if (event.target === $('spoiler-overlay')) cancelSpoilerConsent(); });
$('spoiler-enable').addEventListener('click', async () => {
  if (!$('spoiler-ack').checked) return;
  $('spoiler-enable').disabled = true;
  try {
    await post('/api/spoilers', {enable:true, acknowledged:true, confirmation:'ENABLE SPOILERS'});
    $('spoiler-overlay').hidden = true;
    await fetchState();
  } catch (error) { setText('settings-error', error.message); $('spoiler-enable').disabled = false; }
});
$('close-capture-choice').addEventListener('click', () => { $('capture-choice-overlay').hidden = true; });
$('capture-choice-overlay').addEventListener('click', event => { if (event.target === $('capture-choice-overlay')) $('capture-choice-overlay').hidden = true; });
$('settings-overlay').addEventListener('click', event => { if (event.target === $('settings-overlay')) $('settings-overlay').hidden=true; });
$('provider').addEventListener('change', providerChanged);
$('browse-folder').addEventListener('click', async () => { try { const result=await post('/api/choose-folder'); if (result.folder) $('save-folder').value=result.folder; } catch(error) { setText('settings-error', error.message); } });
$('settings-form').addEventListener('submit', async event => { event.preventDefault(); setText('settings-error',''); try { await post('/api/config',{save_folder:$('save-folder').value,game_folder:$('game-folder').value,provider:$('provider').value,model:$('model').value,api_key:$('api-key').value}); $('settings-overlay').hidden=true; await fetchState(); } catch(error) { setText('settings-error',error.message); } });
$('quit-btn').addEventListener('click', async () => { try { await post('/api/quit'); document.body.innerHTML='<div style="padding:60px;color:#eef6fb;font-family:Segoe UI;background:#07111d;min-height:100vh"><h1>Stellaris Guide has closed.</h1><p>You can close this browser tab.</p></div>'; } catch(error) { setText('settings-error',error.message); } });
window.addEventListener('keydown', event => {
  if (event.key === 'Escape') { $('settings-overlay').hidden=true; closeQuestionHistory(); closeScreenshot(); }
});

fetchState().then(() => { if (token) fetchQuestionHistory(); });
setInterval(fetchState, 15000);

