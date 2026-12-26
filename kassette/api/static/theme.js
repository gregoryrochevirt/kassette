/* kassette — thème clair / sombre. Chargé dans <head> avant l'affichage (pas de flash) : réglage mémorisé
   (auto / light / dark), « auto » suit prefers-color-scheme du système, en direct. */
(function () {
  'use strict';
  var KEY = 'kassette.theme';
  try { if (!localStorage.getItem(KEY) && localStorage.getItem('kassette-theme')) localStorage.setItem(KEY, localStorage.getItem('kassette-theme')); } catch (e) { /* stockage refusé */ }
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function pref() {
    try { var v = localStorage.getItem(KEY); return v === 'light' || v === 'dark' ? v : 'auto'; } catch (e) { return 'auto'; }
  }
  function apply() {
    var p = pref();
    var dark = p === 'dark' || (p === 'auto' && mq && mq.matches);
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
  }
  apply();
  if (mq) {
    if (mq.addEventListener) mq.addEventListener('change', apply); else if (mq.addListener) mq.addListener(apply);
  }
  window.addEventListener('storage', function (e) { if (e.key === KEY) apply(); });
  window.KTheme = {
    get: pref,
    set: function (v) { try { localStorage.setItem(KEY, v); } catch (e) { /* stockage refusé : réglage non mémorisé */ } apply(); }
  };
})();
