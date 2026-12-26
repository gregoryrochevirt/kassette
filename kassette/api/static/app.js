/* kassette — interface web (SPA sans dépendance). Routes : #/ (tableau de bord), #/libraries, #/library/<id>, #/journal ;
   Administration (ordre commun des applis) : #/access, #/settings, #/system, #/updates, #/config, #/alerts, #/logs,
   #/audit, #/ports ; #/about au pied du menu. */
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
    const ct = r.headers.get('content-type') || '';
    const data = ct.includes('json') ? await r.json() : await r.text();
    // session expirée : retour à la connexion (pas pour la connexion, l'assistant, ni une confirmation demandée)
    if (r.status === 401 && me && !/\/(auth|setup)\//.test(url) && !(data && data.key && data.key !== 'auth.session')) { me = null; route(); throw new Error(t('msg_auth_session')); }
    if (!r.ok) {
      // messages communs des appliances : traduits par l'interface à partir de leur clé (auth.refus…)
      if (data && data.key) { const e = new Error(msgText(data.key, data.params, data.detail)); e.key = data.key; throw e; }
      let d = data && data.detail !== undefined ? data.detail : data;
      if (Array.isArray(d)) d = d.map(x => (x.loc || []).slice(1).join('.') + (K.lang() === 'fr' ? ' : ' : ': ') + x.msg).join('\n');
      throw new Error(typeof d === 'string' ? d : JSON.stringify(d));
    }
    return data;
  }
  K.api = api;

  function msgText(key, params, fallback) {
    return K.i18nDict['msg_' + key.replace('.', '_')] ? t('msg_' + key.replace('.', '_'), params) : (fallback || key);
  }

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

  // ------------------------------------------------------------------ chrome : barre latérale, menu utilisateur
  // (socle d'administration des applis : groupe Administration en dernier, ordre et libellés communs, À propos au pied)
  const SVGNS = 'http://www.w3.org/2000/svg';
  function icon(name, cls) {
    const s = document.createElementNS(SVGNS, 'svg');
    s.setAttribute('class', 'ico' + (cls ? ' ' + cls : ''));
    s.setAttribute('aria-hidden', 'true');
    const u = document.createElementNS(SVGNS, 'use');
    u.setAttribute('href', '/static/icons.svg#i-' + name);
    s.append(u);
    return s;
  }
  const RANK = {reader: 1, operator: 2, admin: 3};
  const can = role => !!me && RANK[me.role] >= RANK[role];
  // [route, clé de libellé, icône, rôle minimum]
  const NAV = [
    ['library_group', [['#/', 'dashboard', 'layout-dashboard', 'reader'], ['#/libraries', 'libraries', 'boxes', 'reader'],
      ['#/journal', 'journal', 'terminal', 'reader']]],
    ['administration', [['#/access', 'nav_access', 'shield-check', 'admin'], ['#/settings', 'nav_settings', 'settings', 'admin'],
      ['#/system', 'system', 'server-cog', 'reader'], ['#/updates', 'nav_updates', 'circle-arrow-up', 'reader'],
      ['#/config', 'configuration', 'archive', 'admin'], ['#/appbackup', 'nav_appbackup', 'hard-drive-download', 'admin'], ['#/alerts', 'nav_alerts', 'bell', 'admin'],
      ['#/logs', 'nav_logs', 'file-text', 'admin'], ['#/audit', 'nav_audit', 'scroll-text', 'reader'],
      ['#/ports', 'ports', 'ethernet-port', 'reader']]]];
  function chrome() {
    const nav = $('#nav'), side = $('#side'), um = $('#usermenu');
    nav.innerHTML = '';
    $('#side-foot').innerHTML = '';
    const inside = !!me && !me.wizard_pending;          // assistant en cours : ni menu ni barre latérale
    document.body.classList.toggle('signed-in', inside);
    side.hidden = !inside;
    um.hidden = !inside;
    if (!inside) return;
    const cur = location.hash || '#/';
    NAV.forEach(([grp, items]) => {
      const vis = items.filter(i => can(i[3]));
      if (!vis.length) return;
      nav.append(h('div', {class: 'nav-group', text: t(grp)}));
      vis.forEach(([href, key, ic]) => {
        const on = href === '#/' ? cur === '#/' || cur === '' : cur === href || cur.startsWith(href + '/') || (key === 'libraries' && cur.startsWith('#/library/'));
        nav.append(h('a', {href, class: on ? 'on' : ''}, icon(ic), h('span', {text: t(key)})));
      });
    });
    $('#side-foot').append(h('a', {href: '#/about', class: cur === '#/about' ? 'on' : ''}, icon('info'), h('span', {text: t('about')})));
    $('#host').textContent = me.hostname;
    const ub = $('#userbtn');
    ub.innerHTML = '';
    ub.append(icon('user'), h('span', {text: me.user}), icon('chevron-down', 'ico-sm'));
  }
  // menu utilisateur : Mon compte, Langue, Thème, À propos, Déconnexion (dans cet ordre)
  function userMenu() {
    const pop = $('#userpop'), ub = $('#userbtn');
    const closeMenu = () => { pop.hidden = true; ub.setAttribute('aria-expanded', 'false'); };
    ub.onclick = e => {
      e.stopPropagation();
      if (!pop.hidden) return closeMenu();
      pop.innerHTML = '';
      const item = (ic, label, fn, extra) => h('button', {type: 'button', role: 'menuitem', class: 'mi' + (extra ? ' ' + extra : ''), onclick: () => { closeMenu(); fn(); }}, icon(ic), h('span', {text: label}));
      const choice = (label, on, fn) => h('button', {type: 'button', role: 'menuitemradio', 'aria-checked': on ? 'true' : 'false', class: 'mi sub' + (on ? ' on' : ''), onclick: () => { closeMenu(); fn(); }}, h('span', {text: label}));
      const th = window.KTheme.get();
      pop.append(item('user', t('my_account'), () => accountDialog()),
        h('div', {class: 'mh'}, icon('globe'), h('span', {text: t('language')})),
        choice(t('lang_fr'), K.lang() === 'fr', () => setLang('fr')), choice(t('lang_en'), K.lang() === 'en', () => setLang('en')),
        h('div', {class: 'mh'}, icon('sliders-horizontal'), h('span', {text: t('theme')})),
        choice(t('theme_auto'), th === 'auto', () => window.KTheme.set('auto')), choice(t('theme_light'), th === 'light', () => window.KTheme.set('light')),
        choice(t('theme_dark'), th === 'dark', () => window.KTheme.set('dark')),
        item('info', t('about'), () => { location.hash = '#/about'; }),
        item('log-out', t('logout'), async () => { try { await api('POST', '/api/v1/auth/logout'); } catch (x) { /* session déjà close */ } me = null; route(); }));
      pop.hidden = false;
      ub.setAttribute('aria-expanded', 'true');
    };
    document.addEventListener('click', e => { if (!pop.hidden && !pop.contains(e.target)) closeMenu(); });
  }
  function setLang(l) { K.setLang(l); translateStatic(); route(); }
  // sélecteurs de langue et de thème de l'en-tête de la carte (connexion, assistant)
  function cardPrefs() {
    const ls = sel('lang', [['fr', 'FR'], ['en', 'EN']], K.lang());
    ls.setAttribute('aria-label', t('language'));
    ls.onchange = () => setLang(ls.value);
    const th = sel('theme', [['auto', t('theme_auto')], ['light', t('theme_light')], ['dark', t('theme_dark')]], window.KTheme.get());
    th.setAttribute('aria-label', t('theme'));
    th.onchange = () => window.KTheme.set(th.value);
    [ls, th].forEach(x => x.removeAttribute('name'));
    ls.id = 'lang'; th.id = 'theme';
    return h('div', {class: 'prefs'}, ls, th);
  }
  function translateStatic() {
    document.querySelectorAll('[data-i18n]').forEach(e => { e.textContent = t(e.dataset.i18n); });
    document.querySelectorAll('[data-i18n-aria]').forEach(e => { e.setAttribute('aria-label', t(e.dataset.i18nAria)); });
    document.documentElement.lang = K.lang();
    document.title = 'kassette — ' + t('appliance_title');
  }

  // ------------------------------------------------------------------ connexion et assistant « Premier démarrage »
  // (règle commune : code d'enrôlement de la console, double authentification facultative, QR code ; frise d'étapes)
  const STEP_LABEL = {code: 'step_code', account: 'step_account', totp: 'step_totp', machine: 'step_machine', access: 'step_access', backup: 'step_backup', done: 'step_done', restore: 'step_restore'};
  function wizardCard(steps, cur, hostname, ...body) {
    const fr = h('ol', {class: 'steps'});
    steps.forEach((s, i) => fr.append(h('li', {class: s === cur ? 'on' : steps.indexOf(cur) > i ? 'done' : ''}, h('span', {class: 'n', text: String(i + 1)}), h('span', {text: t(STEP_LABEL[s])}))));
    return h('div', {class: 'card wizard'},
      h('div', {class: 'card-head'}, h('img', {src: '/static/logo.svg', alt: '', width: 30, height: 30}),
        h('div', {}, h('div', {class: 'wt', text: t('first_start')}), h('div', {class: 'muted small', text: 'kassette · ' + hostname})), h('span', {class: 'spacer'}), cardPrefs()),
      h('div', {class: 'wiz-body'}, fr, h('div', {class: 'wiz-main'}, ...body)));
  }
  function loginCard(hostname, ...body) {
    return h('div', {class: 'card login'},
      h('div', {class: 'card-head'}, h('img', {src: '/static/logo.svg', alt: '', width: 30, height: 30}),
        h('div', {}, h('div', {class: 'wt', text: 'kassette'}), h('div', {class: 'muted small', text: hostname})), h('span', {class: 'spacer'}), cardPrefs()),
      ...body);
  }
  function firstbootNote(s) {
    if (s.firstboot && s.firstboot.source === 'ovf-properties') {
      // propriétés OVF communes : seule une erreur est signalée (le compte rendu normal est la bannière de la console)
      return !s.firstboot.applied ? h('div', {class: 'warnbox login-note'}, t('ovf_properties_failed') + K.colon() + (s.firstboot.error || '')) : '';
    }
    if (s.firstboot) {
      return h('div', {class: s.firstboot.applied ? 'okbox login-note' : 'warnbox login-note'},
        s.firstboot.applied ? t('firstboot_applied') + ' (' + s.firstboot.source + ')'
                            : t('firstboot_failed') + ' (' + s.firstboot.source + ') : ' + (s.firstboot.error || ''));
    }
    return '';
  }
  function show(...els) { main.innerHTML = ''; main.append(...els.filter(Boolean)); const f = main.querySelector('input:not([type=checkbox]),textarea'); if (f) f.focus(); }

  async function loginPage() {
    const s = await api('GET', '/api/v1/setup/status');
    $('#host').textContent = s.hostname;
    const err = (location.hash.match(/err=([a-z_.]+)/) || [])[1];
    if (err) { toast(msgText(err), true); history.replaceState(null, '', '#/'); }
    if (s.mode === 'code') return wizCode(s);
    const code = field(t('totp_code_app'), inp('totp', '', {inputmode: 'numeric', autocomplete: 'one-time-code', pattern: '[0-9]{6}', maxlength: 6}));
    code.hidden = true;
    const f = h('form', {},
      h('h1', {text: s.mode === 'password' ? t('step_account') : t('sign_in')}),
      s.mode === 'password' ? h('p', {class: 'muted', text: t('first_sign_in_help')}) : '',
      field(t('username'), inp('username', s.mode === 'password' ? s.username : '', {autocomplete: 'username', required: true})),
      field(t('password'), inp('password', '', {type: 'password', autocomplete: 'current-password', required: true})),
      code,
      h('div', {class: 'actions'}, s.mode === 'password' ? h('button', {class: 'btn secondary', type: 'button', onclick: () => wizRestore(s, form(f))}, t('ab_wiz_restore')) : '',
        h('button', {class: 'btn', type: 'submit'}, s.mode === 'password' ? t('continue') : t('sign_in'))),
      s.mode === 'password' ? h('p', {class: 'muted small', text: t('ab_wiz_restore_offer')}) : '');
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      try {
        if (s.mode === 'password') {
          const r = await api('POST', '/api/v1/setup/account', {username: v.username, password: v.password, totp: true});
          return wizTotp(s, r);
        }
        await api('POST', '/api/v1/auth/login', v); await start();
      } catch (x) {
        if (x.key === 'auth.totp_requis') { code.hidden = false; code.querySelector('input').focus(); }
        toast(x.message, true);
      }
    };
    const sso = s.methods && s.methods.oidc ? h('div', {class: 'sso'}, h('div', {class: 'or', text: t('or')}), h('a', {class: 'btn secondary block', href: '/auth/oidc'}, t('sign_in_keycloak'))) : '';
    const hint = s.methods && s.methods.ad ? h('p', {class: 'muted small', text: t('sign_in_ad_hint')}) : '';
    if (s.mode === 'password') return show(wizardCard(s.steps, 'account', s.hostname, firstbootNote(s), f));
    show(h('div', {class: 'center'}, loginCard(s.hostname, firstbootNote(s), f, hint, sso)));
  }

  // « Restaurer une sauvegarde » dès le début de l'assistant : droit donné par le code d'enrôlement de la console ou par
  // le compte reçu des propriétés OVF, puis fichier envoyé ou pris sur la destination, phrase de passe, aperçu
  function wizRestore(s, prev) {
    prev = prev || {};
    const back = h('button', {class: 'btn secondary', type: 'button', onclick: () => route()}, t('back'));
    const authF = s.mode === 'code'
      ? field(t('setup_code'), inp('code', prev.code || '', {required: true, autocomplete: 'off', placeholder: 'XXXX-XXXX-XXXX-XXXX', class: 'mono'}))
      : h('div', {}, field(t('username'), inp('username', prev.username || s.username, {required: true, autocomplete: 'username'})),
        field(t('password'), inp('password', prev.password || '', {type: 'password', required: true, autocomplete: 'current-password'})));
    const f = h('form', {}, h('h1', {text: t('ab_wiz_restore')}), h('p', {class: 'muted', text: t('ab_wiz_restore_help')}), authF,
      h('div', {class: 'actions'}, back, h('button', {class: 'btn', type: 'submit'}, t('continue'))));
    const steps = ['restore'];
    f.onsubmit = async e => {
      e.preventDefault();
      try {
        const sess = (await api('POST', '/api/v1/setup/restore/session', form(f))).session;
        const panel = restorePanel({setup: true, session: () => sess, done: r => show(h('div', {class: 'center'}, wizardCard(steps, 'restore', s.hostname, h('h1', {text: t('ab_wiz_restore')}), restoredInfo(r))))});
        show(h('div', {class: 'center'}, wizardCard(steps, 'restore', s.hostname, h('h1', {text: t('ab_wiz_restore')}), panel, h('div', {class: 'actions'}, back))));
      } catch (x) { toast(x.message, true); }
    };
    show(h('div', {class: 'center'}, wizardCard(steps, 'restore', s.hostname, f)));
  }

  // étape 1 : code d'enrôlement (console de la VM)
  function wizCode(s) {
    const f = h('form', {}, h('h1', {text: t('step_code')}), h('p', {class: 'muted', text: t('setup_code_help')}),
      field(t('setup_code'), inp('code', '', {required: true, autocomplete: 'off', placeholder: 'XXXX-XXXX-XXXX-XXXX', class: 'mono'})),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => wizRestore(s, form(f))}, t('ab_wiz_restore')),
        h('button', {class: 'btn', type: 'submit'}, t('continue'))),
      h('p', {class: 'muted small', text: t('ab_wiz_restore_offer')}));
    f.onsubmit = async e => {
      e.preventDefault();
      try { const r = await api('POST', '/api/v1/setup/start', {code: form(f).code}); wizAccount(s, r.session); } catch (x) { toast(x.message, true); }
    };
    show(h('div', {class: 'center'}, wizardCard(s.steps, 'code', s.hostname, firstbootNote(s), f)));
  }

  // étape 2 : compte administrateur (identifiant prérempli, mot de passe + confirmation, case TOTP cochée d'office)
  function wizAccount(s, session) {
    const avec = h('input', {type: 'checkbox', name: 'totp', checked: true});
    const f = h('form', {}, h('h1', {text: t('step_account')}),
      field(t('username'), inp('username', s.username, {required: true, autocomplete: 'username', pattern: '[a-z][a-z0-9_\\-]{2,31}'})),
      h('p', {class: 'muted small', text: t('msg_compte_identifiant')}),
      field(t('password_12'), inp('password', '', {type: 'password', minlength: 12, required: true, autocomplete: 'new-password'})),
      field(t('password_confirm'), inp('password2', '', {type: 'password', minlength: 12, required: true, autocomplete: 'new-password'})),
      h('label', {class: 'check'}, avec, t('totp_enable')),
      h('p', {class: 'muted small', text: t('totp_enable_help')}),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('continue'))));
    const steps = () => s.steps.filter(x => x !== 'totp' || avec.checked);
    avec.onchange = () => { const n = wizardCard(steps(), 'account', s.hostname, f); main.querySelector('.wizard').replaceWith(n); };
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      if (v.password !== v.password2) { toast(t('msg_compte_mdp_differents'), true); return; }
      try {
        const r = await api('POST', '/api/v1/setup/account', Object.assign({session}, v));
        if (r.done) { await start(); return; }
        wizTotp(Object.assign({}, s, {steps: steps()}), r);
      } catch (x) { toast(x.message, true); }
    };
    show(h('div', {class: 'center'}, wizardCard(steps(), 'account', s.hostname, f)));
  }

  // QR code (SVG produit par le serveur, sans script ni foreignObject), secret par groupes de 4, URI repliée
  function qrBlock(r) {
    const q = h('div', {class: 'qr'});
    const svg = new DOMParser().parseFromString(r.qr_svg || r.qr, 'image/svg+xml').documentElement;
    if (svg && svg.nodeName.toLowerCase() === 'svg') {
      svg.querySelectorAll('script, foreignObject').forEach(n => n.remove());
      q.append(document.importNode(svg, true));
    }
    const secret = r.totp_secret || r.secret;
    return h('div', {class: 'qr-block'}, q,
      field(t('totp_secret'), h('span', {class: 'secret', text: secret.replace(/(.{4})(?=.)/g, '$1 ')})),
      h('p', {class: 'muted small', text: t('msg_totp_secret')}),
      h('details', {}, h('summary', {text: t('otpauth_uri')}), h('code', {class: 'mono uri', text: r.otpauth || r.uri})));
  }
  function totpForm(r, url, after, title) {
    const g = h('form', {},
      h(title ? 'h2' : 'h1', {text: title || t('totp_enable_title')}),
      h('ol', {class: 'muted small totp-steps'}, h('li', {text: t('totp_step_1')}), h('li', {text: t('totp_step_2')}), h('li', {text: t('totp_step_3')})),
      qrBlock(r),
      field(t('totp_code_app'), inp('totp', '', {inputmode: 'numeric', autocomplete: 'one-time-code', pattern: '[0-9]{6}', maxlength: 6, required: true})),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('enable'))));
    g.onsubmit = async ev => {
      ev.preventDefault();
      try { const x = await api('POST', url, {code: form(g).totp, totp: form(g).totp}); toast(msgText(x.key || 'totp.active')); await after(); } catch (x) { toast(x.message, true); }
    };
    return g;
  }
  // étape 3 : double authentification
  function wizTotp(s, r) {
    show(h('div', {class: 'center'}, wizardCard(s.steps, 'totp', s.hostname, totpForm(r, '/api/v1/setup/totp', start))));
  }

  // étapes 4 à 6 (session administrateur ouverte) : Machine, Accès centralisé, Terminé
  async function wizardRest(step) {
    const s = await api('GET', '/api/v1/setup/status');
    const steps = s.steps;
    step = step || 'machine';
    if (step === 'machine') {
      const sys = await api('GET', '/api/v1/system');
      const f = h('form', {}, h('h1', {text: t('step_machine')}), h('p', {class: 'muted', text: t('step_machine_help')}),
        field(t('hostname'), inp('hostname', sys.system.hostname, {pattern: '[a-z][a-z0-9-]{0,62}', required: true})),
        field(t('timezone'), inp('timezone', sys.system.timezone, {required: true})),
        h('details', {}, h('summary', {text: t('ntp_servers')}), inp('ntp', sys.system.ntp.join(' '))),
        h('div', {class: 'actions'},
          h('button', {class: 'btn secondary', type: 'button', onclick: () => wizardRest('restore')}, t('ab_wiz_restore')),
          h('button', {class: 'btn secondary', type: 'button', onclick: () => wizardRest('access')}, t('keep_values')),
          h('button', {class: 'btn', type: 'submit'}, t('save'))));
      f.onsubmit = async e => {
        e.preventDefault();
        const v = form(f);
        try { await api('PUT', '/api/v1/setup/machine', {hostname: v.hostname, timezone: v.timezone, ntp: v.ntp.split(/[\s,]+/).filter(Boolean)}); toast(t('applied')); wizardRest('access'); } catch (x) { toast(x.message, true); }
      };
      return show(h('div', {class: 'center'}, wizardCard(steps, 'machine', s.hostname, f)));
    }
    if (step === 'restore') {
      const panel = restorePanel({setup: false, done: r => show(h('div', {class: 'center'}, wizardCard(['restore'], 'restore', s.hostname, h('h1', {text: t('ab_wiz_restore')}), restoredInfo(r))))});
      return show(h('div', {class: 'center'}, wizardCard(['restore'], 'restore', s.hostname, h('h1', {text: t('ab_wiz_restore')}),
        h('p', {class: 'muted', text: t('ab_wiz_restore_help')}), panel,
        h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => wizardRest('machine')}, t('back'))))));
    }
    if (step === 'backup') {
      const cur = await api('GET', '/api/v1/appbackup/settings');
      const f = scheduleForm(cur, true, () => wizardRest('done'));
      return show(h('div', {class: 'center'}, wizardCard(steps, 'backup', s.hostname, h('h1', {text: t('step_backup')}),
        h('p', {class: 'muted', text: t('ab_wiz_backup_help')}), f)));
    }
    if (step === 'access') {
      const a = await api('GET', '/api/v1/access');
      const box = h('div', {});
      const next = () => wizardRest(steps.includes('backup') ? 'backup' : 'done');
      box.append(h('h1', {text: t('step_access')}), h('p', {class: 'muted', text: t('step_access_help')}),
        oidcForm(a.oidc, false), adForm(a.ad, false),
        h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: next}, t('skip')), h('button', {class: 'btn', type: 'button', onclick: next}, t('continue'))));
      return show(h('div', {class: 'center'}, wizardCard(steps, 'access', s.hostname, box)));
    }
    const box = h('div', {}, h('h1', {text: t('step_done')}), h('dl', {class: 'kv'},
      h('dt', {text: t('address')}), h('dd', {class: 'mono', text: location.origin + '/'}),
      h('dt', {text: t('username')}), h('dd', {class: 'mono', text: me.user}),
      h('dt', {text: t('totp_short')}), h('dd', {text: me.totp ? t('yes') : t('no')})),
      h('p', {class: 'muted', text: t('recovery_help')}),
      h('p', {}, h('a', {href: '#/ports', onclick: () => finish('#/ports')}, t('ports')), ' · ', h('a', {href: '#/access', onclick: () => finish('#/access')}, t('nav_access'))),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'button', onclick: () => finish('#/')}, t('open_admin'))));
    async function finish(target) {
      try { await api('POST', '/api/v1/setup/finish', {}); me.wizard_pending = false; } catch (x) { toast(x.message, true); }
      location.hash = target; route();
      if (me && me.ovf_password) ovfPasswordOffer();
    }
    show(h('div', {class: 'center'}, wizardCard(steps, 'done', s.hostname, box)));
  }

  // confirmation d'une action sensible : code TOTP (compte local avec double authentification), sinon mot de passe
  // (compte local, Active Directory) ; Keycloak : connexion récente
  function reauthField() {
    if (me && me.method === 'oidc') return h('p', {class: 'muted small', text: t('reauth_oidc')});
    return me && !me.totp
      ? field(t('password_confirm_action'), inp('password', '', {type: 'password', autocomplete: 'current-password', required: true}))
      : field(t('totp_code'), inp('totp', '', {inputmode: 'numeric', pattern: '[0-9]{6}', required: true}));
  }
  const reauth = v => ({totp: v.totp || null, password: v.password || null});

  // Mon compte : identifiant, rôle, méthode ; compte local : mot de passe, double authentification
  function accountDialog() {
    const local = me.local;
    const close = modal(h('div', {}, h('h2', {text: t('my_account')}),
      h('dl', {class: 'kv'}, h('dt', {text: t('username')}), h('dd', {class: 'mono', text: me.user}),
        h('dt', {text: t('role')}), h('dd', {text: t('role_' + me.role)}),
        h('dt', {text: t('sign_in_method')}), h('dd', {text: t('method_' + me.method)}),
        local ? h('dt', {text: t('totp_short')}) : '', local ? h('dd', {class: me.totp ? 'ok' : 'muted', text: me.totp ? t('totp_on') : t('totp_off')}) : ''),
      local ? h('div', {class: 'actions'},
        h('button', {class: 'btn secondary', type: 'button', onclick: () => { close(); passwordDialog(); }}, t('change_password')),
        me.totp ? h('button', {class: 'btn secondary', type: 'button', onclick: () => { close(); totpDisableDialog(); }}, t('totp_disable'))
                : h('button', {class: 'btn', type: 'button', onclick: () => { close(); totpEnableDialog(); }}, t('totp_enable_title')))
            : h('p', {class: 'muted small', text: t('account_central')}),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('close')))));
  }

  function passwordDialog() {
    const f = h('form', {}, h('h2', {text: t('change_password')}),
      field(t('password_current'), inp('current', '', {type: 'password', autocomplete: 'current-password', required: true})),
      field(t('password_12'), inp('new', '', {type: 'password', minlength: 12, autocomplete: 'new-password', required: true})),
      field(t('password_confirm'), inp('new2', '', {type: 'password', minlength: 12, autocomplete: 'new-password', required: true})),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')), h('button', {class: 'btn', type: 'submit'}, t('confirm'))));
    const close = modal(f);
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      if (v.new !== v.new2) { toast(t('msg_compte_mdp_differents'), true); return; }
      try { const r = await api('POST', '/api/v1/me/password', v); close(); toast(msgText(r.key)); me = await api('GET', '/api/v1/me'); route(); } catch (x) { toast(x.message, true); }
    };
  }

  // mot de passe reçu par les propriétés OVF (lisible dans les options vApp) : changement proposé, non bloquant
  function ovfPasswordOffer() {
    const close = modal(h('div', {}, h('h2', {text: t('ovf_password_title')}), h('p', {text: t('ovf_password_help')}),
      h('div', {class: 'actions'},
        h('button', {class: 'btn secondary', type: 'button', onclick: async () => { close(); try { await api('POST', '/api/v1/account/ovf-password-kept'); me.ovf_password = false; } catch (x) { toast(x.message, true); } }}, t('later')),
        h('button', {class: 'btn', type: 'button', onclick: () => { close(); passwordDialog(); }}, t('change_password')))));
  }

  function totpEnableDialog() {
    const f = h('form', {}, h('h2', {text: t('totp_enable_title')}),
      field(t('password_current'), inp('password', '', {type: 'password', autocomplete: 'current-password', required: true})),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')), h('button', {class: 'btn', type: 'submit'}, t('next'))));
    const close = modal(f);
    f.onsubmit = async e => {
      e.preventDefault();
      try {
        const r = await api('POST', '/api/v1/me/totp/start', form(f));
        const b = $('#modal-body');
        b.innerHTML = '';
        b.append(totpForm(r, '/api/v1/me/totp/enable', async () => { close(); me = await api('GET', '/api/v1/me'); route(); }, t('totp_enable_title')));
      } catch (x) { toast(x.message, true); }
    };
  }

  function totpDisableDialog() {
    askTotp(t('totp_disable'), h('p', {class: 'warnbox', text: t('totp_disable_help')}), async v => {
      const r = await api('POST', '/api/v1/me/totp/disable', {totp: v.totp});
      toast(msgText(r.key));
      me = await api('GET', '/api/v1/me');
      route();
    }, true);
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
    if (st.appbackup && can('admin')) cards.append(h('div', {class: 'card'}, h('h2', {}, h('a', {href: '#/appbackup', text: t('nav_appbackup')})), abState(st.appbackup)));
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
      (can('operator') ? h('button', {class: 'btn', onclick: () => newLibrary()}, t('new_library')) : '')), libs.length ? lt : h('p', {class: 'muted', text: t('no_library')})));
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
      (can('operator') ? h('button', {class: 'btn', onclick: () => newLibrary()}, t('new_library')) : '')));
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

  function askTotp(title, extra, cb, totpOnly) {
    const f = h('form', {}, h('h2', {text: title}), extra || '',
      totpOnly ? field(t('totp_code'), inp('totp', '', {inputmode: 'numeric', pattern: '[0-9]{6}', required: true})) : reauthField(),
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
        (can('operator') ? h('button', {class: 'btn secondary', onclick: () => mapDialog(L, 'insert')}, t('map_insert')) : ''),
        (can('operator') ? h('button', {class: 'btn secondary', onclick: () => mapDialog(L, 'remove')}, t('map_remove')) : ''),
        (can('operator') ? h('button', {class: 'btn secondary', onclick: () => addCartridges(L)}, t('add_cartridges')) : ''),
        (can('operator') ? h('button', {class: 'btn secondary', onclick: () => editLibrary(L)}, t('modify')) : ''),
        (can('operator') ? h('button', {class: 'btn danger', onclick: () => deleteLibrary(L)}, t('delete')) : '')));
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
    isc.append(it, can('admin') && h('p', {}, h('button', {class: 'btn secondary', onclick: () => askTotp(t('reveal_chap'), null, async v => {
      const r = await api('POST', '/api/libraries/' + L.id + '/chap', reauth(v));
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
        h('td', {}, can('operator') ? h('button', {class: 'link', onclick: () => deleteCartridge(L, c.barcode)}, t('delete')) : '')));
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
      await api('DELETE', '/api/libraries/' + L.id, Object.assign(reauth(v), {name: v.name, force: v.force, purge: true}));
      toast(t('library_deleted'));
      location.hash = '#/libraries';
    });
  }

  function deleteCartridge(L, bc) {
    const extra = h('div', {}, h('p', {class: 'warnbox', text: t('delete_cartridge_warning')}), field(t('type_barcode_confirm') + ' ' + bc, inp('name', '', {required: true})),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'force'}), t('force_restart')));
    askTotp(t('delete') + ' ' + bc, extra, async v => {
      await api('DELETE', '/api/libraries/' + L.id + '/cartridges/' + encodeURIComponent(bc), Object.assign(reauth(v), {name: v.name, force: v.force}));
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
      h('div', {class: 'actions'}, h('a', {class: 'btn secondary', href: '/api/v1/config/schema', download: 'kassette-config.schema.json'}, t('schema')), h('button', {class: 'btn', type: 'submit'}, t('export'))));
    ex.onsubmit = async e => {
      e.preventDefault();
      const v = form(ex);
      if (!v.passphrase) delete v.passphrase;
      try {
        const txt = await api('POST', '/api/v1/config/file/export', v);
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
        const p = await api('POST', '/api/v1/config/file/preview', v);
        res.innerHTML = '';
        const box = h('div', {});
        ['system', 'network', 'admin', 'iscsi', 'access', 'alerts', 'syslog', 'updates', 'libraries'].forEach(s => {
          const dd = p.diff[s];
          box.append(h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'sec_' + s, checked: dd.changed && !['network', 'admin', 'access'].includes(s)}),
            t('section_' + s) + ' — ' + (dd.changed ? t('changed') : t('unchanged'))));
        });
        const det = p.diff.libraries_detail.map(l => l.name + K.colon() + t('change_' + l.change) +
          (l.shape && l.shape.length ? ' (' + l.shape.join(', ') + ')' : '') +
          (l.cartridges_added && l.cartridges_added.length ? ' +' + l.cartridges_added.length + ' ' + t('cartridges') : '') +
          (l.cartridges_removed && l.cartridges_removed.length ? ' −' + l.cartridges_removed.length + ' ' + t('cartridges') : '')).join('\n');
        const ap = h('form', {}, h('h3', {text: t('differences')}), box, h('div', {class: 'diff', text: det || t('no_library_change')}),
          h('div', {class: 'warnbox', text: t('apply_file_warning')}),
          reauthField(),
          h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'force'}), t('force_restart')),
          h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('apply'))));
        ap.onsubmit = async ev => {
          ev.preventDefault();
          const w = form(ap);
          const sections = Object.keys(w).filter(k => k.startsWith('sec_') && w[k]).map(k => k.slice(4));
          try {
            const r = await api('POST', '/api/v1/config/file/apply', Object.assign(v, reauth(w), {sections, force: w.force}));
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

  // ------------------------------------------------------------------ Sauvegarde de l'application (.kbak)
  // (norme commune des applis : fichier de sauvegarde ≠ fichier de configuration ; destinations SMB, NFS, SFTP)
  const WEEKDAYS = ['day_0', 'day_1', 'day_2', 'day_3', 'day_4', 'day_5', 'day_6'];
  async function upload(url, f) {
    const r = await fetch(url, {method: 'POST', body: f, credentials: 'same-origin', headers: {'X-Kassette-Lang': K.lang()}});
    const d = await r.json();
    if (!r.ok) throw new Error(d.key ? msgText(d.key, d.params, d.detail) : d.detail);
    return d;
  }
  // champs d'une destination : type, hôte, partage (SMB) / export (NFS) / port (SFTP), dossier, compte, mot de passe
  function destFields(d, passwordSet) {
    d = d || {};
    const typ = sel('type', [['smb', 'SMB 2/3'], ['nfs', 'NFS v3'], ['sftp', 'SFTP']], d.type || 'smb');
    const fs = {
      share: field(t('ab_share'), inp('partage', d.partage || '', {placeholder: 'backups'})),
      export: field(t('ab_export'), inp('export', d.export || '', {placeholder: '/srv/backups', class: 'mono'})),
      port: field(t('ab_port'), inp('port', d.port || 22, {type: 'number', min: 1, max: 65535})),
      user: field(t('username'), inp('utilisateur', d.utilisateur || '', {autocomplete: 'off'})),
      domain: field(t('ab_domain'), inp('domaine', d.domaine || '', {autocomplete: 'off'})),
      pw: field(t('password'), inp('dest_password', '', {type: 'password', autocomplete: 'new-password', placeholder: passwordSet ? t('ab_unchanged') : ''})),
    };
    const box = h('div', {class: 'dest'},
      h('div', {class: 'grid3'}, field(t('ab_dest_type'), typ), field(t('ab_host'), inp('hote', d.hote || '', {placeholder: 'nas.example.com', class: 'mono'})),
        field(t('ab_folder'), inp('chemin', d.chemin || '', {placeholder: 'kassette', class: 'mono'}))),
      h('div', {class: 'grid3'}, fs.share, fs.export, fs.port, fs.user, fs.domain, fs.pw),
      passwordSet ? h('p', {class: 'muted small', text: t('secret_set')}) : '');
    const sync = () => {
      const v = typ.value;
      fs.share.hidden = v !== 'smb'; fs.domain.hidden = v !== 'smb'; fs.export.hidden = v !== 'nfs'; fs.port.hidden = v !== 'sftp';
      fs.user.hidden = v === 'nfs'; fs.pw.hidden = v === 'nfs';
    };
    typ.onchange = sync;
    sync();
    box.value = () => {
      const v = form(box);
      return {destination: {type: v.type, hote: v.hote.trim(), partage: v.partage, export: v.export, chemin: v.chemin, port: v.port || 22,
        utilisateur: v.utilisateur, domaine: v.domaine}, password: v.dest_password};
    };
    return box;
  }
  function abState(s) {
    const dl = h('dl', {class: 'kv'});
    const add = (k, v, cls) => dl.append(h('dt', {text: t(k)}), h('dd', {class: cls || '', text: v}));
    add('ab_schedule', s.enabled ? t('ab_enabled') : t('ab_disabled'), s.enabled ? 'ok' : 'muted');
    if (s.next) add('ab_next', when(s.next));
    if (s.destination) add('ab_destination', s.destination, 'mono');
    add('ab_last_ok', s.last_ok ? when(s.last_ok.ts) + ' · ' + s.last_ok.file : t('never'), s.last_ok ? '' : 'muted');
    if (s.last_error) add('ab_last_error', when(s.last_error.ts) + ' · ' + (K.lang() === 'fr' ? s.last_error.error_fr || s.last_error.error : s.last_error.error),
      s.last && !s.last.ok ? 'danger' : 'muted');
    if (s.running) add('ab_running', t('yes'), 'warn');
    return dl;
  }
  // restauration : fichier envoyé, fichier local ou fichier de la destination, phrase de passe, aperçu, confirmation
  // opts.setup : assistant (session d'enrôlement), sinon session administrateur (code TOTP ou mot de passe)
  function restorePanel(opts) {
    const base = opts.setup ? '/api/v1/setup/restore' : '/api/v1/appbackup';
    const extra = () => (opts.setup ? {session: opts.session()} : {});
    const src = sel('src', [['file', t('ab_src_file')], ['destination', t('ab_src_destination')]].concat(opts.local ? [['local', t('ab_src_local')]] : []), opts.name ? 'local' : 'file');
    const file = h('input', {type: 'file', accept: '.kbak'});
    const dest = destFields(opts.dest);
    const remote = sel('name', [], '');
    const listBtn = h('button', {class: 'btn secondary', type: 'button'}, t('ab_list_files'));
    const destBox = h('div', {}, dest, h('div', {class: 'actions'}, listBtn), field(t('ab_file'), remote));
    const fileBox = field(t('ab_file'), file);
    const pass = field(t('ab_passphrase'), inp('passphrase', '', {type: 'password', autocomplete: 'off', required: true}));
    const net = h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'network'}), t('ab_restore_network'));
    const out = h('div', {});
    const re = opts.setup ? '' : reauthField();
    const go = h('button', {class: 'btn', type: 'button', disabled: true}, t('ab_restore'));
    const box = h('div', {class: 'restore'}, field(t('ab_source'), src), fileBox, destBox, pass,
      net, h('p', {class: 'muted small', text: t('ab_restore_network_help')}), out, re,
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => doPreview()}, t('preview')), go));
    const syncSrc = () => { fileBox.hidden = src.value !== 'file'; destBox.hidden = src.value !== 'destination'; go.disabled = true; };
    src.onchange = syncSrc;
    syncSrc();
    listBtn.onclick = async () => {
      try {
        const dv = dest.value();
        const r = opts.setup ? await api('POST', base + '/destination', Object.assign(extra(), {destination: dv.destination, destination_password: dv.password}))
          : await api('POST', '/api/v1/appbackup/destination', {destination: dv.destination, password: dv.password});
        remote.innerHTML = '';
        r.files.slice().reverse().forEach(f => remote.append(h('option', {value: f.nom}, f.nom + ' · ' + bytes(f.taille))));
        toast(t('ab_files_found', {n: r.files.length}));
      } catch (x) { toast(x.message, true); }
    };
    let chosen = null;
    async function source() {
      if (src.value === 'local') return {source: 'local', name: opts.name};
      if (src.value === 'file') {
        if (!file.files[0]) throw new Error(t('ab_choose_file'));
        if (!chosen || chosen.f !== file.files[0]) {
          const url = base + '/upload?name=' + encodeURIComponent(file.files[0].name) + (opts.setup ? '&session=' + encodeURIComponent(opts.session()) : '');
          chosen = {f: file.files[0], name: (await upload(url, file.files[0])).name};
        }
        return {source: 'local', name: chosen.name};
      }
      const dv = dest.value();
      if (!remote.value) throw new Error(t('ab_choose_file'));
      return {source: 'destination', name: remote.value, destination: dv.destination, destination_password: dv.password};
    }
    async function doPreview() {
      try {
        const body = Object.assign(extra(), await source(), {passphrase: form(pass).passphrase});
        const p = await api('POST', base + '/preview', body);
        const e = p.entete, x = p.extra || {};
        out.innerHTML = '';
        out.append(h('div', {class: 'okbox'}, h('dl', {class: 'kv'},
          h('dt', {text: t('ab_file')}), h('dd', {class: 'mono', text: e.fichier}),
          h('dt', {text: t('hostname')}), h('dd', {text: e.host}), h('dt', {text: t('version')}), h('dd', {text: e.version}),
          h('dt', {text: t('date')}), h('dd', {text: new Date(e.created).toLocaleString(K.lang())}),
          h('dt', {text: t('ab_elements')}), h('dd', {text: String(p.elements.length)}),
          h('dt', {text: t('libraries')}), h('dd', {text: (x.libraries || []).map(l => l.name + ' (' + l.serial + ', ' + l.cartridges + ')').join(', ') || '—'}),
          h('dt', {text: t('ab_cartridge_data')}), h('dd', {text: x.cartridges_data ? t('yes') : t('no')}))),
          h('p', {class: 'warnbox', text: t('ab_restore_warning')}));
        go.disabled = false;
        go.onclick = async () => {
          go.disabled = true;
          try {
            const r = await api('POST', base + '/' + (opts.setup ? 'apply' : 'restore'),
              Object.assign(body, {network: form(net).network}, opts.setup ? {} : reauth(form(box))));
            opts.done(r);
          } catch (x) { go.disabled = false; toast(x.message, true); }
        };
      } catch (x) { go.disabled = true; toast(x.message, true); }
    }
    return box;
  }
  function restoredInfo(r) {
    return h('div', {}, h('div', {class: 'okbox', text: t('ab_restored', {file: r.restored.file, host: r.restored.host, version: r.restored.version})}),
      r.before ? h('p', {class: 'muted small', text: t('ab_before', {file: r.before.file})}) : '',
      h('p', {class: 'muted', text: r.tls_changed ? t('ab_restored_tls') : t('ab_restored_signin')}),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'button', onclick: () => { location.hash = '#/'; location.reload(); }}, t('sign_in'))));
  }
  // réglages de la sauvegarde planifiée (page et étape de l'assistant)
  function scheduleForm(st, wizard, after) {
    const s = st || {};
    const dest = destFields(s.destination, s.password_set);
    const day = sel('jour', WEEKDAYS.map((k, i) => [i, t(k)]), s.jour || 0);
    const dayF = field(t('ab_day'), day);
    const freq = sel('frequence', [['quotidienne', t('ab_daily')], ['hebdomadaire', t('ab_weekly')]], s.frequence || 'quotidienne');
    freq.onchange = () => { dayF.hidden = freq.value !== 'hebdomadaire'; };
    dayF.hidden = freq.value !== 'hebdomadaire';
    const f = h('form', {},
      wizard ? '' : h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'actif', checked: !!s.actif}), t('ab_enable')),
      h('div', {class: 'grid3'}, field(t('ab_frequency'), freq), field(t('ab_time'), inp('heure', s.heure || '02:00', {type: 'time', required: true})), dayF,
        field(t('ab_retention'), inp('retention', s.retention || 14, {type: 'number', min: 1, max: 365}))),
      h('h3', {text: t('ab_destination')}), dest,
      h('h3', {text: t('ab_passphrase')}), h('p', {class: 'muted small', text: t('ab_passphrase_help')}),
      h('div', {class: 'grid3'}, field(t('ab_passphrase'), inp('passphrase', '', {type: 'password', minlength: 12, autocomplete: 'new-password', placeholder: s.passphrase_set ? t('ab_unchanged') : ''})),
        field(t('ab_passphrase_confirm'), inp('passphrase2', '', {type: 'password', minlength: 12, autocomplete: 'new-password'}))),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'cartouches', checked: !!(s.options && s.options.cartouches)}), t('ab_include_cartridges')),
      h('p', {class: 'muted small', text: t('ab_include_cartridges_help')}),
      h('div', {class: 'actions'},
        wizard ? h('button', {class: 'btn secondary', type: 'button', onclick: () => after(false)}, t('ab_later')) : '',
        h('button', {class: 'btn secondary', type: 'button', onclick: async () => {
          try { const dv = dest.value(); const r = await api('POST', '/api/v1/appbackup/test', {destination: dv.destination, password: dv.password || null}); toast(t('ab_test_ok', {dest: r.destination})); } catch (x) { toast(x.message, true); }
        }}, t('ab_test')),
        h('button', {class: 'btn', type: 'submit'}, t('save'))));
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f), dv = dest.value();
      if (v.passphrase !== v.passphrase2) { toast(t('ab_passphrase_differ'), true); return; }
      const body = {actif: wizard ? true : v.actif, frequence: v.frequence, heure: v.heure, jour: Number(v.jour), retention: v.retention,
        destination: dv.destination, options: {cartouches: v.cartouches}, password: dv.password || null, passphrase: v.passphrase || null};
      try { await api('PUT', '/api/v1/appbackup/settings', body); toast(t('saved')); after(true); } catch (x) { toast(x.message, true); }
    };
    return f;
  }
  async function appbackupPage(soft) {
    const d = await api('GET', '/api/v1/appbackup');
    const s = d.state;
    const now = h('form', {},
      d.settings.passphrase_set ? '' : field(t('ab_passphrase'), inp('passphrase', '', {type: 'password', minlength: 12, required: true, autocomplete: 'new-password'})),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'send', checked: !!d.settings.destination.hote, disabled: !d.settings.destination.hote}), t('ab_send')),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'cartridges', checked: !!d.settings.options.cartouches}), t('ab_include_cartridges')),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit', disabled: s.running}, t('ab_run_now'))));
    now.onsubmit = async e => {
      e.preventDefault();
      const v = form(now);
      try { await api('POST', '/api/v1/appbackup/run', {passphrase: v.passphrase || null, send: v.send, cartridges: v.cartridges}); toast(t('ab_started')); route(); } catch (x) { toast(x.message, true); }
    };
    const tb = h('table', {}, h('tr', {}, ...['ab_file', 'date', 'hostname', 'version', 'ab_size', 'ab_actions'].map(k => h('th', {text: t(k)}))));
    d.local.forEach(f => tb.append(h('tr', {},
      h('td', {class: 'mono', text: f.nom}), h('td', {text: f.created ? new Date(f.created).toLocaleString(K.lang()) : '—'}), h('td', {text: f.host || '—'}),
      h('td', {text: f.version || '—'}), h('td', {text: bytes(f.taille)}),
      h('td', {class: 'nowrap'}, h('a', {class: 'link', href: '/api/v1/appbackup/files/' + encodeURIComponent(f.nom), download: f.nom}, t('download')), ' · ',
        h('button', {class: 'link', onclick: () => restoreDialog({local: true, name: f.nom})}, t('ab_restore')), ' · ',
        h('button', {class: 'link danger', onclick: async () => { try { await api('DELETE', '/api/v1/appbackup/files/' + encodeURIComponent(f.nom)); toast(t('deleted')); route(); } catch (x) { toast(x.message, true); } }}, t('delete'))))));
    const remote = h('div', {});
    const showRemote = async () => {
      try {
        const r = await api('GET', '/api/v1/appbackup/destination');
        const rt = h('table', {}, h('tr', {}, h('th', {text: t('ab_file')}), h('th', {text: t('ab_size')}), h('th', {text: t('ab_actions')})));
        r.files.slice().reverse().forEach(f => rt.append(h('tr', {}, h('td', {class: 'mono', text: f.nom}), h('td', {text: bytes(f.taille)}),
          h('td', {}, h('button', {class: 'link', onclick: () => restoreRemote(f.nom)}, t('ab_restore'))))));
        remote.innerHTML = '';
        remote.append(h('p', {class: 'mono small', text: r.destination}), r.files.length ? rt : h('p', {class: 'muted', text: t('ab_no_file')}));
      } catch (x) { toast(x.message, true); }
    };
    function restoreRemote(name) {
      const pass = inp('passphrase', '', {type: 'password', required: true, autocomplete: 'off'});
      askTotp(t('ab_restore') + ' ' + name, h('div', {}, h('p', {class: 'warnbox', text: t('ab_restore_warning')}), field(t('ab_passphrase'), pass),
        h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'network'}), t('ab_restore_network'))), async v => {
        const r = await api('POST', '/api/v1/appbackup/restore', Object.assign(reauth(v), {source: 'destination', name, passphrase: v.passphrase, network: v.network}));
        modal(restoredInfo(r));
      });
    }
    function restoreDialog(o) {
      const close = modal(h('div', {}, h('h2', {text: t('ab_restore')}),
        restorePanel(Object.assign({}, o, {done: r => { close(); modal(restoredInfo(r)); }})),
        h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: () => close()}, t('cancel')))));
    }
    page(t('nav_appbackup'), null,
      h('div', {class: 'card wide'}, h('p', {text: t('ab_help')}), h('p', {class: 'muted small'}, t('ab_help_config') + ' ', h('a', {href: '#/config', text: t('configuration')}))),
      card(t('ab_status'), abState(s)),
      card(t('ab_run_now'), now),
      wide(t('ab_scheduled'), scheduleForm(d.settings, false, () => route())),
      h('div', {class: 'card wide'}, h('div', {class: 'bar'}, h('h2', {text: t('ab_local_files')}), h('span', {class: 'spacer'}),
        h('button', {class: 'btn secondary', onclick: () => restoreDialog({})}, t('ab_restore_other'))),
        d.local.length ? tb : h('p', {class: 'muted', text: t('ab_no_file')})),
      d.settings.destination.hote ? h('div', {class: 'card wide'}, h('div', {class: 'bar'}, h('h2', {text: t('ab_remote_files')}), h('span', {class: 'spacer'}),
        h('button', {class: 'btn secondary', onclick: showRemote}, t('ab_list_files'))), remote) : '');
    if (s.running) timer = setTimeout(() => route(true), 3000);
  }

  // ------------------------------------------------------------------ Administration
  const split = x => (x || '').split(/[\s,]+/).filter(Boolean);
  const lines = x => (x || '').split('\n').map(l => l.trim()).filter(Boolean);
  function page(title, help, ...cards) {
    main.innerHTML = '';
    main.append(h('h1', {text: title}), help ? h('p', {class: 'muted', text: help}) : '', h('div', {class: 'cards'}, ...cards.filter(Boolean)));
  }
  function card(title, ...kids) { return h('div', {class: 'card'}, h('h2', {text: title}), ...kids); }
  function wide(title, ...kids) { return h('div', {class: 'card wide'}, h('h2', {text: title}), ...kids); }
  function groupFields(g) {
    return h('div', {class: 'grid3'},
      field(t('role_admin'), h('textarea', {name: 'g_admin', rows: 2, text: (g.admin || []).join('\n')})),
      field(t('role_operator'), h('textarea', {name: 'g_operator', rows: 2, text: (g.operator || []).join('\n')})),
      field(t('role_reader'), h('textarea', {name: 'g_reader', rows: 2, text: (g.reader || []).join('\n')})));
  }
  const groupsOf = v => ({admin: lines(v.g_admin), operator: lines(v.g_operator), reader: lines(v.g_reader)});
  const onOff = b => h('span', {class: 'pill ' + (b ? 'ok' : 'muted'), text: b ? t('enabled') : t('disabled')});

  // Keycloak (OIDC) : Issuer, Client, Secret du client (jamais relu), claim des groupes, groupes → rôles
  function oidcForm(o, inCard) {
    const f = h('form', {class: inCard ? 'card' : 'subcard'}, h('h2', {text: t('keycloak')}),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'enabled', checked: o.enabled}), t('enable_method')),
      h('div', {class: 'grid2'}, field(t('issuer'), inp('issuer', o.issuer, {placeholder: 'https://keycloak.example.com/realms/example'})),
        field(t('client_id'), inp('client_id', o.client_id)),
        field(t('client_secret'), inp('secret', '', {type: 'password', autocomplete: 'off', placeholder: o.secret_set ? t('unchanged') : ''})),
        field(t('groups_claim'), inp('groups_claim', o.groups_claim))),
      h('h3', {text: t('groups_roles')}), groupFields(o.groups),
      h('p', {class: 'muted small', text: t('oidc_redirect') + ' ' + location.origin + '/auth/callback'}),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: async () => {
        try { const r = await api('POST', '/api/v1/access/oidc/test', body()); toast(t('test_ok') + K.colon() + r.issuer); } catch (x) { toast(x.message, true); }
      }}, t('test')), h('button', {class: 'btn', type: 'submit'}, t('save'))));
    const body = () => { const v = form(f); return {enabled: v.enabled, issuer: v.issuer.trim(), client_id: v.client_id.trim(), secret: v.secret ? v.secret : null,
      scopes: o.scopes, groups_claim: v.groups_claim.trim() || 'groups', username_claim: o.username_claim, groups: groupsOf(v)}; };
    f.onsubmit = async e => { e.preventDefault(); try { await api('PUT', '/api/v1/access/oidc', body()); toast(t('saved')); } catch (x) { toast(x.message, true); } };
    return f;
  }
  // Active Directory (LDAPS) : serveurs, base, compte de liaison, CA, groupes → rôles, test
  function adForm(a, inCard) {
    const f = h('form', {class: inCard ? 'card' : 'subcard'}, h('h2', {text: t('active_directory')}),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'enabled', checked: a.enabled}), t('enable_method')),
      h('div', {class: 'grid2'}, field(t('ldaps_servers'), h('textarea', {name: 'servers', rows: 2, placeholder: 'ldaps://dc01.example.lan:636', text: a.servers.join('\n')})),
        field(t('base_dn'), inp('base_dn', a.base_dn, {placeholder: 'DC=example,DC=lan'})),
        field(t('bind_dn'), inp('bind_dn', a.bind_dn, {placeholder: 'CN=svc-kassette,OU=Services,DC=example,DC=lan'})),
        field(t('bind_password'), inp('password', '', {type: 'password', autocomplete: 'off', placeholder: a.password_set ? t('unchanged') : ''})),
        field(t('user_attribute'), inp('user_attribute', a.user_attribute)),
        field(t('ca_pem'), h('textarea', {name: 'ca_pem', rows: 2, placeholder: '-----BEGIN CERTIFICATE-----', text: a.ca_pem}))),
      h('h3', {text: t('groups_roles')}), groupFields(a.groups),
      h('div', {class: 'grid2'}, field(t('test_user'), inp('test_user', '', {autocomplete: 'off'})), field(t('test_password'), inp('test_password', '', {type: 'password', autocomplete: 'off'}))),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: async () => {
        try { const r = await api('POST', '/api/v1/access/ad/test', body(true)); toast(t('test_ok') + K.colon() + r.server + (r.user ? ' · ' + r.user + ' · ' + (r.role ? t('role_' + r.role) : t('no_role')) : '')); } catch (x) { toast(x.message, true); }
      }}, t('test')), h('button', {class: 'btn', type: 'submit'}, t('save'))));
    const body = test => { const v = form(f); const b = {enabled: v.enabled, servers: lines(v.servers), base_dn: v.base_dn.trim(), bind_dn: v.bind_dn.trim(),
      password: v.password ? v.password : null, user_attribute: v.user_attribute.trim() || 'sAMAccountName', ca_pem: v.ca_pem.trim(), groups: groupsOf(v)};
      if (test) { b.test_user = v.test_user || null; b.test_password = v.test_password || null; } return b; };
    f.onsubmit = async e => { e.preventDefault(); try { await api('PUT', '/api/v1/access/ad', body(false)); toast(t('saved')); } catch (x) { toast(x.message, true); } };
    return f;
  }

  async function accessPage() {
    const a = await api('GET', '/api/v1/access');
    const methods = card(t('sign_in_methods'), h('table', {},
      h('tr', {}, h('td', {text: t('keycloak')}), h('td', {}, onOff(a.oidc.enabled))),
      h('tr', {}, h('td', {text: t('active_directory')}), h('td', {}, onOff(a.ad.enabled))),
      h('tr', {}, h('td', {text: t('local_accounts')}), h('td', {}, onOff(true), ' ', h('span', {class: 'muted small', text: t('local_always')})))));
    // comptes locaux
    const lt = h('table', {}, h('tr', {}, ...['username', 'role', 'totp_short', 'last_login', ''].map(k => h('th', {text: k ? t(k) : ''}))));
    a.local.forEach(u => lt.append(h('tr', {}, h('td', {class: 'mono', text: u.username + (u.primary ? ' ★' : '')}), h('td', {text: t('role_' + u.role)}),
      h('td', {text: u.totp ? t('yes') : t('no')}), h('td', {text: u.last_login ? when(u.last_login) : '—'}),
      h('td', {class: 'nowrap'}, u.totp ? h('button', {class: 'link', onclick: async () => { try { await api('POST', '/api/v1/access/local/' + encodeURIComponent(u.username) + '/totp-reset'); toast(t('saved')); route(); } catch (x) { toast(x.message, true); } }}, t('totp_reset')) : '',
        u.primary ? '' : h('button', {class: 'link danger', onclick: () => askTotp(t('delete') + ' ' + u.username, null, async v => { await api('DELETE', '/api/v1/access/local/' + encodeURIComponent(u.username), reauth(v)); toast(t('deleted')); route(); })}, t('delete'))))));
    const addf = h('form', {class: 'inline'}, inp('username', '', {placeholder: t('username'), required: true, pattern: '[a-z][a-z0-9_\\-]{2,31}'}),
      sel('role', [['reader', t('role_reader')], ['operator', t('role_operator')], ['admin', t('role_admin')]], 'reader'),
      inp('password', '', {type: 'password', placeholder: t('password_12'), minlength: 12, required: true, autocomplete: 'new-password'}),
      h('button', {class: 'btn', type: 'submit'}, t('add')));
    addf.onsubmit = async e => { e.preventDefault(); try { await api('POST', '/api/v1/access/local', form(addf)); toast(t('saved')); route(); } catch (x) { toast(x.message, true); } };
    const local = wide(t('local_accounts'), h('p', {class: 'muted small', text: t('local_help')}), lt, h('h3', {text: t('add_account')}), addf);
    // jetons d'API
    const tt = h('table', {}, h('tr', {}, ...['name', 'role', 'expires', 'last_used', 'created_by', ''].map(k => h('th', {text: k ? t(k) : ''}))));
    a.tokens.forEach(x => tt.append(h('tr', {}, h('td', {text: x.name}), h('td', {text: t('role_' + x.role)}), h('td', {text: x.expires ? when(x.expires) : t('never')}),
      h('td', {text: x.last_used ? when(x.last_used) : '—'}), h('td', {class: 'mono', text: x.created_by}),
      h('td', {}, h('button', {class: 'link danger', onclick: async () => { try { await api('DELETE', '/api/v1/access/tokens/' + x.id); toast(t('revoked')); route(); } catch (e) { toast(e.message, true); } }}, t('revoke'))))));
    const tf = h('form', {class: 'inline'}, inp('name', '', {placeholder: t('name'), required: true, pattern: '[A-Za-z0-9 ._\\-]{1,64}'}),
      sel('role', [['reader', t('role_reader')], ['operator', t('role_operator')], ['admin', t('role_admin')]], 'reader'),
      inp('days', 90, {type: 'number', min: 1, max: 3650, title: t('days')}), h('button', {class: 'btn', type: 'submit'}, t('create')));
    tf.onsubmit = async e => {
      e.preventDefault();
      try {
        const r = await api('POST', '/api/v1/access/tokens', form(tf));
        const close = modal(h('div', {}, h('h2', {text: t('token_created')}), h('p', {class: 'warnbox', text: t('token_once')}),
          h('code', {class: 'mono uri secret', text: r.value}), h('p', {class: 'muted small', text: t('token_usage')}),
          h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'button', onclick: () => { close(); route(); }}, t('close')))));
      } catch (x) { toast(x.message, true); }
    };
    const tokens = wide(t('api_tokens'), tt, h('h3', {text: t('create_token')}), tf);
    // SSH de maintenance
    const kt = h('table', {}, h('tr', {}, ...['type', 'fingerprint', 'comment'].map(k => h('th', {text: t(k)}))));
    a.ssh.keys.forEach(k => kt.append(h('tr', {}, h('td', {text: k.type}), h('td', {class: 'mono', text: k.fingerprint}), h('td', {text: k.comment}))));
    const kf = h('form', {}, h('textarea', {name: 'keys', rows: 3, placeholder: t('ssh_key_placeholder'), text: a.ssh.keys.map(k => k.key).join('\n')}),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('save'))));
    kf.onsubmit = async e => { e.preventDefault(); try { await api('PUT', '/api/v1/access/ssh', {keys: lines(form(kf).keys)}); toast(t('saved')); route(); } catch (x) { toast(x.message, true); } };
    const ssh = wide(t('ssh_access'), h('p', {class: 'muted small', text: t('ssh_help')}), kt, kf);
    page(t('nav_access'), t('access_help'), methods, oidcForm(a.oidc, true), adForm(a.ad, true), local, tokens, ssh);
  }

  // Réglages : export iSCSI (propre à kassette)
  async function settingsPage() {
    const s = await api('GET', '/api/v1/settings');
    const f = h('form', {class: 'card wide'}, h('h2', {text: t('iscsi')}),
      h('div', {class: 'grid2'}, field(t('portals_help'), inp('portals', s.iscsi.portals.join(' '), {placeholder: '0.0.0.0:3260'})),
        field(t('allowed_networks'), inp('allowed_networks', s.iscsi.allowed_networks.join(' '), {placeholder: '192.0.2.0/24'})),
        field(t('base_name_opt'), inp('base_name', s.iscsi.base_name || ''))),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('apply'))));
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      try { await api('PUT', '/api/v1/settings', {iscsi: {base_name: v.base_name || null, portals: split(v.portals), allowed_networks: split(v.allowed_networks)}}); toast(t('applied')); } catch (x) { toast(x.message, true); }
    };
    page(t('nav_settings'), t('settings_help'), f);
  }

  // Système : Machine, Réglages de la machine, Réseau, Certificat HTTPS, Alimentation
  async function systemPage() {
    const [s, tls] = await Promise.all([api('GET', '/api/v1/system'), api('GET', '/api/v1/system/tls')]);
    const i = s.info || {};
    const adm = can('admin');
    const machine = card(t('machine'), h('dl', {class: 'kv'},
      h('dt', {text: t('hostname')}), h('dd', {text: s.system.hostname}),
      h('dt', {text: t('os')}), h('dd', {text: i.os || '—'}),
      h('dt', {text: t('version')}), h('dd', {text: 'kassette ' + s.version}),
      h('dt', {text: t('uptime')}), h('dd', {text: i.uptime ? Math.floor(i.uptime / 3600) + ' h ' + Math.floor(i.uptime % 3600 / 60) + ' min' : '—'}),
      h('dt', {text: t('load')}), h('dd', {text: (i.load || []).map(x => x.toFixed(2)).join(' ') || '—'}),
      h('dt', {text: t('memory')}), h('dd', {text: i.mem_total ? bytes(i.mem_total - i.mem_available) + ' / ' + bytes(i.mem_total) : '—'}),
      h('dt', {text: t('time')}), h('dd', {class: i.time_synced ? 'ok' : 'warn', text: new Date().toLocaleString(K.lang()) + ' · ' + (i.time_synced ? t('synced') : t('not_synced'))}),
      h('dt', {text: t('timezone')}), h('dd', {text: s.system.timezone}),
      h('dt', {text: t('ntp_servers')}), h('dd', {class: 'mono', text: s.system.ntp.join(', ')})));
    const hf = h('form', {class: 'card'}, h('h2', {text: t('machine_settings')}),
      field(t('hostname'), inp('hostname', s.system.hostname, {pattern: '[a-z][a-z0-9-]{0,62}', required: true})),
      field(t('timezone'), inp('timezone', s.system.timezone, {required: true})),
      field(t('ntp_servers'), inp('ntp', s.system.ntp.join(' '))),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('save'))));
    hf.onsubmit = async e => { e.preventDefault(); const v = form(hf); try { await api('PUT', '/api/v1/system/host', {hostname: v.hostname, timezone: v.timezone, ntp: split(v.ntp)}); toast(t('applied')); route(); } catch (x) { toast(x.message, true); } };
    const nf = h('form', {class: 'card'}, h('h2', {text: t('network')}),
      h('div', {class: 'grid2'}, field(t('net_mode'), sel('mode', [['dhcp', 'DHCP'], ['static', t('static')]], s.network.mode)),
        field(t('interface'), inp('interface', s.network.interface)),
        field(t('address_cidr'), inp('address', s.network.address || '', {placeholder: '192.0.2.10/24'})),
        field(t('gateway'), inp('gateway', s.network.gateway || '')),
        field(t('dns'), inp('dns', (s.network.dns || []).join(' '))),
        field(t('search_domain'), inp('search', (s.network.search || []).join(' ')))),
      h('p', {class: 'muted small', text: t('addresses') + K.colon() + ((i.addresses || []).map(a => a.address).join(', ') || '—')}),
      reauthField(),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('apply'))));
    nf.onsubmit = async e => {
      e.preventDefault();
      const v = form(nf);
      try { await api('PUT', '/api/v1/system/network', Object.assign(reauth(v), {network: {interface: v.interface || 'auto', mode: v.mode, address: v.address || null, gateway: v.gateway || null, dns: split(v.dns), search: split(v.search)}})); toast(t('applied')); } catch (x) { toast(x.message, true); }
    };
    const cert = card(t('https_cert'), h('dl', {class: 'kv'},
      h('dt', {text: t('subject')}), h('dd', {class: 'mono', text: tls.subject || '—'}),
      h('dt', {text: t('issuer_cert')}), h('dd', {class: 'mono', text: (tls.issuer || '—') + (tls.self_signed ? ' (' + t('self_signed') + ')' : '')}),
      h('dt', {text: t('validity')}), h('dd', {text: tls.not_before ? when(tls.not_before) + ' → ' + when(tls.not_after) : '—'}),
      h('dt', {text: 'SHA-256'}), h('dd', {class: 'mono small', text: tls.sha256 || '—'}),
      h('dt', {text: t('names')}), h('dd', {class: 'mono', text: (tls.san || []).join(', ')})),
      adm ? h('div', {class: 'actions'},
        h('button', {class: 'btn secondary', type: 'button', onclick: () => askTotp(t('regen_selfsigned'), h('p', {class: 'muted', text: t('cert_restart')}), async v => { await api('POST', '/api/v1/system/tls/selfsigned', reauth(v)); toast(t('applied')); })}, t('regen_selfsigned')),
        h('button', {class: 'btn', type: 'button', onclick: () => askTotp(t('import_cert'), h('div', {}, field(t('cert_pem'), h('textarea', {name: 'cert', rows: 4, required: true})), field(t('key_pem'), h('textarea', {name: 'key', rows: 4, required: true})), h('p', {class: 'muted small', text: t('cert_restart')})),
          async v => { await api('PUT', '/api/v1/system/tls', Object.assign(reauth(v), {cert: v.cert, key: v.key})); toast(t('applied')); })}, t('import_cert'))) : '');
    const pw = card(t('power'), h('p', {class: 'muted', text: t('power_help')}),
      h('div', {class: 'bar'}, h('button', {class: 'btn secondary', onclick: () => askTotp(t('reboot'), null, v => api('POST', '/api/v1/system/power', Object.assign(reauth(v), {action: 'reboot'})))}, t('reboot')),
        h('button', {class: 'btn danger', onclick: () => askTotp(t('poweroff'), null, v => api('POST', '/api/v1/system/power', Object.assign(reauth(v), {action: 'poweroff'})))}, t('poweroff'))));
    page(t('system'), null, machine, adm && hf, adm && nf, cert, adm && pw);
  }

  // Mises à jour : version installée, disponible, notes ; source ; vérifier / appliquer
  async function updatesPage() {
    const u = await api('GET', '/api/v1/updates');
    const last = u.last || {};
    const adm = can('admin');
    const res = h('div', {});
    const st = card(t('nav_updates'), h('dl', {class: 'kv'},
      h('dt', {text: t('installed_version')}), h('dd', {text: u.current}),
      h('dt', {text: t('available_version')}), h('dd', {class: last.available ? 'ok' : '', text: last.latest ? last.latest + (last.available ? '' : ' (' + t('up_to_date') + ')') : '—'}),
      h('dt', {text: t('last_check')}), h('dd', {text: last.checked ? when(last.checked) : '—'})),
      last.notes ? h('details', {}, h('summary', {text: t('release_notes')}), h('pre', {class: 'log small', text: last.notes})) : '',
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: async () => { try { await api('POST', '/api/v1/updates/check'); route(); } catch (x) { toast(x.message, true); } }}, t('check')),
        adm && last.available ? h('button', {class: 'btn', type: 'button', onclick: () => askTotp(t('apply_update') + ' ' + last.latest, h('p', {class: 'muted', text: t('update_restart')}), async v => { await api('POST', '/api/v1/updates/apply', reauth(v)); toast(t('update_started')); })}, t('apply_update')) : ''), res);
    const sf = h('form', {class: 'card'}, h('h2', {text: t('update_source')}),
      field(t('update_source'), sel('source', [['github', t('src_github')], ['gitlab', t('src_gitlab')], ['http', t('src_http')], ['file', t('src_file')]], u.source.source)),
      field(t('source_url'), inp('url', u.source.url, {placeholder: t('source_url_placeholder')})),
      h('p', {class: 'muted small', text: t('source_help')}),
      adm ? h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('save'))) : '');
    sf.onsubmit = async e => { e.preventDefault(); try { await api('PUT', '/api/v1/updates/source', form(sf)); toast(t('saved')); route(); } catch (x) { toast(x.message, true); } };
    const file = h('input', {type: 'file', accept: '.deb'});
    const up = adm ? card(t('src_file'), h('p', {class: 'muted small', text: t('upload_help')}), file,
      u.uploaded ? h('p', {class: 'mono small', text: u.uploaded.name + ' · SHA-256 ' + u.uploaded.sha256}) : '',
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: async () => {
        if (!file.files[0]) return;
        try {
          const r = await fetch('/api/v1/updates/upload?name=' + encodeURIComponent(file.files[0].name), {method: 'POST', body: file.files[0], credentials: 'same-origin', headers: {'X-Kassette-Lang': K.lang()}});
          const d = await r.json(); if (!r.ok) throw new Error(d.key ? msgText(d.key, d.params, d.detail) : d.detail);
          toast(t('uploaded')); route();
        } catch (x) { toast(x.message, true); }
      }}, t('upload')),
      u.uploaded ? h('button', {class: 'btn', type: 'button', onclick: () => askTotp(t('apply_update') + ' ' + u.uploaded.version, h('p', {class: 'muted', text: t('update_restart')}), async v => { await api('POST', '/api/v1/updates/apply', Object.assign(reauth(v), {name: u.uploaded.name})); toast(t('update_started')); })}, t('apply_update')) : '')) : '';
    const docker = h('p', {class: 'muted small', text: t('apt_note')});
    page(t('nav_updates'), null, st, sf, up, u.log ? wide(t('install_log'), h('pre', {class: 'log', text: u.log})) : '', h('div', {class: 'card wide'}, docker));
  }

  // Alertes : problèmes en cours, serveur d'envoi, mot de passe, destinataires, essai, rapport programmé
  async function alertsPage() {
    const a = await api('GET', '/api/v1/alerts');
    const s = a.settings;
    const pt = h('table', {}, h('tr', {}, h('th', {text: t('level')}), h('th', {text: t('problem')})));
    a.problems.forEach(p => pt.append(h('tr', {}, h('td', {class: p.level === 'error' ? 'danger' : p.level === 'warning' ? 'warn' : 'muted', text: t('lvl_' + p.level)}), h('td', {text: K.lang() === 'fr' ? p.fr : p.en}))));
    const probs = wide(t('open_problems'), a.problems.length ? pt : h('p', {class: 'ok', text: t('no_problem')}),
      a.state.error ? h('p', {class: 'danger', text: t('last_send_error') + K.colon() + a.state.error}) : '',
      h('p', {class: 'muted small', text: a.state.checked ? t('last_check') + K.colon() + when(a.state.checked) : ''}));
    const prov = sel('provider', [['relay', t('smtp_relay')], ['gmail', 'Gmail'], ['m365', 'Microsoft 365'], ['outlook', 'Outlook.com']], s.smtp.provider);
    const f = h('form', {class: 'card wide'}, h('h2', {text: t('smtp_server')}),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'enabled', checked: s.enabled}), t('alerts_enable')),
      h('div', {class: 'grid3'}, field(t('provider'), prov), field(t('smtp_host'), inp('host', s.smtp.host)), field(t('port'), inp('port', s.smtp.port, {type: 'number', min: 1, max: 65535})),
        field(t('security'), sel('security', [['starttls', 'STARTTLS'], ['tls', 'TLS'], ['none', t('none')]], s.smtp.security)),
        field(t('smtp_auth'), sel('auth', [['none', t('none')], ['password', t('password')], ['xoauth2', 'OAuth 2.0 (XOAUTH2)']], s.smtp.auth)),
        field(t('username'), inp('username', s.smtp.username, {autocomplete: 'off'})),
        field(t('sender'), inp('sender', s.smtp.sender, {placeholder: 'kassette@example.com'})),
        field(t('oauth_tenant'), inp('oauth_tenant', s.smtp.oauth_tenant)), field(t('oauth_client'), inp('oauth_client_id', s.smtp.oauth_client_id))),
      field(t('recipients'), h('textarea', {name: 'recipients', rows: 2, text: s.recipients.join('\n')})),
      h('div', {class: 'grid3'}, field(t('report'), sel('report', [['off', t('report_off')], ['daily', t('report_daily')], ['weekly', t('report_weekly')]], s.report)),
        field(t('report_hour'), inp('report_hour', s.report_hour, {type: 'number', min: 0, max: 23}))),
      h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('save'))));
    prov.onchange = () => { const p = a.presets[prov.value]; if (p) { f.querySelector('[name=host]').value = p[0]; f.querySelector('[name=port]').value = p[1]; f.querySelector('[name=security]').value = p[2]; f.querySelector('[name=auth]').value = prov.value === 'gmail' ? 'password' : 'xoauth2'; } };
    f.onsubmit = async e => {
      e.preventDefault();
      const v = form(f);
      const body = {enabled: v.enabled, recipients: split(v.recipients), report: v.report, report_hour: v.report_hour,
        smtp: {provider: v.provider, host: v.host.trim(), port: v.port, security: v.security, auth: v.auth, username: v.username.trim(), sender: v.sender.trim(), oauth_tenant: v.oauth_tenant.trim() || 'common', oauth_client_id: v.oauth_client_id.trim()}};
      try { await api('PUT', '/api/v1/alerts', body); toast(t('saved')); route(); } catch (x) { toast(x.message, true); }
    };
    const pf = h('form', {class: 'card'}, h('h2', {text: t('smtp_password')}), h('p', {class: 'muted small', text: a.password_set ? t('secret_set') : t('secret_unset')}),
      inp('password', '', {type: 'password', autocomplete: 'off'}), h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'submit'}, t('save'))));
    pf.onsubmit = async e => { e.preventDefault(); try { await api('PUT', '/api/v1/alerts/secret', {password: form(pf).password || null}); toast(t('saved')); route(); } catch (x) { toast(x.message, true); } };
    const oa = card('OAuth 2.0', h('p', {class: 'muted small', text: a.oauth_set ? t('oauth_set') : t('oauth_help')}), h('div', {class: 'actions'},
      a.oauth_set ? h('button', {class: 'btn secondary', type: 'button', onclick: async () => { try { await api('DELETE', '/api/v1/alerts/oauth'); route(); } catch (x) { toast(x.message, true); } }}, t('forget')) : '',
      h('button', {class: 'btn', type: 'button', onclick: async () => {
        try {
          const d = await api('POST', '/api/v1/alerts/oauth/device');
          const close = modal(h('div', {}, h('h2', {text: 'OAuth 2.0'}), h('p', {text: t('oauth_device')}), h('p', {}, h('a', {href: d.verification_uri, target: '_blank', rel: 'noopener', text: d.verification_uri})),
            h('p', {class: 'secret big', text: d.user_code}), h('div', {class: 'actions'}, h('button', {class: 'btn', type: 'button', onclick: async () => {
              try { const r = await api('POST', '/api/v1/alerts/oauth/poll'); if (r.state === 'done') { close(); toast(t('saved')); route(); } else toast(t('oauth_pending')); } catch (x) { toast(x.message, true); }
            }}, t('oauth_done')))));
        } catch (x) { toast(x.message, true); }
      }}, t('oauth_authorize'))));
    const tf = h('form', {class: 'card'}, h('h2', {text: t('test_mail')}), inp('to', '', {placeholder: s.recipients.join(', ') || 'admin@example.com'}),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'submit'}, t('send'))));
    tf.onsubmit = async e => { e.preventDefault(); try { const r = await api('POST', '/api/v1/alerts/test', {to: split(form(tf).to)}); toast(t('mail_sent') + K.colon() + r.to.join(', ')); } catch (x) { toast(x.message, true); } };
    page(t('nav_alerts'), t('alerts_help'), probs, f, pf, oa, tf);
  }

  // Journaux : serveur syslog distant, message d'essai, paquet de logs pour le support
  async function logsPage() {
    const s = await api('GET', '/api/v1/logs/syslog');
    const f = h('form', {class: 'card wide'}, h('h2', {text: t('syslog_remote')}),
      h('label', {class: 'check'}, h('input', {type: 'checkbox', name: 'enabled', checked: s.enabled}), t('syslog_enable')),
      h('div', {class: 'grid3'}, field(t('server'), inp('host', s.host, {placeholder: 'syslog.example.com'})),
        field(t('protocol'), sel('protocol', [['udp', 'UDP'], ['tcp', 'TCP'], ['tls', t('proto_tls')]], s.protocol)),
        field(t('port'), inp('port', s.port, {type: 'number', min: 1, max: 65535})),
        field(t('severity_min'), sel('severity', ['emerg', 'alert', 'crit', 'err', 'warning', 'notice', 'info', 'debug'], s.severity))),
      field(t('ca_pem'), h('textarea', {name: 'ca_pem', rows: 2, placeholder: '-----BEGIN CERTIFICATE-----', text: s.ca_pem})),
      h('p', {class: 'muted small', text: t('syslog_help')}),
      h('div', {class: 'actions'}, h('button', {class: 'btn secondary', type: 'button', onclick: async () => { try { await api('POST', '/api/v1/logs/syslog/test'); toast(t('test_message_sent')); } catch (x) { toast(x.message, true); } }}, t('test_message')),
        h('button', {class: 'btn', type: 'submit'}, t('save'))));
    const proto = f.querySelector('[name=protocol]'), port = f.querySelector('[name=port]');
    proto.onchange = () => { port.value = proto.value === 'tls' ? 6514 : 514; };
    f.onsubmit = async e => { e.preventDefault(); const v = form(f); try { await api('PUT', '/api/v1/logs/syslog', {enabled: v.enabled, host: v.host.trim(), port: v.port, protocol: v.protocol, severity: v.severity, ca_pem: v.ca_pem.trim()}); toast(t('applied')); } catch (x) { toast(x.message, true); } };
    const b = card(t('support_bundle'), h('p', {class: 'muted small', text: t('support_help')}), h('div', {class: 'actions'}, h('a', {class: 'btn', href: '/api/v1/logs/bundle'}, t('download'))));
    page(t('nav_logs'), null, f, b);
  }

  // Journal d'audit : date, acteur, méthode, action, objet, résultat, adresse ; filtres ; vérification de la chaîne
  let afilter = 'all';
  async function auditPage() {
    const au = await api('GET', '/api/v1/audit?limit=1000');
    const filt = {all: () => true, ok: e => e.result !== 'failure', fail: e => e.result === 'failure',
      change: e => !/^auth\.|\.test$|^update\.check$|^logs\.bundle$/.test(e.action), login: e => /^auth\./.test(e.action)};
    const bar = h('div', {class: 'bar'}, ...['all', 'ok', 'fail', 'change', 'login'].map(k => h('button', {class: 'btn ' + (afilter === k ? '' : 'secondary'), type: 'button', onclick: () => { afilter = k; auditPage(); }}, t('af_' + k))),
      h('span', {class: 'spacer'}), h('button', {class: 'btn secondary', type: 'button', onclick: async () => { try { const r = await api('GET', '/api/v1/audit/verify'); toast(r.chain_ok ? t('audit_ok') : t('audit_broken'), !r.chain_ok); } catch (x) { toast(x.message, true); } }}, t('verify_chain')));
    const at = h('table', {}, h('tr', {}, ...['date', 'actor', 'method', 'action', 'object', 'result', 'address'].map(k => h('th', {text: t('col_' + k)}))));
    au.entries.filter(filt[afilter]).slice(0, 500).forEach(e => at.append(h('tr', {}, h('td', {class: 'nowrap', text: when(e.ts)}), h('td', {class: 'mono', text: e.actor}),
      h('td', {text: e.method ? t('method_' + e.method) : '—'}), h('td', {class: 'mono', text: e.action}), h('td', {class: 'mono small detail', text: JSON.stringify(e.detail)}),
      h('td', {class: e.result === 'failure' ? 'danger' : 'ok', text: e.result === 'failure' ? t('failure') : t('success')}), h('td', {class: 'mono', text: e.ip || '—'}))));
    page(t('nav_audit'), null, h('div', {class: 'card wide'}, h('p', {class: au.chain_ok ? 'ok' : 'danger', text: au.chain_ok ? t('audit_ok') : t('audit_broken')}), bar, at));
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
        h('dt', {text: t('engine')}), h('dd', {text: t('engine_value')}),
        h('dt', {text: t('trademarks')}), h('dd', {class: 'muted', text: t('trademarks_value')})),
      h('blockquote', {class: 'about-slogan'}, h('p', {text: t('slogan_1')}), h('p', {class: 'about-slogan-2', text: t('slogan_2')})),
      me ? h('div', {class: 'actions left'}, h('button', {class: 'btn secondary', type: 'button', onclick: async () => {
        try { const r = await api('POST', '/api/v1/updates/check'); toast(r.available ? t('update_available', {v: r.latest}) : t('up_to_date') + (r.latest ? ' (' + r.latest + ')' : '')); } catch (x) { toast(x.message, true); }
      }}, t('check_updates'))) : '',
      h('p', {class: 'warnbox', text: t('airgap_warning')}))));
  }

  // Ports : section commune (ports-view.js) ; données générées par tools/docs/schema-ports.py (ports-data.js, ports.css)
  function portsPage() {
    main.innerHTML = '';
    const box = h('div', {class: 'ports-view'});
    const draw = () => window.PortsView.render(box, window.PORTS_DATA, K.lang(), window.KTheme.get());
    main.append(h('h1', {text: t('ports')}), h('div', {class: 'cards'}, h('div', {class: 'card wide'}, box)));
    draw();
    // thème changé depuis le menu : redessiner tant que la page est affichée
    const obs = new MutationObserver(() => { if (box.isConnected) draw(); else obs.disconnect(); });
    obs.observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
  }

  // ------------------------------------------------------------------ routage
  const PAGES = {'#/libraries': [libraries, 'reader'], '#/journal': [journal, 'reader'], '#/access': [accessPage, 'admin'],
    '#/settings': [settingsPage, 'admin'], '#/system': [systemPage, 'reader'], '#/updates': [updatesPage, 'reader'],
    '#/config': [configPage, 'admin'], '#/appbackup': [appbackupPage, 'admin'], '#/alerts': [alertsPage, 'admin'], '#/logs': [logsPage, 'admin'],
    '#/audit': [auditPage, 'reader'], '#/ports': [portsPage, 'reader']};
  async function route(soft) {
    clearTimeout(timer);
    if (!$('#modal').hidden && soft) { timer = setTimeout(() => route(true), 3000); return; }
    chrome();
    const hsh = (location.hash || '#/').split('?')[0];
    if (hsh === '#/about') return aboutPage().catch(x => toast(x.message, true));
    if (!me) return loginPage().catch(x => toast(x.message, true));
    if (me.wizard_pending && !soft) return wizardRest().catch(x => toast(x.message, true));
    try {
      if (hsh === '#/' || hsh === '' || hsh === '#/login') await dashboard();
      else if (hsh.startsWith('#/library/')) await library(Number(hsh.split('/')[2]), soft);
      else if (PAGES[hsh] && can(PAGES[hsh][1])) await PAGES[hsh][0](soft);
      else location.hash = '#/';
    } catch (x) {
      toast(x.message, true);
      if (soft) timer = setTimeout(() => route(true), 5000);
    }
  }

  async function start() {
    try { me = await api('GET', '/api/v1/me'); } catch (x) { me = null; }
    route();
    if (me && me.ovf_password && !me.wizard_pending) ovfPasswordOffer();
  }

  window.addEventListener('hashchange', () => route());
  userMenu();
  translateStatic();
  start();
})();
