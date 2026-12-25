/* kassette — interface web (SPA sans dépendance). Routes : #/ (tableau de bord), #/libraries, #/library/<id>,
   #/journal, #/config, #/system. */
(function () {
  'use strict';
  const K = window.K = window.K || {};
  const t = K.t;
  const $ = (s, r) => (r || document).querySelector(s);
  const main = $('#main');
  let timer = null, robotPrev = {}, me = null;

  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') e.className = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (k === 'text') e.textContent = v;
      else e.setAttribute(k, v === true ? '' : v);
    });
    kids.flat().forEach(k => { if (k !== null && k !== undefined && k !== false) e.append(k.nodeType ? k : String(k)); });
    return e;
  }
  K.h = h;

  async function api(method, url, body) {
    const opt = {method, headers: {'X-Kassette-Lang': K.lang()}, credentials: 'same-origin'};
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    if (r.status === 401 && !url.startsWith('/api/login') && !url.startsWith('/api/setup')) { me = null; route(); throw new Error(t('session_expired')); }
    const ct = r.headers.get('content-type') || '';
    const data = ct.includes('json') ? await r.json() : await r.text();
    if (!r.ok) {
      let d = data && data.detail !== undefined ? data.detail : data;
      if (Array.isArray(d)) d = d.map(x => (x.loc || []).slice(1).join('.') + (K.lang() === 'fr' ? ' : ' : ': ') + x.msg).join('\n');
      throw new Error(typeof d === 'string' ? d : JSON.stringify(d));
    }
    return data;
  }
  K.api = api;

  function toast(msg, err) {
    const el = $('#toast');
    el.textContent = msg;
    el.className = 'toast' + (err ? ' err' : '');
    el.hidden = false;
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.hidden = true; }, err ? 9000 : 4500);
  }
  K.toast = toast;

  function modal(content, onclose) {
    const m = $('#modal'), b = $('#modal-body');
    b.innerHTML = '';
    b.append(content);
    m.hidden = false;
    const close = () => { m.hidden = true; b.innerHTML = ''; if (onclose) onclose(); };
    m.onclick = e => { if (e.target === m) close(); };
    return close;
  }

  function field(label, input) { return h('div', {}, h('label', {text: label}), input); }
  function inp(name, value, attrs) { return h('input', Object.assign({name, value: value === undefined ? '' : value}, attrs || {})); }
  function sel(name, options, value) {
    const s = h('select', {name});
    options.forEach(o => { const [v, l] = Array.isArray(o) ? o : [o, o]; s.append(h('option', {value: v, selected: String(v) === String(value)}, l)); });
    return s;
  }
  function form(el) {
    const d = {};
    el.querySelectorAll('[name]').forEach(i => {
      if (i.type === 'checkbox') d[i.name] = i.checked;
      else if (i.type === 'number') d[i.name] = i.value === '' ? null : Number(i.value);
      else d[i.name] = i.value;
    });
    return d;
  }
  function bytes(n) {
    if (n === null || n === undefined) return '—';
    const u = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    while (n >= 1000 && i < u.length - 1) { n /= 1000; i++; }
    return n.toLocaleString(K.lang(), {maximumFractionDigits: 1}) + ' ' + u[i];
  }
  function when(ts) { return new Date(ts * 1000).toLocaleString(K.lang()); }

  // ------------------------------------------------------------------ chrome
  const TABS = [['#/', 'dashboard'], ['#/libraries', 'libraries'], ['#/journal', 'journal'], ['#/config', 'configuration'], ['#/system', 'system'], ['#/ports', 'ports']];
  function chrome() {
    const nav = $('#tabs');
    nav.innerHTML = '';
    if (!me) return;
    const cur = location.hash || '#/';
    TABS.forEach(([href, key]) => {
      const on = href === '#/' ? cur === '#/' || cur === '' : cur.startsWith(href) || (key === 'libraries' && cur.startsWith('#/library'));
      nav.append(h('a', {href, class: on ? 'on' : ''}, t(key)));
    });
    $('#host').textContent = me.hostname;
    $('#logout').hidden = false;
  }
  function translateStatic() {
    document.querySelectorAll('[data-i18n]').forEach(e => { e.textContent = t(e.dataset.i18n); });
    document.querySelectorAll('[data-i18n-aria]').forEach(e => { e.setAttribute('aria-label', t(e.dataset.i18nAria)); });
    document.title = 'kassette — ' + t('appliance_title');
  }

  // ------------------------------------------------------------------ connexion et première installation
  async function loginPage() {
    const s = await api('GET', '/api/setup');
    $('#host').textContent = s.hostname;
    main.innerHTML = '';
    if (s.firstboot) {
      main.append(h('div', {class: s.firstboot.applied ? 'okbox' : 'warnbox login-note'},
        s.firstboot.applied ? t('firstboot_applied') + ' (' + s.firstboot.source + ')'
                            : t('firstboot_failed') + ' (' + s.firstboot.source + ') : ' + (s.firstboot.error || '')));
    }
    if (s.mode !== 'done') return setupPage(s);
    const f = h('form', {class: 'card login'},
      h('h1', {text: t('sign_in')}),
      field(t('username'), inp('username', s.username, {autocomplete: 'username', required: true})),
      field(t('password'), inp('password', '', {type: 'password', autocomplete: 'current-password', required: true})),
      field(t('totp_code'), inp('totp', '', {inputmode: 'numeric', autocomplete: 'one-time-code', pattern: '[0-9]{6}', required: true})),
      h('div', {class: 'actions', style: null}, h('button', {class: 'btn', type: 'submit'}, t('sign_in'))));
    f.onsubmit = async e => {
      e.preventDefault();
      try { await api('POST', '/api/login', form(f)); await start(); } catch (x) { toast(x.message, true); }
    };
    main.append(f);
  }

  function setupPage(s) {
    const f = h('form', {class: 'card login'},
      h('h1', {text: t('first_setup')}),
      h('p', {class: 'muted', text: s.mode === 'code' ? t('setup_code_help') : t('setup_password_help')}),
      s.mode === 'code' ? field(t('setup_code'), inp('code', '', {required: true, autocomplete: 'off'})) : '',
      field(t('username'), inp('username', s.username, {required: true})),
      field(t('password_12'), inp('password', '', {type: 'password', minlength: 12, required: true, autocomplete: 'new-password'})),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('next'))));
    f.onsubmit = async e => {
      e.preventDefault();
      try {
        const r = await api('POST', '/api/setup/start', form(f));
        const q = h('div', {class: 'qr'});
        if (r.qr) q.append(new DOMParser().parseFromString(r.qr, 'image/svg+xml').documentElement);
        const g = h('form', {class: 'card login'},
          h('h1', {text: t('totp_enroll')}), h('p', {class: 'muted', text: t('totp_enroll_help')}), q,
          h('p', {}, h('span', {class: 'secret', text: r.secret})),
          field(t('totp_code'), inp('totp', '', {inputmode: 'numeric', pattern: '[0-9]{6}', required: true})),
          h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('finish'))));
        g.onsubmit = async ev => {
          ev.preventDefault();
          try { await api('POST', '/api/setup/finish', form(g)); await start(); } catch (x) { toast(x.message, true); }
        };
        main.innerHTML = '';
        main.append(g);
      } catch (x) { toast(x.message, true); }
    };
    main.append(f);
  }

  // ------------------------------------------------------------------ tableau de bord
  async function dashboard() {
    const st = await api('GET', '/api/status');
    main.innerHTML = '';
    main.append(h('h1', {text: t('dashboard')}));
    const sys = st.system;
    const ip0 = (sys.addresses[0] || {}).address || '';
    const libs = st.libraries;
    const sessions = libs.reduce((n, l) => n + l.sessions.length, 0);
    const inis = libs.reduce((n, l) => n + l.library.initiators.length, 0);
    const drives = libs.reduce((n, l) => n + l.library.drives, 0);
    const running = Object.entries(st.units).filter(([u, s]) => /^vtl/.test(u) && s === 'running').length;
    const expected = libs.reduce((n, l) => n + 1 + l.library.drives, 0);
    const cards = h('div', {class: 'cards'});
    cards.append(h('div', {class: 'card'}, h('h2', {text: t('appliance')}), h('dl', {class: 'kv'},
      h('dt', {text: t('hostname')}), h('dd', {text: sys.hostname}),
      h('dt', {text: t('addresses')}), h('dd', {class: 'mono', text: sys.addresses.map(a => a.address).join(', ') || '—'}),
      h('dt', {text: t('version')}), h('dd', {text: 'kassette ' + st.version + ' · mhVTL ' + (st.mhvtl_version || '—')}),
      h('dt', {text: t('uptime')}), h('dd', {text: Math.floor(sys.uptime / 3600) + ' h ' + Math.floor(sys.uptime % 3600 / 60) + ' min'}),
      h('dt', {text: t('engine')}), h('dd', {class: running === expected ? 'ok' : 'warn', text: running + ' / ' + expected + ' ' + t('daemons_running')}))));
    const d = st.disk;
    cards.append(h('div', {class: 'card'}, h('h2', {text: t('cartridge_storage')}), h('dl', {class: 'kv'},
      h('dt', {text: t('path')}), h('dd', {class: 'mono', text: d.path}),
      h('dt', {text: t('used')}), h('dd', {text: bytes(d.used) + ' / ' + bytes(d.total)}),
      h('dt', {text: t('free')}), h('dd', {class: d.free / d.total < 0.1 ? 'danger' : '', text: bytes(d.free)}))));
    cards.append(h('div', {class: 'card'}, h('h2', {text: t('iscsi')}), h('dl', {class: 'kv'},
      h('dt', {text: t('portals')}), h('dd', {class: 'mono', text: st.portal.join(', ')}),
      h('dt', {text: t('base_name')}), h('dd', {class: 'mono', text: st.base_name}),
      h('dt', {text: t('sessions')}), h('dd', {class: sessions ? 'ok' : 'muted', text: String(sessions)}),
      st.fabrics_error ? h('dt', {text: t('error')}) : '', st.fabrics_error ? h('dd', {class: 'danger', text: st.fabrics_error}) : '')));
    // schéma vivant
    const sc = h('div', {class: 'schema'});
    cards.append(h('div', {class: 'card wide'}, h('h2', {text: t('live_schema')}), sc));
    const lt = h('table', {}, h('tr', {}, ...['library', 'profile', 'generation', 'drives', 'slots', 'cartridges', 'sessions'].map(k => h('th', {text: t(k)}))));
    libs.forEach(l => {
      const L = l.library;
      lt.append(h('tr', {}, h('td', {}, h('a', {href: '#/library/' + L.id, text: L.name})), h('td', {text: L.profile.toUpperCase()}),
        h('td', {text: L.generation}), h('td', {text: L.drives}), h('td', {text: L.slots + ' + ' + L.map_slots + ' I/E'}),
        h('td', {text: L.cartridges.length}), h('td', {class: l.sessions.length ? 'ok' : 'muted', text: l.sessions.length ? l.sessions.join(', ') : '0'})));
    });
    cards.append(h('div', {class: 'card wide'}, h('div', {class: 'bar'}, h('h2', {text: t('libraries')}), h('span', {class: 'spacer'}),
      h('button', {class: 'btn', onclick: () => newLibrary()}, t('new_library'))), libs.length ? lt : h('p', {class: 'muted', text: t('no_library')})));
    main.append(cards);
    const inis_all = libs.flatMap(l => l.library.initiators.map(i => i.iqn));
    const v = {
      url: 'https://' + (ip0.split('/')[0] || location.host) + '/',
      ini: t('sc_allowed_ini', {n: inis}),
      sess: [t('sc_open_sessions', {n: sessions}), sessions ? 'ks-ok' : 'ks-warn'],
      portal: st.portal.join(', '),
      app: sys.hostname + ' · ' + (ip0.split('/')[0] || '') + ' · version ' + st.version,
      tgt: t('sc_targets', {t: libs.length, l: libs.length + drives}),
      daemons: [t('sc_daemons', {l: libs.length, d: drives, r: running, e: expected}), running === expected ? 'ks-ok' : 'ks-warn'],
      disk: t('sc_disk', {u: bytes(d.used), t: bytes(d.total)}),
    };
    for (let i = 0; i < 4; i++) v['iqn' + i] = inis_all[i] || '';
    K.schemaArchitecture(sc, v);
    timer = setTimeout(() => route(true), 10000);
  }

  // ------------------------------------------------------------------ bibliothèques
  async function libraries() {
    const st = await api('GET', '/api/status');
    main.innerHTML = '';
    main.append(h('div', {class: 'bar'}, h('h1', {text: t('libraries')}), h('span', {class: 'spacer'}),
      h('button', {class: 'btn', onclick: () => newLibrary()}, t('new_library'))));
    if (!st.libraries.length) { main.append(h('p', {class: 'muted', text: t('no_library')})); return; }
    const c = h('div', {class: 'cards libs-list'});
    st.libraries.forEach(l => {
      const L = l.library, inv = l.live.inventory;
      const full = inv ? inv.slots.filter(s => s.full).length : '—';
      c.append(h('div', {class: 'card'}, h('h2', {}, h('a', {href: '#/library/' + L.id, text: L.name})), h('dl', {class: 'kv'},
        h('dt', {text: t('model')}), h('dd', {text: (L.profile === 'ibm' ? 'IBM 03584L32 (TS3500)' : t('generic_changer')) + ' · ' + L.generation}),
        h('dt', {text: t('drives')}), h('dd', {text: L.drives + ' × IBM ULT3580'}),
        h('dt', {text: t('slots')}), h('dd', {text: full + ' / ' + L.slots + ' · I/E ' + L.map_slots}),
        h('dt', {text: t('target')}), h('dd', {class: 'mono', text: l.target}),
        h('dt', {text: t('sessions')}), h('dd', {class: l.sessions.length ? 'ok' : 'muted', text: l.sessions.join(', ') || '0'}))));
    });
    main.append(c);
  }

  function initiatorRows(list) {
    const box = h('div', {});
    const add = (i) => {
      const row = h('div', {class: 'grid3 ini'},
        field(t('initiator_iqn'), inp('iqn', i ? i.iqn : '', {placeholder: 'iqn.1991-05.com.microsoft:veeam01'})),
        field(t('chap_user'), inp('chap_user', i && i.chap_user ? i.chap_user : '', {placeholder: t('automatic')})),
        h('div', {}, h('label', {text: ' '}), h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'chap', checked: !i || !!i.chap_user}), t('chap_required')),
          h('button', {class: 'link', type: 'button', style: null, onclick: () => row.remove()}, t('remove'))));
      box.append(row);
    };
    (list || []).forEach(add);
    const btn = h('button', {class: 'btn secondary', type: 'button', onclick: () => add(null)}, t('add_initiator'));
    return [box, btn, () => Array.from(box.querySelectorAll('.ini')).map(r => {
      const d = form(r);
      return {iqn: d.iqn.trim(), chap: d.chap, chap_user: d.chap_user.trim() || null};
    }).filter(x => x.iqn)];
  }

  function newLibrary() {
    const [rows, addBtn, getInis] = initiatorRows([]);
    const f = h('form', {},
      h('h2', {text: t('new_library')}),
      h('div', {class: 'grid2'},
        field(t('name'), inp('name', 'lib' + Math.floor(Math.random() * 90 + 10), {pattern: '[a-z][a-z0-9-]{0,30}', required: true})),
        field(t('profile'), sel('profile', [['ibm', t('profile_ibm')], ['generic', t('profile_generic')]], 'ibm')),
        field(t('generation'), sel('generation', ['LTO5', 'LTO6', 'LTO7', 'LTO8', 'LTO9', 'LTO10'], 'LTO9')),
        field(t('drives'), inp('drives', 2, {type: 'number', min: 1, max: 8})),
        field(t('slots'), inp('slots', 24, {type: 'number', min: 4, max: 500})),
        field(t('map_slots'), inp('map_slots', 4, {type: 'number', min: 1, max: 16})),
        field(t('capacity_mb'), inp('capacity_mb', 51200, {type: 'number', min: 100})),
        field(t('compression'), sel('compression', ['zstd', 'lz4', 'lzo', 'zlib', ['off', t('off')]], 'zstd')),
        field(t('barcode_prefix'), inp('barcode_prefix', 'KAS', {pattern: '[A-Z]{1,5}'})),
        field(t('barcode_start'), inp('barcode_start', 1, {type: 'number', min: 0})),
        field(t('cartridges'), inp('cartridges', 10, {type: 'number', min: 0, max: 500})),
        field(t('cleaning'), inp('cleaning', 1, {type: 'number', min: 0, max: 10}))),
      h('h3', {text: t('initiators')}), h('p', {class: 'muted', text: t('initiators_help')}), rows, addBtn,
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')),
        h('button', {class: 'btn', type: 'submit'}, t('create'))));
    const close = modal(f);
    f.onsubmit = async e => {
      e.preventDefault();
      const d = form(f);
      ['iqn', 'chap', 'chap_user'].forEach(k => delete d[k]);
      d.initiators = getInis();
      const b = f.querySelector('button[type=submit]');
      b.disabled = true;
      b.textContent = t('working');
      try {
        const r = await api('POST', '/api/libraries', d);
        close();
        showChap(r.chap_created);
        location.hash = '#/libraries';
        route();
        toast(t('library_created'));
      } catch (x) { b.disabled = false; b.textContent = t('create'); toast(x.message, true); }
    };
  }

  function showChap(list) {
    if (!list || !list.length) return;
    const tb = h('table', {}, h('tr', {}, h('th', {text: t('initiator_iqn')}), h('th', {text: t('chap_user')}), h('th', {text: t('chap_secret')})));
    list.forEach(c => tb.append(h('tr', {}, h('td', {class: 'mono', text: c.iqn}), h('td', {class: 'mono', text: c.chap_user}), h('td', {}, h('span', {class: 'secret', text: c.secret})))));
    const close = modal(h('div', {}, h('h2', {text: t('chap_created')}), h('p', {class: 'muted', text: t('chap_created_help')}), tb,
      h('div', {class: 'actions'}, h('button', {class: 'btn', onclick: () => close()}, t('close')))));
  }

  function askTotp(title, extra, cb) {
    const f = h('form', {}, h('h2', {text: title}), extra || '', field(t('totp_code'), inp('totp', '', {inputmode: 'numeric', pattern: '[0-9]{6}', required: true})),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')), h('button', {class: 'btn', type: 'submit'}, t('confirm'))));
    const close = modal(f);
    f.onsubmit = async e => {
      e.preventDefault();
      const b = f.querySelector('button[type=submit]');
      b.disabled = true;
      try { await cb(form(f)); close(); } catch (x) { b.disabled = false; toast(x.message, true); }
    };
  }

  async function library(id, soft) {
    const d = await api('GET', '/api/libraries/' + id + '/live');
    const L = d.library;
    if (!soft || !$('#robot')) {
      main.innerHTML = '';
      robotPrev[id] = null;
      main.append(h('div', {class: 'bar'}, h('h1', {text: t('library') + ' ' + L.name}), h('span', {class: 'spacer'}),
        h('button', {class: 'btn secondary', onclick: () => mapDialog(L, 'insert')}, t('map_insert')),
        h('button', {class: 'btn secondary', onclick: () => mapDialog(L, 'remove')}, t('map_remove')),
        h('button', {class: 'btn secondary', onclick: () => addCartridges(L)}, t('add_cartridges')),
        h('button', {class: 'btn secondary', onclick: () => editLibrary(L)}, t('modify')),
        h('button', {class: 'btn danger', onclick: () => deleteLibrary(L)}, t('delete'))));
      const cards = h('div', {class: 'cards'});
      cards.append(h('div', {class: 'card wide'}, h('h2', {text: t('robot_view')}), h('div', {id: 'robot'})));
      cards.append(h('div', {class: 'card'}, h('h2', {text: t('identity')}), h('dl', {class: 'kv', id: 'lib-id'})));
      cards.append(h('div', {class: 'card'}, h('h2', {text: t('iscsi_export')}), h('div', {id: 'lib-iscsi'})));
      cards.append(h('div', {class: 'card wide'}, h('h2', {text: t('schema_library')}), h('div', {class: 'schema', id: 'lib-schema'})));
      cards.append(h('div', {class: 'card wide'}, h('h2', {text: t('cartridges')}), h('div', {id: 'lib-carts'})));
      main.append(cards);
    }
    robotPrev[id] = K.robot($('#robot'), d, robotPrev[id]);
    const inv = d.live.inventory;
    const idl = $('#lib-id');
    idl.innerHTML = '';
    [[t('changer'), (L.profile === 'ibm' ? 'IBM 03584L32' : 'KASSETTE VTL') + ' · ' + t('serial') + ' ' + L.serial + 'L0'],
     [t('drives'), L.drives + ' × IBM ' + ({LTO5: 'ULT3580-TD5', LTO6: 'ULT3580-TD6', LTO7: 'ULT3580-TD7', LTO8: 'ULT3580-TD8', LTO9: 'ULT3580-TD9', LTO10: 'ULT3580-TDA'})[L.generation]],
     [t('generation'), L.generation], [t('capacity_mb'), L.capacity_mb.toLocaleString(K.lang()) + ' MB'],
     [t('compression'), L.compression], [t('mhvtl_id'), String(L.id)]].forEach(([k, v]) => idl.append(h('dt', {text: k}), h('dd', {text: v})));
    const isc = $('#lib-iscsi');
    isc.innerHTML = '';
    const ex = d.export || {};
    isc.append(h('dl', {class: 'kv'}, h('dt', {text: t('target')}), h('dd', {class: 'mono', text: ex.wwn || '—'}),
      h('dt', {text: t('state')}), h('dd', {class: ex.enabled ? 'ok' : 'warn', text: ex.enabled ? t('exported') : t('not_exported')}),
      h('dt', {text: 'LUN'}), h('dd', {text: (ex.luns || []).map(l => l.lun + ' → ' + l.backstore).join(', ') || '—'})));
    const it = h('table', {}, h('tr', {}, h('th', {text: t('initiator_iqn')}), h('th', {text: 'CHAP'}), h('th', {text: t('session')})));
    L.initiators.forEach(i => {
      const e = (ex.initiators || []).find(x => x.name === i.iqn) || {};
      it.append(h('tr', {}, h('td', {class: 'mono', text: i.iqn}), h('td', {class: 'mono', text: i.chap_user || t('none')}),
        h('td', {class: e.logged_in ? 'ok' : 'muted', text: e.logged_in ? t('connected') : t('disconnected')})));
    });
    isc.append(it, h('p', {}, h('button', {class: 'btn secondary', onclick: () => askTotp(t('reveal_chap'), null, async v => {
      const r = await api('POST', '/api/libraries/' + L.id + '/chap', v);
      showChap(r.initiators.filter(x => x.secret));
    })}, t('reveal_chap'))));
    const drivesFull = inv ? inv.drives.filter(x => x.full) : [];
    const vals = {
      sees1: t('sc_sees_changer'),
      sees2: t('sc_sees_drives', {n: L.drives}),
      target: ex.wwn ? '…:' + ex.wwn.split(':').pop() : '—', luns: t('sc_luns', {n: L.drives}),
      acl: t('sc_acl', {n: L.initiators.length}) + (L.initiators.some(i => i.chap_user) ? ', CHAP' : ''),
      sess: [t('sc_sessions', {n: d.sessions.length}), d.sessions.length ? 'ks-ok' : 'ks-warn'],
      libname: t('sc_libname', {n: L.name, m: L.profile === 'ibm' ? 'IBM 03584L32' : 'KASSETTE VTL'}),
      libshape: t('sc_libshape', {g: L.generation, s: L.slots, m: L.map_slots}),
      slots: inv ? t('sc_slots', {f: inv.slots.filter(s => s.full).length, s: inv.slots.length}) : '—',
      bcs: t('sc_barcodes', {b: L.cartridges.slice(0, 3).map(c => c.barcode).join(', ') + (L.cartridges.length > 3 ? ' …' : '')}),
    };
    for (let i = 0; i < 4; i++) {
      const dr = inv && inv.drives[i];
      vals['drive' + i] = i < L.drives ? true : null;
      vals['led' + i] = [true, dr && dr.full ? 'ks-led' : 'ks-off'];
      vals['dbc' + i] = dr && dr.full ? (dr.barcode || '') : '';
    }
    K.schemaLibrary($('#lib-schema'), vals);
    const ct = h('table', {}, h('tr', {}, ...['barcode', 'type', 'location', 'disk_used', ''].map(k => h('th', {text: k ? t(k) : ''}))));
    const loc = {};
    if (inv) {
      inv.slots.forEach(s => { if (s.barcode) loc[s.barcode] = t('slot') + ' ' + s.element; });
      inv.drives.forEach(x => { if (x.barcode) loc[x.barcode] = t('drive') + ' ' + (x.index + 1); });
      inv.map.forEach(m => { if (m.barcode) loc[m.barcode] = t('map') + ' ' + m.element; });
    }
    L.cartridges.slice().sort((a, b) => a.barcode.localeCompare(b.barcode)).forEach(c => {
      ct.append(h('tr', {}, h('td', {class: 'mono', text: c.barcode}), h('td', {text: t('type_' + c.type)}),
        h('td', {text: loc[c.barcode] || t('outside')}), h('td', {text: bytes(d.media[c.barcode])}),
        h('td', {}, h('button', {class: 'link', onclick: () => deleteCartridge(L, c.barcode)}, t('delete')))));
    });
    const cc = $('#lib-carts');
    cc.innerHTML = '';
    cc.append(ct);
    timer = setTimeout(() => route(true), 3000);
  }

  function mapDialog(L, mode) {
    const f = h('form', {}, h('h2', {text: mode === 'insert' ? t('map_insert') : t('map_remove')}),
      h('p', {class: 'muted', text: mode === 'insert' ? t('map_insert_help') : t('map_remove_help')}),
      mode === 'insert' ? h('div', {class: 'grid2'}, field(t('barcode'), inp('barcode', '', {pattern: '[A-Z0-9]{1,12}', placeholder: 'KAS050' + ({LTO5: 'L5', LTO6: 'L6', LTO7: 'L7', LTO8: 'L8', LTO9: 'L9', LTO10: 'LA'})[L.generation], required: true})),
        field(t('type'), sel('kind', [['data', t('type_data')], ['worm', t('type_worm')], ['clean', t('type_clean')]], 'data'))) :
        field(t('barcode_optional'), inp('barcode', '', {pattern: '[A-Z0-9]{0,12}'})),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')), h('button', {class: 'btn', type: 'submit'}, t('confirm'))));
    const close = modal(f);
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      const url = '/api/libraries/' + L.id + '/map';
      try {
        await api('POST', url, {action: 'open'});
        if (mode === 'insert') await api('POST', url, {action: 'load', barcode: v.barcode.trim(), kind: v.kind});
        else await api('POST', url, {action: 'empty', barcode: v.barcode.trim() || null});
        await api('POST', url, {action: 'close'});
        close();
        toast(mode === 'insert' ? t('map_inserted') : t('map_removed'));
        route(true);
      } catch (x) {
        try { await api('POST', url, {action: 'close'}); } catch (y) { /* porte déjà fermée */ }
        toast(x.message, true);
      }
    };
  }

  function addCartridges(L) {
    const f = h('form', {}, h('h2', {text: t('add_cartridges')}), h('p', {class: 'muted', text: t('add_cartridges_help')}),
      h('div', {class: 'grid2'}, field(t('barcode_prefix'), inp('prefix', 'KAS', {pattern: '[A-Z]{1,5}'})),
        field(t('barcode_start'), inp('start', 100, {type: 'number', min: 0})), field(t('count'), inp('count', 5, {type: 'number', min: 1, max: 500})),
        field(t('type'), sel('kind', [['data', t('type_data')], ['worm', t('type_worm')], ['clean', t('type_clean')]], 'data'))),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'force'}), t('force_restart')),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')), h('button', {class: 'btn', type: 'submit'}, t('create'))));
    const close = modal(f);
    f.onsubmit = async e => {
      e.preventDefault();
      try { await api('POST', '/api/libraries/' + L.id + '/cartridges', form(f)); close(); toast(t('cartridges_created')); route(); } catch (x) { toast(x.message, true); }
    };
  }

  function editLibrary(L) {
    const [rows, addBtn, getInis] = initiatorRows(L.initiators);
    const f = h('form', {}, h('h2', {text: t('modify') + ' ' + L.name}),
      h('div', {class: 'grid2'}, field(t('drives'), inp('drives', L.drives, {type: 'number', min: 1, max: 8})),
        field(t('slots'), inp('slots', L.slots, {type: 'number', min: 4, max: 500})),
        field(t('map_slots'), inp('map_slots', L.map_slots, {type: 'number', min: 1, max: 16})),
        field(t('compression'), sel('compression', ['zstd', 'lz4', 'lzo', 'zlib', ['off', t('off')]], L.compression))),
      h('h3', {text: t('initiators')}), rows, addBtn,
      h('div', {class: 'warnbox', text: t('restart_warning')}),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'force'}), t('force_restart')),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')), h('button', {class: 'btn', type: 'submit'}, t('apply'))));
    const close = modal(f);
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      const body = {drives: v.drives, slots: v.slots, map_slots: v.map_slots, compression: v.compression, force: v.force, initiators: getInis()};
      try { const r = await api('PATCH', '/api/libraries/' + L.id, body); close(); showChap(r.chap_created); toast(t('applied')); route(); } catch (x) { toast(x.message, true); }
    };
  }

  function deleteLibrary(L) {
    const extra = h('div', {}, h('p', {class: 'warnbox', text: t('delete_library_warning')}), field(t('type_name_confirm'), inp('name', '', {required: true})),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'force'}), t('force_restart')));
    askTotp(t('delete') + ' ' + L.name, extra, async v => {
      await api('DELETE', '/api/libraries/' + L.id, {name: v.name, totp: v.totp, force: v.force, purge: true});
      toast(t('library_deleted'));
      location.hash = '#/libraries';
    });
  }

  function deleteCartridge(L, bc) {
    const extra = h('div', {}, h('p', {class: 'warnbox', text: t('delete_cartridge_warning')}), field(t('type_barcode_confirm') + ' ' + bc, inp('name', '', {required: true})),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'force'}), t('force_restart')));
    askTotp(t('delete') + ' ' + bc, extra, async v => {
      await api('DELETE', '/api/libraries/' + L.id + '/cartridges/' + encodeURIComponent(bc), {name: v.name, totp: v.totp, force: v.force});
      toast(t('cartridge_deleted'));
      route();
    });
  }

  // ------------------------------------------------------------------ journal
  let jfilter = '', jscsi = true, jself = true;
  async function journal(soft) {
    const rows = await api('GET', '/api/journal?lines=600&hide_self=' + jself);
    if (!soft || !$('#jlog')) {
      main.innerHTML = '';
      const q = inp('q', jfilter, {placeholder: t('filter')});
      q.oninput = () => { jfilter = q.value; render(); };
      const cb = h('input', {type: 'checkbox', checked: jscsi});
      cb.onchange = () => { jscsi = cb.checked; render(); };
      const cs = h('input', {type: 'checkbox', checked: jself});
      cs.onchange = () => { jself = cs.checked; route(true); };
      main.append(h('h1', {text: t('journal')}), h('p', {class: 'muted', text: t('journal_help')}),
        h('div', {class: 'bar'}, h('div', {style: null}, q), h('label', {class: 'check'}, cb, t('scsi_only')), h('label', {class: 'check'}, cs, t('hide_self'))), h('pre', {class: 'log', id: 'jlog'}));
    }
    K._jrows = rows;
    render();
    timer = setTimeout(() => route(true), 4000);
    function render() {
      const pre = $('#jlog');
      if (!pre) return;
      const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30;
      pre.innerHTML = '';
      const f = jfilter.toLowerCase();
      (K._jrows || []).filter(r => (!jscsi || /CDB|\(\):|MOVE|move_|load|Loaded|unload/.test(r.msg)) && (!f || (r.unit + ' ' + r.msg).toLowerCase().includes(f)))
        .forEach(r => {
          const d = new Date(r.ts / 1000);
          pre.append(h('span', {class: 'p' + r.prio}, d.toLocaleTimeString(K.lang()) + '.' + String(d.getMilliseconds()).padStart(3, '0') + '  ' +
            (r.unit || r.ident).replace('.service', '').padEnd(18) + ' ' + r.msg + '\n'));
        });
      if (atBottom) pre.scrollTop = pre.scrollHeight;
    }
  }

  // ------------------------------------------------------------------ fichier de configuration
  async function configPage() {
    main.innerHTML = '';
    main.append(h('h1', {text: t('configuration')}), h('p', {class: 'muted', text: t('config_help')}));
    const ex = h('form', {class: 'card'}, h('h2', {text: t('export')}),
      field(t('passphrase_optional'), inp('passphrase', '', {type: 'password', minlength: 12, autocomplete: 'new-password'})),
      field(t('format'), sel('format', ['yaml', 'json'], 'yaml')), field(t('comment'), inp('comment', '')),
      h('div', {class: 'actions'}, h('a', {class: 'btn secondary', href: '/api/config/file/schema', download: 'kassette-config.schema.json'}, t('schema')), h('button', {class: 'btn', type: 'submit'}, t('export'))));
    ex.onsubmit = async e => {
      e.preventDefault();
      const v = form(ex);
      if (!v.passphrase) delete v.passphrase;
      try {
        const txt = await api('POST', '/api/config/file/export', v);
        const a = h('a', {href: URL.createObjectURL(new Blob([txt], {type: 'text/plain'})), download: (me.hostname || 'kassette') + '-config.' + v.format});
        document.body.append(a); a.click(); a.remove();
        toast(t('exported_file'));
      } catch (x) { toast(x.message, true); }
    };
    const file = h('input', {type: 'file', accept: '.yaml,.yml,.json'});
    const ta = h('textarea', {name: 'content', placeholder: 'format: kassette-config\nversion: 1\n…'});
    file.onchange = async () => { if (file.files[0]) ta.value = await file.files[0].text(); };
    const res = h('div', {});
    const im = h('form', {class: 'card'}, h('h2', {text: t('import')}), file, ta,
      field(t('passphrase_if_secrets'), inp('passphrase', '', {type: 'password', autocomplete: 'off'})),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('preview'))), res);
    im.onsubmit = async e => {
      e.preventDefault();
      const v = {content: ta.value, passphrase: im.querySelector('[name=passphrase]').value || null};
      try {
        const p = await api('POST', '/api/config/file/preview', v);
        res.innerHTML = '';
        const box = h('div', {});
        ['system', 'network', 'admin', 'iscsi', 'libraries'].forEach(s => {
          const dd = p.diff[s];
          box.append(h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'sec_' + s, checked: dd.changed && s !== 'network' && s !== 'admin'}),
            t('section_' + s) + ' — ' + (dd.changed ? t('changed') : t('unchanged'))));
        });
        const det = p.diff.libraries_detail.map(l => l.name + ' : ' + t('change_' + l.change) +
          (l.shape && l.shape.length ? ' (' + l.shape.join(', ') + ')' : '') +
          (l.cartridges_added && l.cartridges_added.length ? ' +' + l.cartridges_added.length + ' ' + t('cartridges') : '') +
          (l.cartridges_removed && l.cartridges_removed.length ? ' −' + l.cartridges_removed.length + ' ' + t('cartridges') : '')).join('\n');
        const ap = h('form', {}, h('h3', {text: t('differences')}), box, h('div', {class: 'diff', text: det || t('no_library_change')}),
          h('div', {class: 'warnbox', text: t('apply_file_warning')}),
          field(t('totp_code'), inp('totp', '', {inputmode: 'numeric', pattern: '[0-9]{6}', required: true})),
          h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'force'}), t('force_restart')),
          h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('apply'))));
        ap.onsubmit = async ev => {
          ev.preventDefault();
          const w = form(ap);
          const sections = Object.keys(w).filter(k => k.startsWith('sec_') && w[k]).map(k => k.slice(4));
          try {
            const r = await api('POST', '/api/config/file/apply', Object.assign(v, {sections, totp: w.totp, force: w.force}));
            showChap(r.chap_created);
            toast(t('applied'));
            res.innerHTML = '';
          } catch (x) { toast(x.message, true); }
        };
        res.append(ap);
      } catch (x) { toast(x.message, true); }
    };
    main.append(h('div', {class: 'cards'}, ex, im));
  }

  // ------------------------------------------------------------------ système
  async function systemPage() {
    const s = await api('GET', '/api/system');
    const au = await api('GET', '/api/audit');
    main.innerHTML = '';
    main.append(h('h1', {text: t('system')}));
    const f = h('form', {class: 'card'}, h('h2', {text: t('settings')}),
      h('div', {class: 'grid2'}, field(t('hostname'), inp('hostname', s.system.hostname, {pattern: '[a-z][a-z0-9-]{0,62}'})),
        field(t('timezone'), inp('timezone', s.system.timezone)),
        field(t('ntp_servers'), inp('ntp', s.system.ntp.join(' '))),
        field(t('net_mode'), sel('mode', [['dhcp', 'DHCP'], ['static', t('static')]], s.network.mode)),
        field(t('address_cidr'), inp('address', s.network.address || '', {placeholder: '192.0.2.10/24'})),
        field(t('gateway'), inp('gateway', s.network.gateway || '')),
        field(t('dns'), inp('dns', (s.network.dns || []).join(' '))),
        field(t('interface'), inp('interface', s.network.interface))),
      h('h3', {text: t('iscsi')}),
      h('div', {class: 'grid2'}, field(t('portals_help'), inp('portals', s.iscsi.portals.join(' '), {placeholder: '0.0.0.0:3260'})),
        field(t('allowed_networks'), inp('allowed_networks', s.iscsi.allowed_networks.join(' '), {placeholder: '192.0.2.0/24'})),
        field(t('base_name_opt'), inp('base_name', s.iscsi.base_name || ''))),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'netchange'}), t('apply_network')),
      field(t('totp_code'), inp('totp', '', {inputmode: 'numeric', pattern: '[0-9]{6}', required: true})),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('apply'))));
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      const sp = x => x.split(/[\s,]+/).filter(Boolean);
      const body = {system: {hostname: v.hostname, timezone: v.timezone, ntp: sp(v.ntp)},
        iscsi: {base_name: v.base_name || null, portals: sp(v.portals), allowed_networks: sp(v.allowed_networks)}, totp: v.totp};
      if (v.netchange) body.network = {interface: v.interface || 'auto', mode: v.mode, address: v.address || null, gateway: v.gateway || null, dns: sp(v.dns)};
      try { await api('PUT', '/api/system', body); toast(t('applied')); } catch (x) { toast(x.message, true); }
    };
    const pw = h('div', {class: 'card'}, h('h2', {text: t('power')}), h('p', {class: 'muted', text: t('power_help')}),
      h('div', {class: 'bar'}, h('button', {class: 'btn secondary', onclick: () => askTotp(t('reboot'), null, v => api('POST', '/api/system/power', {action: 'reboot', totp: v.totp}))}, t('reboot')),
        h('button', {class: 'btn danger', onclick: () => askTotp(t('poweroff'), null, v => api('POST', '/api/system/power', {action: 'poweroff', totp: v.totp}))}, t('poweroff'))));
    const at = h('table', {}, h('tr', {}, ...['date', 'user', 'action', 'detail'].map(k => h('th', {text: t(k)}))));
    au.entries.slice(0, 100).forEach(e => at.append(h('tr', {}, h('td', {text: when(e.ts)}), h('td', {text: e.actor}), h('td', {class: 'mono', text: e.action}),
      h('td', {class: 'mono', text: JSON.stringify(e.detail)}))));
    main.append(h('div', {class: 'cards'}, f, pw, h('div', {class: 'card wide'}, h('h2', {text: t('audit')}),
      h('p', {class: au.chain_ok ? 'ok' : 'danger', text: au.chain_ok ? t('audit_ok') : t('audit_broken')}), at)));
  }

  // À propos : nom, versions, auteurs, licence et code source (AGPL-3.0 §13), slogan ; accessible sans connexion
  async function aboutPage() {
    const a = await api('GET', '/api/about');
    main.innerHTML = '';
    const ap = a.appliance ? a.appliance.version + ' (' + t('sealed_on', {d: a.appliance.sealed}) + ')' : t('appliance_none');
    main.append(h('div', {class: 'cards'}, h('div', {class: 'card wide about'},
      h('h1', {text: 'kassette'}), h('p', {class: 'muted', text: t('about_text')}),
      h('dl', {class: 'kv'},
        h('dt', {text: t('version')}), h('dd', {text: a.version}),
        h('dt', {text: t('appliance_version')}), h('dd', {text: ap}),
        h('dt', {text: t('authors')}), h('dd', {text: t('authors_value')}),
        h('dt', {text: t('license')}), h('dd', {}, h('a', {href: a.license_url, target: '_blank', rel: 'noopener'}, a.license)),
        h('dt', {text: t('source')}), h('dd', {}, h('a', {href: a.source_url}, t('source_download')), ' ',
          h('span', {class: 'muted', text: t('source_note')})),
        h('dt', {text: t('repository')}), h('dd', {}, h('a', {href: a.repository_url, target: '_blank', rel: 'noopener'}, a.repository_url)),
        h('dt', {text: t('engine')}), h('dd', {text: t('engine_value')})),
      h('blockquote', {class: 'about-slogan'}, h('p', {text: t('slogan_1')}), h('p', {class: 'about-slogan-2', text: t('slogan_2')})),
      h('p', {class: 'warnbox', text: t('airgap_warning')}))));
  }

  // Ports : flux réseau (kassette/ports.py), schémas de déploiement générés, règles de pare-feu
  async function portsPage() {
    const p = await api('GET', '/api/ports');
    const i = K.lang() === 'fr' ? 1 : 0;
    main.innerHTML = '';
    const tb = h('table', {class: 'ports'}, h('tr', {}, ...['src_col', 'destination', 'port', 'protocol', 'direction', 'service',
      'required', 'encrypted', 'where_change'].map(k => h('th', {text: t(k)}))));
    p.flows.forEach(f => tb.append(h('tr', {},
      h('td', {text: f.src[i]}), h('td', {text: f.dst[i]}), h('td', {class: 'mono', text: f.port}),
      h('td', {}, h('span', {class: 'proto ' + (f.proto === 'TCP' ? 'tcp' : 'udp'), text: f.proto})),
      h('td', {text: t(f.dir === 'in' ? 'dir_in' : 'dir_out')}), h('td', {text: f.service[i]}),
      h('td', {text: t(f.required ? 'yes' : 'optional')}), h('td', {text: t(f.encrypted ? 'yes' : 'no')}), h('td', {text: f.change[i]}))));
    const schemas = Object.values(K.PORT_SCHEMAS).map(s => {
      const box = h('div', {class: 'schema'});
      const doc = new DOMParser().parseFromString(s.svg, 'image/svg+xml');
      box.appendChild(document.importNode(doc.documentElement, true));
      box.querySelectorAll('[data-' + K.lang() + ']').forEach(e => { e.textContent = e.getAttribute('data-' + K.lang()); });
      return h('div', {class: 'card wide'}, h('h2', {text: K.lang() === 'fr' ? s.fr : s.en}), box);
    });
    main.append(h('div', {class: 'cards'},
      h('div', {class: 'card wide'}, h('h2', {text: t('ports_title')}), h('p', {class: 'muted', text: t('ports_help')}), tb,
        h('ul', {}, ...p.notes.map(n => h('li', {text: n[i]})))),
      ...schemas,
      h('div', {class: 'card wide'}, h('h2', {text: t('firewall_rules')}),
        h('h3', {text: t('fw_appliance')}), h('pre', {class: 'mono', text: p.appliance_nft}),
        h('h3', {text: t('fw_zones')}), h('pre', {class: 'mono', text: p.zones_nft}),
        h('h3', {text: t('fw_windows')}), h('pre', {class: 'mono', text: p.windows}))));
  }

  // ------------------------------------------------------------------ routage
  async function route(soft) {
    clearTimeout(timer);
    if (!$('#modal').hidden && soft) { timer = setTimeout(() => route(true), 3000); return; }
    chrome();
    const hsh = location.hash || '#/';
    if (hsh === '#/about') return aboutPage().catch(x => toast(x.message, true));
    if (!me) return loginPage().catch(x => toast(x.message, true));
    try {
      if (hsh === '#/' || hsh === '') await dashboard();
      else if (hsh === '#/libraries') await libraries();
      else if (hsh.startsWith('#/library/')) await library(Number(hsh.split('/')[2]), soft);
      else if (hsh === '#/journal') await journal(soft);
      else if (hsh === '#/config') await configPage();
      else if (hsh === '#/system') await systemPage();
      else if (hsh === '#/ports') await portsPage();
      else location.hash = '#/';
    } catch (x) {
      toast(x.message, true);
      if (soft) timer = setTimeout(() => route(true), 5000);
    }
  }

  async function start() {
    try { me = await api('GET', '/api/me'); } catch (x) { me = null; }
    route();
  }

  window.addEventListener('hashchange', () => route());
  $('#logout').onclick = async () => { await api('POST', '/api/logout'); me = null; $('#logout').hidden = true; route(); };
  $('#about-btn').onclick = () => { location.hash = '#/about'; };
  const ls = $('#lang');
  ls.value = K.lang();
  ls.onchange = () => { K.setLang(ls.value); translateStatic(); route(); };
  const th = $('#theme');
  th.value = window.KTheme.get();
  th.onchange = () => window.KTheme.set(th.value);
  translateStatic();
  start();
})();
