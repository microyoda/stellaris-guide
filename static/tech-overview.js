/* Research-slot presentation: Gameplay Tech Paths, Ascension overlay, scored cards, and dynamic T1-T5 gates. */
function renderTechOverview(snapshot) {
  const technology = snapshot.technology || {};
  const branches = technology.branches || {};
  const overview = technology.overview || {};
  const plan = overview.plan || null;
  const names = overview.labels || {};
  const icons = {physics:'⚛', society:'✥', engineering:'⚙'};
  const title = value => value.charAt(0).toUpperCase() + value.slice(1);
  const routeButton = (id, label, accessibleLabel=label) => id ? `<button type="button" class="research-route-link" data-tech-route="${esc(id)}" aria-label="${esc(accessibleLabel)}">${esc(label)} ↗</button>` : '';
  const isWeb = typeof window !== 'undefined' && Boolean(window.STELLARIS_WEB_MODE);
  const getEl = id => (typeof document !== 'undefined' && document.getElementById ? document.getElementById(id) : null);
  const techImg = id => !id ? '' : isWeb
    ? `<img hidden data-local-art-kind="technology" data-local-art-key="${esc(id)}" alt="">`
    : `<img src="/api/tech-icon?id=${encodeURIComponent(id)}" alt="">`;
  const techFallback = (area, id) => (typeof window !== 'undefined' && window.StellarisArt?.techSvg)
    ? window.StellarisArt.techSvg(area, id)
    : `<i>${icons[area]}</i>`;

  const milestoneBadge = m => {
    if (m.dlc_missing) return '<span class="m-badge blocked">DLC needed</span>';
    if (m.is_ascension && m.state !== 'researched' && m.state !== 'saved_option') return '<span class="m-badge asc">Ascension</span>';
    if (m.state === 'researched') return '<span class="m-badge done">Done ✓</span>';
    if (m.state === 'saved_option') return '<span class="m-badge cards">On Cards ★</span>';
    if (m.state === 'researching') return '<span class="m-badge researching">Researching ●</span>';
    if (m.state === 'blocked') return '<span class="m-badge blocked">Gate / Prereq</span>';
    return '<span class="m-badge next">Next</span>';
  };

  // Render Gameplay Path + Ascension Strategy Strip and Roadmap Panel when plan is available.
  const strategyEl = getEl('tech-strategy-strip');
  const roadmapEl = getEl('tech-roadmap-panel');
  if (strategyEl) {
    if (plan && plan.catalog) {
      const playstyles = plan.catalog.playstyles || [];
      const ascensions = plan.catalog.ascensions || [];
      const pillsHtml = playstyles.map(p => {
        const isDet = p.id === plan.detected_playstyle;
        const isAct = p.id === plan.active_playstyle;
        const toneCls = p.tone ? `tone-${esc(p.tone)}` : '';
        return `<button type="button" class="path-pill ${toneCls} ${isAct ? 'active' : ''}" data-tech-playstyle="${esc(p.id)}" title="${esc(isDet ? `Auto-detected: ${plan.detected_playstyle_reason || ''}` : p.label)}">${isDet ? '<span class="auto-dot"></span>' : ''}${esc(p.label)}${isDet ? ' <small>(Auto)</small>' : ''}</button>`;
      }).join('');
      const ascOptions = ascensions.map(a =>
        `<option value="${esc(a.id)}" ${a.id === plan.selected_ascension ? 'selected' : ''}>${esc(a.label)}</option>`
      ).join('');
      const signalPills = (plan.signals || []).map(s => `<span class="mini-pill ${esc(s.tone || '')}">${esc(s.label)}</span>`).join('');
      const ascSummary = plan.active_ascension && plan.active_ascension !== 'none'
        ? `<span class="mini-pill violet">Ascension: ${esc(plan.active_ascension_label || plan.active_ascension)}</span>`
        : '';
      strategyEl.hidden = false;
      strategyEl.innerHTML = `<div class="strategy-row"><div class="strategy-group"><span class="context-label">Gameplay Path</span>${pillsHtml}</div>`
        + `<div class="strategy-group"><span class="context-label">Ascension</span><select id="tech-ascension-select" class="ascension-select" aria-label="Ascension track">${ascOptions}</select></div></div>`
        + `<div class="strategy-row"><div class="strategy-group"><span class="context-label">Save Signals</span>${signalPills}${ascSummary}</div>`
        + `<div class="strategy-group"><span class="mini-pill">${esc(plan.detected_playstyle_reason || 'Auto-detected from save')}</span></div></div>`;
      strategyEl.querySelectorAll('[data-tech-playstyle]').forEach(btn => btn.addEventListener('click', () => {
        const clicked = btn.dataset.techPlaystyle;
        if (clicked === plan.detected_playstyle && plan.selected_playstyle === 'auto') return;
        const nextPs = clicked === plan.detected_playstyle ? 'auto' : clicked;
        if (typeof window !== 'undefined' && typeof window.StellarisSelectTechPlan === 'function') {
          window.StellarisSelectTechPlan(nextPs, plan.selected_ascension || 'auto');
        }
      }));
      const ascSel = strategyEl.querySelector('#tech-ascension-select');
      if (ascSel) ascSel.addEventListener('change', ev => {
        if (typeof window !== 'undefined' && typeof window.StellarisSelectTechPlan === 'function') {
          window.StellarisSelectTechPlan(plan.selected_playstyle || 'auto', ev.target.value);
        }
      });
    } else {
      strategyEl.hidden = true;
    }
  }
  if (roadmapEl) {
    if (plan && Array.isArray(plan.roadmap) && plan.roadmap.length) {
      const done = plan.progress?.done ?? 0;
      const total = plan.progress?.total ?? plan.roadmap.length;
      const ascSuffix = plan.active_ascension && plan.active_ascension !== 'none'
        ? ` + ${String(plan.active_ascension_label || plan.active_ascension).toUpperCase()}` : '';
      const blocker = plan.cross_blocker;
      roadmapEl.hidden = false;
      roadmapEl.innerHTML = `<div class="roadmap-head"><div><span class="eyebrow">GAMEPLAY ROADMAP · ${esc(String(plan.active_playstyle_label || 'Balanced').toUpperCase())}${esc(ascSuffix)}</span><h2>${esc(plan.title || 'Next milestones')}</h2><p>${esc(plan.description || '')}</p></div><span class="tag">${number(done)} / ${number(total)} milestones complete</span></div>`
        + `<div class="roadmap-track">${plan.roadmap.map(m => `<button type="button" class="milestone-card area-${esc(m.area || 'other')} state-${esc(m.state || 'unmet')}" data-tech-route="${esc(m.id)}"><div class="milestone-top"><span>${esc(m.area || 'tech')}${m.tier != null ? ` · T${esc(m.tier)}` : ''}</span>${milestoneBadge(m)}</div><strong>${esc(m.name)}</strong><small>${esc(m.why || '')}</small></button>`).join('')}</div>`
        + (blocker ? `<div class="cross-blocker-bar"><span><strong>Cross-Branch Alert:</strong> ${esc(blocker.text)}</span>${routeButton(blocker.target_id, `Inspect ${blocker.target_name || 'Route'}`, `Explore route for ${blocker.target_name || blocker.target_id}`)}</div>` : '');
    } else {
      roadmapEl.hidden = true;
    }
  }

  const card = area => {
    const branch = branches[area] || {};
    const currentId = branch.current_id || '';
    const currentName = names[currentId] || branch.current || 'Choose research in game';
    const alternatives = branch.alternative_ids || [];
    const scoredList = plan?.card_scores?.[area] || [];
    const scoredById = new Map(scoredList.map(item => [item.id, item]));
    const gate = overview.gates?.[area];
    const gateTier = gate?.tier ?? 2;
    const prevTier = gate?.prev_tier ?? (gateTier - 1);
    const gateLabel = !gate || gate.required == null ? 'Tier rule unavailable' :
      gate.status === 'unverified' ? (gate.required === 0 ? 'No base-game count needed · verify mods' : `Base-game count ${gate.display_count} / ${gate.required} · verify mods`) :
      gate.required === 0 ? `No Tier ${prevTier} count needed for Tier ${gateTier}` :
      gate.status === 'open' ? `Tier ${gateTier} open · ${gate.display_count} / ${gate.required}` :
      `Tier ${gateTier} needs ${gate.required - gate.count} more · ${gate.display_count} / ${gate.required}`;
    const gatePercent = gate?.required ? Math.min(100, 100 * gate.count / gate.required) : 0;
    const deckTip = plan?.tips?.[area] || '';

    return `<article class="research-slot ${area}">
      <div class="research-slot-head"><span class="research-area-icon">${icons[area]}</span><strong>${title(area)}</strong>${gate?.tier != null ? `<span class="slot-tier-tag">Frontier: Tier ${esc(gateTier)}</span>` : '<small>Research slot</small>'}</div>
      <div class="research-current"><span class="eyebrow">RESEARCHING NOW</span><div class="research-project">
        <span class="research-art">${techImg(currentId)}${techFallback(area, currentId)}</span>
        <div><strong>${esc(currentName)}</strong><small>${branch.progress_known ? `${number(branch.progress)} saved progress` : 'Progress not recorded'}${branch.started ? ` · since ${esc(branch.started)}` : ''}</small></div></div>
        <p>${esc(branch.trend?.observation || 'A completion estimate is not available from this save.')}</p>
        ${routeButton(currentId, 'See current route', `Explore route for ${currentName}`)}</div>
      <div class="research-options"><span class="eyebrow">YOUR CARDS RIGHT NOW <small>${alternatives.length} OPTIONS</small></span>
        ${alternatives.length ? alternatives.map((id, index) => {
          const scored = scoredById.get(id);
          const name = names[id] || scored?.name || branch.alternatives?.[index] || id;
          const legacySuggested = String(branch.alternatives?.[index] || name).toLowerCase() === String(branch.recommendation || '').toLowerCase();
          const suggested = scored ? Boolean(scored.recommended) : legacySuggested;
          const dilute = Boolean(scored?.dilute);
          const badgesHtml = scored?.badges?.length
            ? `<div class="card-badges">${scored.badges.map(b => `<span class="c-badge ${esc(b.kind || 'opt')}">${esc(b.label)}</span>`).join('')}</div>`
            : '';
          const subCopy = scored?.reason
            ? esc(scored.reason)
            : `${suggested ? 'Suggested for your current bottleneck · ' : ''}On your saved research cards`;
          const tierChip = scored?.tier != null ? `<span class="tier-chip">Tier ${esc(scored.tier)}</span>` : '';
          return `<div class="research-option ${suggested ? 'suggested' : ''} ${dilute ? 'dilute' : ''}"><span class="research-art">${techImg(id)}${techFallback(area, id)}</span>
            <div><strong>${esc(name)}</strong>${badgesHtml}<small>${subCopy}</small></div>
            ${tierChip ? `<div class="research-option-foot">${tierChip}${routeButton(id, 'Route', `Explore route for ${name}`)}</div>` : routeButton(id, 'Route', `Explore route for ${name}`)}</div>`;
        }).join('') : '<p class="research-empty">No alternatives could be read from this save. Check the in-game research screen.</p>'}</div>
      <button type="button" class="research-tier" data-tier-toggle="${area}" aria-expanded="false">
        <span>Next tier · ${title(area)} Tier ${esc(gateTier)}</span><strong>${esc(gateLabel)}</strong>
        <span class="research-tier-track"><i style="width:${gatePercent}%"></i></span></button>
      <div class="research-tier-detail" data-tier-detail="${area}" hidden>
        <p>${gate?.required === 0 ? `The installed base-game rule requires no Tier ${esc(prevTier)} research count for Tier ${esc(gateTier)}.` : `A tier gate counts researched Tier ${esc(prevTier)} ${area} technologies.`} A met gate does not guarantee a particular card will appear.${gate?.status === 'unverified' ? ' Mods may change this rule; verify it in game.' : ''}</p>
        ${gate?.completed?.length ? `<small>Recorded Tier ${esc(prevTier)} research: ${gate.completed.map(esc).join(', ')}</small>` : `<small>No completed Tier ${esc(prevTier)} names available.</small>`}
        ${gate?.on_cards?.length ? `<p>Tier ${esc(prevTier)} cards that may advance this gate:</p><div>${gate.on_cards.map(item => routeButton(item.id, item.name, `Explore route for ${item.name}`)).join('')}</div>` : ''}
        ${deckTip ? `<div class="tier-tip"><strong>Deck &amp; scientist tip:</strong> ${esc(deckTip)}</div>` : ''}
      </div>
    </article>`;
  };
  $('tech-branches').innerHTML = ['physics','society','engineering'].map(card).join('');
  if (typeof window !== 'undefined') window.StellarisLocalArt?.hydrate?.($('tech-branches'));
  $('tech-branches').querySelectorAll('.research-art img').forEach(img => {
    img.addEventListener('error', () => { img.hidden = true; });
  });
  $('tech-branches').querySelectorAll('[data-tier-toggle]').forEach(button => {
    button.addEventListener('click', () => {
      const detail = $('tech-branches').querySelector(`[data-tier-detail="${button.dataset.tierToggle}"]`);
      detail.hidden = !detail.hidden;
      button.setAttribute('aria-expanded', String(!detail.hidden));
    });
  });
}
