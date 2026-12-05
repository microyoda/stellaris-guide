/* Stellaris 4.6 Wiki Knowledge Base & Pure-SVG Interactive Concept Graph. */
(() => {
  const WIKI_PREFIX = 'https://stellaris.paradoxwikis.com/';
  const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;
  const UNSAFE_URL_RE = /[\x00-\x20\x7f<>"'`\\]/;
  const EDGE_GROUP_META = {
    affects: {label: 'Affects / Driven by', color: '#58ded7'},
    unlocks: {label: 'Unlocks / Requires', color: '#9c91ff'},
    opposes: {label: 'Opposes / Countered', color: '#ff8588'},
    part_of: {label: 'Part of', color: '#e6b75f'},
  };
  const OPPOSING_ETHICS = {
    xenophobe: 'xenophile', xenophile: 'xenophobe',
    spiritualist: 'materialist', materialist: 'spiritualist',
    militarist: 'pacifist', pacifist: 'militarist',
    egalitarian: 'authoritarian', authoritarian: 'egalitarian',
  };

  let graphData = null;
  let loadPromise = null;
  let loadError = '';
  let lastSnapshot = null;
  let lastSnapshotSig = '';
  let activeCategory = 'all';
  let activeFocusId = 'xenophobe';
  let graphMode = 'neighborhood'; // 'neighborhood' | 'category'
  let searchQuery = '';
  let searchHighlight = -1;
  let historyTrail = ['xenophobe'];
  let enabledGroups = new Set(['affects', 'unlocks', 'opposes', 'part_of']);
  let outsideClickBound = false;

  const esc = value => String(value ?? '').replace(/[&<>'"]/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
  }[c]));

  function safeColor(val, fallback = '#58ded7') {
    return typeof val === 'string' && HEX_COLOR_RE.test(val.trim()) ? val.trim() : fallback;
  }

  function isSafeWikiUrl(url) {
    return typeof url === 'string' &&
      url.startsWith(WIKI_PREFIX) &&
      url.length > WIKI_PREFIX.length &&
      url.length <= 240 &&
      !UNSAFE_URL_RE.test(url);
  }

  function edgeGroupOf(edgeType, edgeTypesMap) {
    const meta = edgeTypesMap && typeof edgeTypesMap === 'object' ? edgeTypesMap[edgeType] : null;
    if (meta && EDGE_GROUP_META[meta.group]) return meta.group;
    if (edgeType === 'opposes' || edgeType === 'countered_by') return 'opposes';
    if (edgeType === 'unlocks' || edgeType === 'leads_to' || edgeType === 'requires') return 'unlocks';
    if (edgeType === 'part_of') return 'part_of';
    return 'affects';
  }

  function buildIndex(data) {
    const rawConcepts = Array.isArray(data?.concepts) ? data.concepts : [];
    const rawCategories = Array.isArray(data?.categories) ? data.categories : [];
    const edgeTypes = (data?.edge_types && typeof data.edge_types === 'object') ? data.edge_types : {};
    const categories = [];
    const catById = new Map();
    rawCategories.forEach(c => {
      if (!c || typeof c !== 'object') return;
      const id = String(c.id || '').trim();
      const label = String(c.label || '').trim();
      if (!id || !label || catById.has(id)) return;
      const clean = {id, label, color: safeColor(c.color)};
      categories.push(clean);
      catById.set(id, clean);
    });

    const concepts = [];
    const byId = new Map();
    rawConcepts.forEach(c => {
      if (!c || typeof c !== 'object') return;
      const id = String(c.id || '').trim();
      const title = String(c.title || '').trim();
      if (!id || !title || byId.has(id)) return;
      const clean = {
        ...c,
        id,
        title,
        category: String(c.category || '').trim(),
        summary: String(c.summary || '').trim(),
        aliases: Array.isArray(c.aliases) ? c.aliases.map(a => String(a || '').trim()).filter(Boolean) : [],
        mechanics: Array.isArray(c.mechanics) ? c.mechanics.map(m => String(m || '').trim()).filter(Boolean) : [],
        dlc: Array.isArray(c.dlc) ? c.dlc.map(d => String(d || '').trim()).filter(Boolean) : [],
        edges: Array.isArray(c.edges) ? c.edges.filter(e => e && typeof e === 'object') : [],
      };
      concepts.push(clean);
      byId.set(id, clean);
    });

    const incoming = new Map();
    concepts.forEach(c => incoming.set(c.id, []));
    concepts.forEach(src => {
      src.edges.forEach(e => {
        const target = String(e.to || '').trim();
        if (target && byId.has(target) && target !== src.id) {
          incoming.get(target).push({from: src.id, type: String(e.type || 'affects'), label: String(e.label || '')});
        }
      });
    });
    return {concepts, categories, edgeTypes, byId, catById, incoming};
  }

  function buildNeighborhood(data, focusId, activeGroups = null, {maxRadial = 12} = {}) {
    const idx = buildIndex(data);
    const focus = idx.byId.get(focusId) || idx.concepts[0] || null;
    if (!focus) return {focus: null, neighbors: [], allNeighbors: [], totalNeighbors: 0, links: []};

    const allowed = activeGroups instanceof Set ? activeGroups : new Set(['affects', 'unlocks', 'opposes', 'part_of']);
    const links = [];
    const neighborMap = new Map();

    const addNeighbor = (nodeId, direction, edgeType, label) => {
      const node = idx.byId.get(nodeId);
      if (!node || node.id === focus.id) return;
      const group = edgeGroupOf(edgeType, idx.edgeTypes);
      if (!allowed.has(group)) return;
      links.push({
        from: direction === 'out' ? focus.id : node.id,
        to: direction === 'out' ? node.id : focus.id,
        neighborId: node.id,
        direction,
        type: edgeType,
        group,
        color: EDGE_GROUP_META[group].color,
        label: label || edgeType.replaceAll('_', ' '),
      });
      if (!neighborMap.has(node.id)) {
        neighborMap.set(node.id, {node, direction, type: edgeType, group, label: label || edgeType.replaceAll('_', ' ')});
      }
    };

    focus.edges.forEach(e => addNeighbor(String(e.to || ''), 'out', String(e.type || 'affects'), String(e.label || '')));
    (idx.incoming.get(focus.id) || []).forEach(e => addNeighbor(e.from, 'in', e.type, e.label));

    const allNeighbors = Array.from(neighborMap.values());
    return {
      focus,
      neighbors: allNeighbors.slice(0, maxRadial),
      allNeighbors,
      totalNeighbors: allNeighbors.length,
      links,
    };
  }

  function computeSaveContext(concept, snapshot) {
    if (!concept || !snapshot || typeof snapshot !== 'object') return null;
    const cid = concept.id;
    const player = snapshot.player || {};
    const profile = player.profile || {};
    const planets = Array.isArray(snapshot.planets) ? snapshot.planets : [];
    const dlcSummary = snapshot.campaign?.dlc_summary || {};
    const activeDlcs = new Set(Array.isArray(dlcSummary.active_ids) ? dlcSummary.active_ids : []);
    const empire = String(snapshot.empire || 'Your empire');

    const rawEthics = Array.isArray(profile.ethics) ? profile.ethics : [];
    const prettyEthics = rawEthics.map(e => String(e).replace(/^ethic_/, '').replaceAll('_', ' ').replace(/\b\w/g, ch => ch.toUpperCase()));
    const baseEthics = new Set(rawEthics.map(e => String(e).replace(/^ethic_/, '').replace(/^fanatic_/, '').toLowerCase()));

    if (OPPOSING_ETHICS[cid]) {
      const opp = OPPOSING_ETHICS[cid];
      if (baseEthics.has(cid)) {
        return {level: 'info', text: `${empire} governs with ${prettyEthics.join(', ')} — ${concept.title} aligns with your governing doctrine.`};
      }
      if (baseEthics.has(opp)) {
        return {level: 'warn', text: `${empire} governs with ${prettyEthics.join(', ')} — rising ${concept.title} conflicts with your ${opp.charAt(0).toUpperCase() + opp.slice(1)} ethic and can reduce faction approval & Stability.`};
      }
      if (prettyEthics.length) {
        return {level: 'info', text: `${empire}'s governing ethics are ${prettyEthics.join(', ')}. Monitor Factions (F3) if ${concept.title} pops grow.`};
      }
    }
    if (cid === 'ethics' || cid === 'ethics_attraction' || cid === 'factions') {
      if (prettyEthics.length) {
        return {level: 'info', text: `${empire} governs with ${prettyEthics.join(', ')}. Check F3 → Factions to inspect current Ethics Attraction.`};
      }
      if (profile.is_gestalt) {
        return {level: 'info', text: `${empire} is a Gestalt Consciousness (no standard political Factions).`};
      }
    }
    if (cid === 'ideology') {
      const ig = snapshot.ideology_guide;
      if (ig?.enabled) {
        const s = typeof ig.strength === 'number' ? ` (Strength ${Math.round(ig.strength)})` : '';
        return {level: 'info', text: ig.founded
          ? `Willpower DLC active: your ${ig.term || 'Ideology'} is founded${s}. Switch to the Ideology tab to tune Tenets & Chambers.`
          : 'Willpower DLC active: your Ideology is not founded yet. Open the Ideology tab to plan your ethic path.'};
      }
      if (dlcSummary.known) {
        return {level: 'warn', text: 'Stellaris: Willpower DLC is not active in this save.'};
      }
    }
    if (cid === 'stability' && planets.length) {
      const low = planets.filter(p => typeof p?.stability === 'number' && p.stability < 50).sort((a, b) => a.stability - b.stability);
      return low.length
        ? {level: 'warn', text: `${low.length} colony/colonies below 50% Stability — lowest is ${low[0].name} at ${Math.round(low[0].stability)}%.`}
        : {level: 'info', text: `All ${planets.length} colonies in ${empire} are currently at ≥50% Stability.`};
    }
    if (cid === 'amenities' && planets.length) {
      const neg = planets.filter(p => typeof p?.free_amenities === 'number' && p.free_amenities < 0).sort((a, b) => a.free_amenities - b.free_amenities);
      return neg.length
        ? {level: 'warn', text: `${neg.length} colony/colonies have negative Amenities — worst is ${neg[0].name} (${neg[0].free_amenities.toFixed(1)}).`}
        : {level: 'info', text: `All ${planets.length} colonies currently have positive Free Amenities.`};
    }
    if (cid === 'crime' && planets.length) {
      const high = planets.filter(p => typeof p?.crime === 'number' && p.crime >= 30).sort((a, b) => b.crime - a.crime);
      return high.length
        ? {level: 'warn', text: `${high.length} colony/colonies at ≥30% Crime — highest is ${high[0].name} (${Math.round(high[0].crime)}%).`}
        : {level: 'info', text: `Crime is under 30% across all ${planets.length} colonies.`};
    }
    if (cid === 'empire_size' && typeof player.empire_size === 'number') {
      return {
        level: 'info',
        text: `${empire} is at Empire Size ${Math.round(player.empire_size)} across ${planets.length || player.colonies || 0} colonies${player.empire_size > 100 ? ' (above the 100 sprawl threshold)' : ' (no sprawl penalty yet)'}.`,
      };
    }
    if (cid === 'arkship' || cid === 'waystation') {
      return {
        level: 'info',
        text: profile.is_nomad
          ? `${empire} is running a Nomad Arkship campaign.`
          : `${empire} is a settled empire (Arkships & Waystations apply to Nomad saves).`,
      };
    }
    const reqDlc = Array.isArray(concept.dlc) ? concept.dlc : [];
    if (reqDlc.length && dlcSummary.known && !reqDlc.some(d => activeDlcs.has(d))) {
      const names = reqDlc.map(d => String(d).replaceAll('_', ' ').replace(/\b\w/g, ch => ch.toUpperCase())).join(' / ');
      return {level: 'warn', text: `${names} DLC is not listed as active in your current save.`};
    }
    return null;
  }

  function matchWikiConceptClient(query) {
    if (!graphData || !query) return null;
    const norm = String(query).replace(/^\s*\/ask\b\s*/i, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
    if (!norm) return null;
    const padded = ` ${norm} `;
    let best = null;
    let bestLen = 0;
    const idx = buildIndex(graphData);
    for (const c of idx.concepts) {
      const terms = [c.title, c.id.replaceAll('_', ' '), ...c.aliases];
      for (const t of terms) {
        const tn = String(t || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
        if (tn.length >= 4 && padded.includes(` ${tn} `) && tn.length > bestLen) {
          best = c;
          bestLen = tn.length;
        }
      }
    }
    return best ? {id: best.id, title: best.title, category: best.category, wiki_url: best.wiki_url} : null;
  }

  function shortTitle(title, maxLen = 19) {
    const str = String(title || '');
    return str.length <= maxLen ? str : `${str.slice(0, maxLen - 1)}…`;
  }

  function renderNeighborhoodSvg(idx) {
    const nb = buildNeighborhood(graphData, activeFocusId, enabledGroups);
    if (!nb.focus) return '<div class="empty" style="padding:40px">No concepts loaded yet.</div>';

    const W = 740;
    const H = 465;
    const cx = W / 2;
    const cy = H / 2;
    const rx = 250;
    const ry = 172;
    const focusCat = idx.catById.get(nb.focus.category);
    const focusColor = safeColor(focusCat?.color);

    const pos = new Map([[nb.focus.id, {x: cx, y: cy}]]);
    const count = nb.neighbors.length;
    nb.neighbors.forEach((item, i) => {
      const angle = (-Math.PI / 2) + (i * (Math.PI * 2) / Math.max(count, 1));
      pos.set(item.node.id, {
        x: Math.round(cx + Math.cos(angle) * rx),
        y: Math.round(cy + Math.sin(angle) * ry),
      });
    });

    const markers = Object.entries(EDGE_GROUP_META).map(([key, meta]) =>
      `<marker id="codex-arrow-${key}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="${meta.color}"/></marker>`
    ).join('');

    const visibleIds = new Set([nb.focus.id, ...nb.neighbors.map(n => n.node.id)]);
    const drawnPairs = new Set();
    const edgeMarkup = nb.links.filter(l => visibleIds.has(l.from) && visibleIds.has(l.to)).map(link => {
      const p1 = pos.get(link.from);
      const p2 = pos.get(link.to);
      if (!p1 || !p2) return '';
      const pairKey = [link.from, link.to].sort().join(':');
      const offsetCurve = drawnPairs.has(pairKey) ? 26 : 0;
      drawnPairs.add(pairKey);

      const dx = p2.x - p1.x;
      const dy = p2.y - p1.y;
      const dist = Math.hypot(dx, dy) || 1;
      const startPad = link.from === nb.focus.id ? 46 : 34;
      const endPad = link.to === nb.focus.id ? 49 : 38;
      const x1 = p1.x + (dx / dist) * startPad;
      const y1 = p1.y + (dy / dist) * startPad;
      const x2 = p2.x - (dx / dist) * endPad;
      const y2 = p2.y - (dy / dist) * endPad;
      const mx = (x1 + x2) / 2 - (dy / dist) * offsetCurve;
      const my = (y1 + y2) / 2 + (dx / dist) * offsetCurve;
      const d = offsetCurve ? `M ${x1.toFixed(1)} ${y1.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}`
                            : `M ${x1.toFixed(1)} ${y1.toFixed(1)} L ${x2.toFixed(1)} ${y2.toFixed(1)}`;
      const shortEdgeLabel = link.type.replaceAll('_', ' ');
      return `<g class="codex-edge"><path class="codex-edge-line" d="${d}" stroke="${safeColor(link.color)}" marker-end="url(#codex-arrow-${esc(link.group)})"><title>${esc(link.label)}</title></path><text class="codex-edge-label" x="${mx.toFixed(1)}" y="${(my - 4).toFixed(1)}" text-anchor="middle">${esc(shortEdgeLabel)}</text></g>`;
    }).join('');

    const neighborNodes = nb.neighbors.map(item => {
      const p = pos.get(item.node.id);
      const cat = idx.catById.get(item.node.category);
      const stroke = safeColor(cat?.color);
      return `<g class="codex-node" data-codex-node="${esc(item.node.id)}" tabindex="0" role="button" aria-label="Focus ${esc(item.node.title)}">
        <rect class="codex-node-shape" x="${p.x - 66}" y="${p.y - 22}" width="132" height="44" rx="11" fill="#0d1e30" stroke="${stroke}" stroke-width="1.6"/>
        <text class="codex-node-title" x="${p.x}" y="${p.y - 2}" text-anchor="middle">${esc(shortTitle(item.node.title, 18))}</text>
        <text class="codex-node-sub" x="${p.x}" y="${p.y + 13}" text-anchor="middle">${esc(cat?.label || item.node.category)}</text>
      </g>`;
    }).join('');

    const focusNode = `<g class="codex-node focus" data-codex-node="${esc(nb.focus.id)}" tabindex="0" role="button" aria-label="Focused concept ${esc(nb.focus.title)}">
      <circle cx="${cx}" cy="${cy}" r="52" fill="${focusColor}" opacity="0.12"/>
      <rect class="codex-node-shape" x="${cx - 84}" y="${cy - 28}" width="168" height="56" rx="14" fill="#132b42" stroke="${focusColor}" stroke-width="2.6"/>
      <text class="codex-node-title" x="${cx}" y="${cy - 3}" text-anchor="middle">${esc(shortTitle(nb.focus.title, 22))}</text>
      <text class="codex-node-sub" x="${cx}" y="${cy + 14}" text-anchor="middle">${esc(focusCat?.label || nb.focus.category)} · Focus</text>
    </g>`;

    const moreBadge = nb.totalNeighbors > nb.neighbors.length
      ? `<text class="codex-node-sub" x="${W - 14}" y="${H - 12}" text-anchor="end">+${nb.totalNeighbors - nb.neighbors.length} more links in Inspector</text>`
      : '';

    return `<svg class="codex-svg" viewBox="0 0 ${W} ${H}" role="group" aria-label="Interactive concept neighborhood graph for ${esc(nb.focus.title)}">
      <defs>${markers}</defs>
      ${edgeMarkup}
      ${neighborNodes}
      ${focusNode}
      ${moreBadge}
    </svg>`;
  }

  function renderCategoryMapSvg(idx) {
    const pool = activeCategory === 'all'
      ? [...idx.concepts].sort((a, b) => (b.edges.length + (idx.incoming.get(b.id)?.length || 0)) - (a.edges.length + (idx.incoming.get(a.id)?.length || 0))).slice(0, 18)
      : idx.concepts.filter(c => c.category === activeCategory);
    if (!pool.length) return '<div class="empty" style="padding:40px">No concepts in this category.</div>';

    const W = 740;
    const H = 465;
    const cols = pool.length <= 6 ? 3 : pool.length <= 12 ? 4 : 5;
    const rows = Math.ceil(pool.length / cols);
    const padX = 86;
    const padY = 58;
    const stepX = cols > 1 ? (W - padX * 2) / (cols - 1) : 0;
    const stepY = rows > 1 ? (H - padY * 2) / (rows - 1) : 0;

    const pos = new Map();
    pool.forEach((node, i) => {
      const r = Math.floor(i / cols);
      const c = i % cols;
      const stagger = (r % 2 === 1 && cols > 3) ? 14 : 0;
      pos.set(node.id, {
        x: Math.round(padX + c * stepX + stagger - (stagger && c === cols - 1 ? 14 : 0)),
        y: Math.round(padY + r * stepY),
      });
    });

    const inPool = new Set(pool.map(n => n.id));
    const lines = [];
    pool.forEach(src => {
      src.edges.forEach(e => {
        const target = String(e.to || '');
        if (!inPool.has(target)) return;
        const grp = edgeGroupOf(e.type, idx.edgeTypes);
        if (!enabledGroups.has(grp)) return;
        const p1 = pos.get(src.id);
        const p2 = pos.get(target);
        if (!p1 || !p2) return;
        const isFocusLink = src.id === activeFocusId || target === activeFocusId;
        lines.push(`<line class="codex-edge-line${isFocusLink ? '' : ' dim'}" x1="${p1.x}" y1="${p1.y}" x2="${p2.x}" y2="${p2.y}" stroke="${EDGE_GROUP_META[grp].color}"><title>${esc(src.title)} → ${esc(idx.byId.get(target)?.title || target)}: ${esc(e.label || e.type)}</title></line>`);
      });
    });

    const nodes = pool.map(node => {
      const p = pos.get(node.id);
      const cat = idx.catById.get(node.category);
      const isFocus = node.id === activeFocusId;
      const stroke = safeColor(cat?.color);
      return `<g class="codex-node${isFocus ? ' focus' : ''}" data-codex-node="${esc(node.id)}" tabindex="0" role="button" aria-label="Select ${esc(node.title)}">
        <rect class="codex-node-shape" x="${p.x - 62}" y="${p.y - 20}" width="124" height="40" rx="10" fill="${isFocus ? '#16354f' : '#0b1b2b'}" stroke="${stroke}" stroke-width="${isFocus ? 2.5 : 1.4}"/>
        <text class="codex-node-title" x="${p.x}" y="${p.y - 1}" text-anchor="middle">${esc(shortTitle(node.title, 16))}</text>
        <text class="codex-node-sub" x="${p.x}" y="${p.y + 12}" text-anchor="middle">${esc(cat?.label || node.category)}</text>
      </g>`;
    }).join('');

    const titleNote = activeCategory === 'all' ? 'Top 18 Hub Concepts across all 13 Wiki Categories' : `${idx.catById.get(activeCategory)?.label || activeCategory} (${pool.length} concepts)`;
    return `<svg class="codex-svg" viewBox="0 0 ${W} ${H}" role="group" aria-label="Category map: ${esc(titleNote)}">
      ${lines.join('')}
      ${nodes}
    </svg>`;
  }

  function renderSaveBoxHtml(focus) {
    const saveCtx = computeSaveContext(focus, lastSnapshot);
    if (!saveCtx) return '';
    return `<div class="codex-save-box${saveCtx.level === 'warn' ? ' warn' : ''}"><strong>Your Save Context</strong>${esc(saveCtx.text)}</div>`;
  }

  function renderInspector(idx) {
    const focus = idx.byId.get(activeFocusId) || idx.concepts[0];
    if (!focus) return '<div class="empty">Select a concept node to inspect its Wiki mechanics and connections.</div>';

    const cat = idx.catById.get(focus.category);
    const catColor = safeColor(cat?.color);
    const nb = buildNeighborhood(graphData, focus.id, new Set(['affects', 'unlocks', 'opposes', 'part_of']));
    const safeUrl = isSafeWikiUrl(focus.wiki_url) ? focus.wiki_url : `${WIKI_PREFIX}Stellaris_Wiki`;
    const dlcBadges = focus.dlc.map(d => `<span class="codex-badge dlc">DLC: ${esc(d.replaceAll('_', ' '))}</span>`).join('');

    const ingamePath = focus.ui_path
      ? `<strong>${esc(focus.ui_path)}</strong>${focus.hotkey ? `<span class="codex-hotkey">${esc(focus.hotkey)}</span>` : ''}${focus.in_game_action ? `<div style="margin-top:4px">${esc(focus.in_game_action)}</div>` : ''}`
      : esc(focus.in_game_action || 'Inspect directly in-game.');

    const neighborChips = nb.allNeighbors.length
      ? nb.allNeighbors.map(item => `<button type="button" class="codex-nb-chip" data-codex-node="${esc(item.node.id)}" data-codex-from="inspector" title="${esc(item.label)}">
          <span class="codex-nb-type ${esc(item.group)}">${esc(item.type.replaceAll('_', ' '))}</span>
          <span>${esc(item.node.title)}</span>
        </button>`).join('')
      : '<span class="empty">No direct links recorded.</span>';

    return `
      <div class="codex-inspector">
        <div class="codex-inspector-head">
          <div>
            <div class="codex-inspector-badges">
              <span class="codex-badge" style="border-color:${catColor}">${esc(cat?.label || focus.category)}</span>
              ${dlcBadges}
            </div>
            <h2>${esc(focus.title)}</h2>
          </div>
        </div>
        <p class="codex-summary">${esc(focus.summary)}</p>
        <div id="codex-save-slot">${renderSaveBoxHtml(focus)}</div>
        <div>
          <h3 class="codex-section-label">Key Stellaris 4.6 Mechanics</h3>
          <ul class="codex-mech-list">${focus.mechanics.map(m => `<li>${esc(m)}</li>`).join('')}</ul>
        </div>
        <div>
          <h3 class="codex-section-label">Where to Check In-Game</h3>
          <div class="codex-ingame">${ingamePath}</div>
        </div>
        <div class="codex-neighbors">
          <h3 class="codex-section-label">Connected Concepts (${nb.totalNeighbors}) — click to explore</h3>
          <div class="codex-neighbor-group">${neighborChips}</div>
        </div>
        <div class="codex-actions">
          <a class="codex-wiki-link" href="${esc(safeUrl)}" target="_blank" rel="noopener noreferrer">Open Stellaris Wiki Source ↗</a>
          <button type="button" class="codex-ask-btn" data-codex-ask="${esc(focus.title)}">Ask Campaign Guide</button>
        </div>
        <div class="codex-source-foot">Source: Official Stellaris Wiki (${esc(safeUrl)}) · Patch ${esc(graphData.baseline_release || '4.6')} reference.</div>
      </div>`;
  }

  function renderSearchDropdownHtml(idx) {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return {html: '', count: 0};
    const matches = idx.concepts.filter(c =>
      c.title.toLowerCase().includes(q) ||
      c.id.includes(q) ||
      c.aliases.some(a => a.toLowerCase().includes(q)) ||
      c.summary.toLowerCase().includes(q)
    ).slice(0, 12);
    if (!matches.length) {
      return {html: '<div class="empty" style="padding:10px;font-size:11px">No matching Stellaris concept found.</div>', count: 0};
    }
    const html = matches.map((c, i) => {
      const snip = c.summary.length > 74 ? `${c.summary.slice(0, 74)}…` : c.summary;
      const activeCls = i === searchHighlight ? ' style="background:#12293e;border-color:#2c5672"' : '';
      return `<button type="button" class="codex-search-item" data-codex-pick="${esc(c.id)}"${activeCls}>
        <div><strong>${esc(c.title)}</strong><small>${esc(snip)}</small></div>
        <span class="codex-cat-tag">${esc(idx.catById.get(c.category)?.label || c.category)}</span>
      </button>`;
    }).join('');
    return {html, count: matches.length};
  }

  function updateSearchDropdownInPlace(root, idx) {
    const resultsEl = root.querySelector('#codex-search-results');
    const clearBtn = root.querySelector('#codex-search-clear');
    const q = searchQuery.trim();
    if (clearBtn) clearBtn.hidden = !q;
    if (!resultsEl) return;
    if (!q) {
      resultsEl.innerHTML = '';
      resultsEl.hidden = true;
      searchHighlight = -1;
      return;
    }
    const {html, count} = renderSearchDropdownHtml(idx);
    if (searchHighlight >= count) searchHighlight = count - 1;
    resultsEl.innerHTML = html;
    resultsEl.hidden = false;
    resultsEl.querySelectorAll('[data-codex-pick]').forEach(btn => {
      btn.addEventListener('click', () => {
        searchQuery = '';
        searchHighlight = -1;
        focusConcept(btn.dataset.codexPick, {switchToNeighborhood: true});
      });
    });
  }

  function renderCodexView({restoreFocusSelector = null} = {}) {
    const root = typeof document !== 'undefined' ? document.getElementById('codex-dashboard') : null;
    if (!root) return;
    if (loadError) {
      root.innerHTML = `<article class="panel"><div class="empty" style="padding:28px;display:grid;gap:10px;justify-items:start">
        <span>Could not load Wiki Knowledge Graph: ${esc(loadError)}</span>
        <button id="codex-retry-btn" type="button" class="codex-ask-btn">Retry loading graph</button>
      </div></article>`;
      root.querySelector('#codex-retry-btn')?.addEventListener('click', () => {
        loadError = '';
        loadPromise = null;
        renderCodexView();
        ensureGraphLoaded().then(() => renderCodexView());
      });
      return;
    }
    if (!graphData) {
      root.innerHTML = '<article class="panel"><div class="empty" style="padding:30px">Loading Stellaris 4.6 Wiki Knowledge Graph…</div></article>';
      return;
    }

    const idx = buildIndex(graphData);
    if (!idx.byId.has(activeFocusId) && idx.concepts.length) {
      activeFocusId = idx.concepts[0].id;
    }
    const counts = new Map();
    idx.concepts.forEach(c => counts.set(c.category, (counts.get(c.category) || 0) + 1));

    const catPills = `<button type="button" class="codex-cat-pill${activeCategory === 'all' ? ' active' : ''}" data-codex-cat="all">All Concepts <b>${idx.concepts.length}</b></button>` +
      idx.categories.map(cat => `<button type="button" class="codex-cat-pill${activeCategory === cat.id ? ' active' : ''}" data-codex-cat="${esc(cat.id)}"><span class="cat-dot" style="background:${safeColor(cat.color)}"></span>${esc(cat.label)} <b>${counts.get(cat.id) || 0}</b></button>`).join('');

    const q = searchQuery.trim();
    const {html: searchDropdown} = renderSearchDropdownHtml(idx);

    const crumbs = historyTrail.filter(id => idx.byId.has(id)).map((id, i, arr) => {
      const node = idx.byId.get(id);
      const isCur = i === arr.length - 1;
      return `${i > 0 ? '<span class="codex-crumb-sep">→</span>' : ''}<button type="button" class="codex-crumb${isCur ? ' current' : ''}" data-codex-node="${esc(id)}">${esc(node.title)}</button>`;
    }).join('');

    const edgeLegend = Object.entries(EDGE_GROUP_META).map(([key, meta]) => {
      const on = enabledGroups.has(key);
      return `<button type="button" class="codex-edge-filter ${on ? 'active' : 'off'}" data-codex-edge-group="${esc(key)}" aria-pressed="${on}"><span class="leg-line" style="background:${meta.color}"></span>${esc(meta.label)}</button>`;
    }).join('');

    const svgHtml = graphMode === 'category' ? renderCategoryMapSvg(idx) : renderNeighborhoodSvg(idx);
    const activeCatLabel = activeCategory === 'all' ? 'All 13 Wiki Categories' : (idx.catById.get(activeCategory)?.label || activeCategory);

    root.innerHTML = `
      <div class="codex-toolbar">
        <div class="codex-toolbar-top">
          <div class="codex-search-wrap">
            <input id="codex-search-input" class="codex-search" type="search" aria-label="Search Stellaris concepts" value="${esc(searchQuery)}" placeholder="Search ${idx.concepts.length} Stellaris concepts (e.g., Xenophobia, Shroud, Holdings, L-Cluster)…" autocomplete="off">
            <button id="codex-search-clear" class="codex-search-clear" type="button" aria-label="Clear search"${q ? '' : ' hidden'}>×</button>
            <div id="codex-search-results" class="codex-search-results"${q ? '' : ' hidden'}>${searchDropdown}</div>
          </div>
          <div class="codex-mode-switch" role="tablist" aria-label="Graph view mode">
            <button type="button" role="tab" aria-selected="${graphMode === 'neighborhood'}" class="${graphMode === 'neighborhood' ? 'active' : ''}" data-codex-mode="neighborhood">Focus Neighborhood</button>
            <button type="button" role="tab" aria-selected="${graphMode === 'category'}" class="${graphMode === 'category' ? 'active' : ''}" data-codex-mode="category">Category Map</button>
          </div>
        </div>
        <div class="codex-cat-bar" role="group" aria-label="Wiki Concept Categories">${catPills}</div>
      </div>

      <div class="codex-grid">
        <article class="panel codex-graph-panel">
          <div class="panel-head">
            <div><span class="eyebrow">INTERACTION GRAPH</span><h2>${graphMode === 'category' ? esc(activeCatLabel) : esc(idx.byId.get(activeFocusId)?.title || 'Concept Graph')}</h2></div>
            <span class="tag">${idx.concepts.length} Wiki terms</span>
          </div>
          <div class="codex-breadcrumbs" aria-label="Exploration trail"><span>Trail:</span> ${crumbs}</div>
          <div class="codex-svg-stage">${svgHtml}</div>
          <div class="codex-legend">
            <div class="codex-legend-pills">${edgeLegend}</div>
            <span>Click any node to center &amp; inspect</span>
          </div>
        </article>
        <article class="panel">${renderInspector(idx)}</article>
      </div>`;

    bindCodexEvents(root, idx);
    if (restoreFocusSelector) {
      root.querySelector(restoreFocusSelector)?.focus?.();
    }
  }

  function focusConcept(conceptId, {switchToNeighborhood = false, fromInspector = false, keyboard = false} = {}) {
    if (!graphData || !conceptId) return;
    const idx = buildIndex(graphData);
    const target = idx.byId.get(conceptId);
    if (!target) return;
    activeFocusId = target.id;
    searchQuery = '';
    searchHighlight = -1;
    if (switchToNeighborhood) {
      graphMode = 'neighborhood';
    } else if (fromInspector && graphMode === 'category' && activeCategory !== 'all' && target.category !== activeCategory) {
      activeCategory = target.category;
    }
    const existingIdx = historyTrail.indexOf(target.id);
    if (existingIdx >= 0) historyTrail = historyTrail.slice(0, existingIdx + 1);
    else historyTrail = [...historyTrail, target.id].slice(-7);
    const safeSel = keyboard ? `.codex-node[data-codex-node="${target.id.replace(/[^a-z0-9_-]/gi, '')}"]` : null;
    renderCodexView({restoreFocusSelector: safeSel});
  }

  function bindCodexEvents(root, idx) {
    const searchInput = root.querySelector('#codex-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', event => {
        searchQuery = event.target.value;
        searchHighlight = -1;
        updateSearchDropdownInPlace(root, idx);
      });
      searchInput.addEventListener('keydown', event => {
        const items = Array.from(root.querySelectorAll('#codex-search-results [data-codex-pick]'));
        if (event.key === 'Escape') {
          searchQuery = '';
          searchHighlight = -1;
          searchInput.value = '';
          updateSearchDropdownInPlace(root, idx);
        } else if (event.key === 'ArrowDown' && items.length) {
          event.preventDefault();
          searchHighlight = (searchHighlight + 1) % items.length;
          updateSearchDropdownInPlace(root, idx);
        } else if (event.key === 'ArrowUp' && items.length) {
          event.preventDefault();
          searchHighlight = (searchHighlight <= 0 ? items.length - 1 : searchHighlight - 1);
          updateSearchDropdownInPlace(root, idx);
        } else if (event.key === 'Enter' && items.length) {
          event.preventDefault();
          const chosen = items[searchHighlight >= 0 ? searchHighlight : 0];
          if (chosen) focusConcept(chosen.dataset.codexPick, {switchToNeighborhood: true, keyboard: true});
        }
      });
    }
    root.querySelector('#codex-search-clear')?.addEventListener('click', () => {
      searchQuery = '';
      searchHighlight = -1;
      if (searchInput) { searchInput.value = ''; searchInput.focus(); }
      updateSearchDropdownInPlace(root, idx);
    });
    root.querySelectorAll('#codex-search-results [data-codex-pick]').forEach(btn => {
      btn.addEventListener('click', () => {
        focusConcept(btn.dataset.codexPick, {switchToNeighborhood: true});
      });
    });
    root.querySelectorAll('[data-codex-mode]').forEach(btn => {
      btn.addEventListener('click', () => {
        graphMode = btn.dataset.codexMode === 'category' ? 'category' : 'neighborhood';
        renderCodexView();
      });
    });
    root.querySelectorAll('[data-codex-cat]').forEach(btn => {
      btn.addEventListener('click', () => {
        activeCategory = btn.dataset.codexCat || 'all';
        searchQuery = '';
        searchHighlight = -1;
        if (activeCategory !== 'all') {
          const current = idx.byId.get(activeFocusId);
          if (!current || current.category !== activeCategory) {
            const firstInCat = idx.concepts.find(c => c.category === activeCategory);
            if (firstInCat) activeFocusId = firstInCat.id;
          }
          graphMode = 'category';
        }
        renderCodexView();
      });
    });
    root.querySelectorAll('[data-codex-edge-group]').forEach(btn => {
      btn.addEventListener('click', () => {
        const grp = btn.dataset.codexEdgeGroup;
        if (!EDGE_GROUP_META[grp]) return;
        if (enabledGroups.has(grp)) {
          if (enabledGroups.size > 1) enabledGroups.delete(grp);
        } else {
          enabledGroups.add(grp);
        }
        renderCodexView();
      });
    });
    root.querySelectorAll('[data-codex-node]').forEach(el => {
      const fromInspector = el.dataset.codexFrom === 'inspector';
      const activate = keyboard => focusConcept(el.dataset.codexNode, {
        switchToNeighborhood: graphMode === 'neighborhood',
        fromInspector,
        keyboard,
      });
      el.addEventListener('click', () => activate(false));
      el.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          activate(true);
        }
      });
    });
    root.querySelectorAll('[data-codex-ask]').forEach(btn => {
      btn.addEventListener('click', () => {
        const title = btn.dataset.codexAsk;
        if (typeof window !== 'undefined' && typeof window.StellarisAskText === 'function') {
          window.StellarisAskText(`What is ${title}?`);
          return;
        }
        const qBox = document.getElementById('question');
        const form = document.getElementById('ask-form');
        if (qBox && form) {
          qBox.value = `What is ${title}?`;
          form.dispatchEvent(new Event('submit', {cancelable: true, bubbles: true}));
        }
      });
    });
    if (!outsideClickBound && typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      outsideClickBound = true;
      document.addEventListener('click', event => {
        if (event.target?.closest?.('.codex-search-wrap')) return;
        const dd = document.getElementById('codex-search-results');
        if (dd && !dd.hidden) dd.hidden = true;
      });
    }
  }

  async function ensureGraphLoaded() {
    if (graphData) return graphData;
    if (!loadPromise) {
      loadError = '';
      loadPromise = (async () => {
        try {
          let payload = null;
          if (typeof window !== 'undefined' && window.STELLARIS_API?.getWikiGraph) {
            payload = await window.STELLARIS_API.getWikiGraph();
          } else if (typeof fetch === 'function') {
            const res = await fetch('/api/wiki-graph', {cache: 'no-store'});
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            payload = await res.json();
          }
          if (!payload || typeof payload !== 'object' || !Array.isArray(payload.concepts)) {
            throw new Error('Wiki Knowledge Graph data is invalid.');
          }
          graphData = payload;
          loadError = '';
          const badge = typeof document !== 'undefined' ? document.getElementById('codex-badge') : null;
          if (badge) badge.textContent = String(payload.concepts.length);
          return graphData;
        } catch (err) {
          loadPromise = null;
          loadError = String(err?.message || err || 'Unknown error');
          return null;
        }
      })();
    }
    return await loadPromise;
  }

  function snapshotSignature(snapshot) {
    if (!snapshot || typeof snapshot !== 'object') return 'none';
    const p = snapshot.player || {};
    const planets = Array.isArray(snapshot.planets) ? snapshot.planets : [];
    const lowCount = planets.filter(c => typeof c?.stability === 'number' && c.stability < 50).length;
    return [
      snapshot.empire || '',
      snapshot.date || '',
      p.empire_size ?? '',
      (p.profile?.ethics || []).join(','),
      lowCount,
      snapshot.ideology_guide?.enabled ? '1' : '0',
      snapshot.ideology_guide?.strength ?? '',
    ].join('|');
  }

  function renderCodex(snapshot, {force = false} = {}) {
    lastSnapshot = snapshot || null;
    const sig = snapshotSignature(lastSnapshot);
    const sigChanged = sig !== lastSnapshotSig;
    lastSnapshotSig = sig;
    const isCodexOpen = typeof document !== 'undefined' && document.body?.dataset?.view === 'codex';
    if (!isCodexOpen && !force) return;

    if (loadError && !force) {
      renderCodexView();
      return;
    }
    if (!graphData) {
      renderCodexView();
      ensureGraphLoaded().then(() => renderCodexView());
      return;
    }
    const root = typeof document !== 'undefined' ? document.getElementById('codex-dashboard') : null;
    if (!force && !sigChanged && root && root.innerHTML) return;
    // Preserve live typing in the search input during background autosave refreshes.
    const activeEl = typeof document !== 'undefined' ? document.activeElement : null;
    if (!force && activeEl && activeEl.id === 'codex-search-input') {
      const slot = document.getElementById('codex-save-slot');
      if (slot) {
        const idx = buildIndex(graphData);
        const focus = idx.byId.get(activeFocusId) || idx.concepts[0];
        if (focus) slot.innerHTML = renderSaveBoxHtml(focus);
      }
      return;
    }
    renderCodexView();
  }

  async function openCodexConcept(conceptId) {
    if (typeof window !== 'undefined' && typeof window.StellarisSetView === 'function') {
      window.StellarisSetView('codex', {skipCodexRender: true});
    }
    if (!graphData) renderCodexView();
    await ensureGraphLoaded();
    if (graphData && conceptId) {
      focusConcept(conceptId, {switchToNeighborhood: true});
    } else {
      renderCodexView();
    }
  }

  const api = {
    safeColor,
    isSafeWikiUrl,
    buildIndex,
    buildNeighborhood,
    computeSaveContext,
    matchWikiConceptClient,
    renderCodex,
    openCodexConcept,
    ensureGraphLoaded,
  };

  if (typeof window !== 'undefined') {
    window.renderCodex = renderCodex;
    window.StellarisOpenCodex = openCodexConcept;
    window.StellarisMatchWikiConcept = matchWikiConceptClient;
    window.StellarisCodex = api;
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
})();
