/* Ouverture AL KALIM : la vidéo du logo, une fois par jour et par navigateur. Clic sur « Passer » ou Échap pour l'écourter. */
(function () {
  var base = '/static/video/', cle = 'alkalim-ouverture', jour = new Date().toDateString();
  try {
    if (localStorage.getItem(cle) === jour || matchMedia('(prefers-reduced-motion:reduce)').matches || (navigator.connection || {}).saveData) return;
    localStorage.setItem(cle, jour);
  } catch (e) { return; }
  var d = document.createElement('dialog'), v = document.createElement('video'), b = document.createElement('button'), s = document.createElement('style');
  if (!d.showModal) return;
  d.id = 'alk-ouv'; d.tabIndex = -1; d.setAttribute('autofocus', ''); d.setAttribute('aria-label', 'Animation du logo AL KALIM');
  s.textContent = '#alk-ouv{all:unset;position:fixed;inset:0;width:100vw;height:100vh;height:100dvh;background:#000003;overflow:hidden;opacity:1;transition:opacity .9s ease}#alk-ouv:not([open]){display:none}#alk-ouv.fin{opacity:0;pointer-events:none}#alk-ouv.vite{transition-duration:.35s}#alk-ouv::backdrop{background:transparent}'
    + '#alk-ouv video{position:absolute;left:0;top:0;width:100%;height:100%;max-width:none;object-fit:cover;opacity:0;transition:opacity .4s}#alk-ouv.joue video{opacity:1}'
    + '#alk-ouv button{all:unset;box-sizing:border-box;position:absolute;right:max(24px,4vw);bottom:max(26px,env(safe-area-inset-bottom));min-height:44px;padding:12px 22px;border:1px solid rgba(220,230,255,.32);border-radius:99px;background:rgba(0,0,3,.25);color:#F3F5FB;font:500 15px/18px system-ui,sans-serif;cursor:pointer}#alk-ouv button:hover{background:#F3F5FB;color:#0B1C41}#alk-ouv button:focus-visible{outline:2px solid #F0C28C;outline-offset:4px}'
    + '@media(min-aspect-ratio:21/10){#alk-ouv video{left:50%;width:210vh;transform:translateX(-50%);-webkit-mask:linear-gradient(90deg,transparent,#000 14%,#000 86%,transparent);mask:linear-gradient(90deg,transparent,#000 14%,#000 86%,transparent)}}'
    + '@media(max-aspect-ratio:3/4){#alk-ouv video{top:46%;height:133.34vw;transform:translateY(-50%);-webkit-mask:linear-gradient(transparent,#000 16%,#000 84%,transparent);mask:linear-gradient(transparent,#000 16%,#000 84%,transparent)}}';
  b.type = 'button'; b.textContent = 'Passer';
  v.muted = true; v.playsInline = true; v.setAttribute('muted', ''); v.setAttribute('playsinline', ''); v.disablePictureInPicture = true;
  var clos = false, vu = -1, fige = 0, garde;
  function fin(vite) {
    if (clos) return; clos = true; clearInterval(garde);
    if (vite) d.classList.add('vite');
    d.classList.add('fin');
    setTimeout(function () { v.pause(); d.close(); d.remove(); }, vite ? 380 : 950);
  }
  b.onclick = function () { fin(true); };
  d.addEventListener('cancel', function (e) { e.preventDefault(); fin(true); });
  d.addEventListener('wheel', function () { fin(true); }, { passive: true });
  v.addEventListener('playing', function () { d.classList.add('joue'); });
  v.addEventListener('ended', function () { fin(false); });
  v.addEventListener('error', function () { fin(true); });
  // vidéo lente ou bloquée : l'application s'ouvre sans attendre
  garde = setInterval(function () {
    if (document.hidden) return;
    if (v.currentTime !== vu) { vu = v.currentTime; fige = 0; } else if (++fige >= 6) fin(true);
  }, 500);
  d.append(s, v, b); document.documentElement.append(d); d.showModal();
  v.src = base + (matchMedia('(max-aspect-ratio:3/4)').matches ? 'logo-mobile.mp4' : 'logo.mp4');
  v.play().catch(function () { fin(true); });
})();
