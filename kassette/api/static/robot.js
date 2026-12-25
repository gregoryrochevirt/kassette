/* kassette — vue graphique du robot : lecteurs, bras, emplacements, porte d'import / export.
   Les déplacements entre deux relevés (code-barres qui change de place) sont animés : une cartouche fantôme va de
   l'ancienne position à la nouvelle et le bras suit. */
(function () {
  'use strict';
  const K = window.K = window.K || {};
  const SFX = {LTO5: ['L5', 'LV'], LTO6: ['L6', 'LW'], LTO7: ['L7', 'LX'], LTO8: ['L8', 'LY'], LTO9: ['L9', 'LZ'], LTO10: ['LA', 'LH']};

  function kind(lib, bc) {
    const c = (lib.cartridges || []).find(x => x.barcode === bc);
    if (c) return c.type;
    return bc && bc.startsWith('CLN') ? 'clean' : 'data';
  }

  // légende : pour chaque type de cartouche présent dans la bibliothèque, un vrai code-barres (le premier de chaque
  // préfixe, préfixes séparés par une virgule) ; bibliothèque sans cartouche : suffixes LTO de la génération
  function legendItems(lib) {
    const sfx = SFX[lib.generation] || ['L9', 'LZ'];
    const carts = lib.cartridges || [];
    const out = [];
    [['data', 'legend_data', '…' + sfx[0]], ['worm', 'legend_worm', '…' + sfx[1]], ['clean', 'legend_clean', 'CLN…']]
      .forEach(([k, label, generic]) => {
        const ofType = carts.filter(c => c.type === k).map(c => c.barcode).sort();
        if (!carts.length) { out.push({type: k, label, samples: [generic]}); return; }
        if (!ofType.length) return;
        const byPrefix = {};
        ofType.forEach(bc => { const p = bc.replace(/\d.*$/, ''); if (!(p in byPrefix)) byPrefix[p] = bc; });
        out.push({type: k, label, samples: Object.values(byPrefix)});
      });
    return out;
  }
  K.legendItems = legendItems;

  // progression du démarrage d'une bibliothèque : null si rien ne démarre (démons arrêtés ou en échec)
  function startProgress(live) {
    if (!live || !live.units) return null;
    const states = Object.values(live.units);
    const running = states.filter(s => s === 'running').length;
    const starting = states.filter(s => ['start', 'start-pre', 'start-post', 'auto-restart', 'activating'].includes(s)).length;
    const fabStarting = ['start', 'start-pre', 'start-post', 'activating'].includes(live.fabrics_unit);
    if (!starting && !fabStarting && running < states.length) return null;
    if (!starting && !fabStarting && running === states.length && live.fabrics_unit === 'failed') return null;
    const fabrics = live.fabrics_unit === 'exited' || live.fabrics_unit === 'running';
    if (running === states.length && fabrics) return null;   // tout tourne : l'erreur affichée est la vraie
    return {running, expected: states.length, fabrics, done: running + (fabrics ? 1 : 0), total: states.length + 1};
  }
  K.startProgress = startProgress;

  function tape(lib, bc) {
    const el = document.createElement('span');
    el.className = 'tape ' + kind(lib, bc);
    el.textContent = bc;
    el.title = bc;
    return el;
  }

  // positions : clé « s<n> » (emplacement), « d<n> » (lecteur, 0..), « m<n> » (porte) → code-barres
  function positions(inv) {
    const p = {};
    if (!inv) return p;
    inv.slots.forEach(s => { if (s.full && s.barcode) p['s' + s.element] = s.barcode; });
    inv.drives.forEach(d => { if (d.full && d.barcode) p['d' + d.index] = d.barcode; });
    inv.map.forEach(m => { if (m.full && m.barcode) p['m' + m.element] = m.barcode; });
    return p;
  }

  K.robot = function (container, data, prev) {
    const t = K.t, lib = data.library, inv = data.live && data.live.inventory;
    container.innerHTML = '';
    const root = document.createElement('div');
    root.className = 'robot';
    if (!inv) {
      const prog = startProgress(data.live);
      if (prog) {
        // démarrage en cours : démons actifs sur attendus, puis export iSCSI
        root.innerHTML = '<p class="info"></p><progress></progress><p class="muted"></p>';
        root.querySelector('p').textContent = t('lib_starting');
        const bar = root.querySelector('progress');
        bar.max = prog.total; bar.value = prog.done;
        root.querySelector('.muted').textContent = t('lib_starting_detail', {r: prog.running, e: prog.expected,
          f: t(prog.fabrics ? 'lib_export_ready' : 'lib_export_pending')});
      } else {
        root.innerHTML = '<p class="warn"></p>';
        root.querySelector('p').textContent = t('robot_unavailable') + (data.live && data.live.error ? ' — ' + data.live.error : '');
      }
      container.appendChild(root);
      return positions(null);
    }
    const row = document.createElement('div');
    row.className = 'row';
    const left = document.createElement('div');
    left.style.flex = '1';
    // lecteurs
    const dz = document.createElement('div');
    dz.className = 'zone';
    dz.innerHTML = '<h4></h4><div class="drives"></div>';
    dz.querySelector('h4').textContent = t('drives') + ' (' + lib.generation + ')';
    inv.drives.forEach(d => {
      const el = document.createElement('div');
      el.className = 'drive';
      el.dataset.pos = 'd' + d.index;
      el.innerHTML = '<div class="head"><span></span><span class="led"></span></div><div class="mouth"></div>' +
        '<div class="muted" class="mt4"></div>';
      el.querySelector('.head span').textContent = t('drive') + ' ' + (d.index + 1);
      if (d.full) el.querySelector('.led').classList.add('on');
      if (d.full && d.barcode) el.querySelector('.mouth').appendChild(tape(lib, d.barcode));
      el.querySelector('.muted').textContent = d.full ? (t('loaded_from') + ' ' + (d.from_slot || '?')) : t('empty');
      dz.querySelector('.drives').appendChild(el);
    });
    left.appendChild(dz);
    // bras
    const rail = document.createElement('div');
    rail.className = 'rail';
    rail.innerHTML = '<div class="picker" title=""></div>';
    rail.querySelector('.picker').title = t('picker');
    left.appendChild(rail);
    // emplacements
    const sz = document.createElement('div');
    sz.className = 'zone';
    sz.innerHTML = '<h4></h4><div class="slots"></div>';
    const used = inv.slots.filter(s => s.full).length;
    sz.querySelector('h4').textContent = t('slots') + ' — ' + used + ' / ' + inv.slots.length;
    inv.slots.forEach(s => {
      const el = document.createElement('div');
      el.className = 'slot';
      el.dataset.pos = 's' + s.element;
      el.innerHTML = '<span class="num"></span>';
      el.querySelector('.num').textContent = s.element;
      if (s.full && s.barcode) el.appendChild(tape(lib, s.barcode));
      sz.querySelector('.slots').appendChild(el);
    });
    left.appendChild(sz);
    row.appendChild(left);
    // porte
    const mz = document.createElement('div');
    mz.className = 'zone';
    mz.innerHTML = '<h4></h4><div class="mapz"></div>';
    mz.querySelector('h4').textContent = t('map');
    inv.map.forEach(m => {
      const el = document.createElement('div');
      el.className = 'slot';
      el.dataset.pos = 'm' + m.element;
      el.innerHTML = '<span class="num"></span>';
      el.querySelector('.num').textContent = 'I/E ' + m.element;
      if (m.full && m.barcode) el.appendChild(tape(lib, m.barcode));
      mz.querySelector('.mapz').appendChild(el);
    });
    row.appendChild(mz);
    root.appendChild(row);
    const lg = document.createElement('div');
    lg.className = 'legend';
    legendItems(lib).forEach(it => {
      const s = document.createElement('span');
      it.samples.forEach(bc => {
        const tp = document.createElement('span');
        tp.className = 'tape ' + it.type;
        tp.textContent = bc;
        s.appendChild(tp);
      });
      s.append(' ' + t(it.label));
      lg.appendChild(s);
    });
    root.appendChild(lg);
    container.appendChild(root);

    const now = positions(inv);
    if (prev) animate(root, prev, now, lib);
    return now;
  };

  function animate(root, prev, now, lib) {
    const from = {};
    Object.entries(prev).forEach(([pos, bc]) => { from[bc] = pos; });
    const moves = [];
    Object.entries(now).forEach(([pos, bc]) => { if (from[bc] && from[bc] !== pos) moves.push([bc, from[bc], pos]); });
    if (!moves.length) return;
    const box = root.getBoundingClientRect();
    const picker = root.querySelector('.picker');
    const rail = root.querySelector('.rail');
    moves.forEach(([bc, a, b], i) => {
      const ea = root.querySelector('[data-pos="' + a + '"]');
      const eb = root.querySelector('[data-pos="' + b + '"]');
      if (!ea || !eb) return;
      const ra = ea.getBoundingClientRect(), rb = eb.getBoundingClientRect();
      const g = tape(lib, bc);
      g.classList.add('ghost');
      g.style.left = (ra.left - box.left + 6) + 'px';
      g.style.top = (ra.top - box.top + 6) + 'px';
      root.appendChild(g);
      const target = eb.querySelector('.tape');
      if (target) target.style.visibility = 'hidden';
      eb.classList.add('flash');
      setTimeout(() => {
        const rr = rail.getBoundingClientRect();
        picker.style.left = Math.max(0, Math.min(rr.width - 46, rb.left - rr.left + rb.width / 2 - 23)) + 'px';
        g.style.left = (rb.left - box.left + 6) + 'px';
        g.style.top = (rb.top - box.top + 6) + 'px';
      }, 60 + i * 120);
      setTimeout(() => {
        g.remove();
        if (target) target.style.visibility = '';
        eb.classList.remove('flash');
      }, 1100 + i * 120);
    });
  }
})();
