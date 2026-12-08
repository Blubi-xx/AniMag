/* Utilidades de interfaz compartidas (no tocan datos) */
(function () {
  'use strict';

  const ESTACIONES = API.CONSTANTES.ESTACIONES;
  const $ = (sel, raiz = document) => raiz.querySelector(sel);

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const claseProgreso = (p) => 'p-' + String(p).toLowerCase().replace(/\s/g, '-');
  // en mangas «Viendo» se muestra como «Leyendo»; el valor guardado no cambia
  const etiquetaProgreso = (p, tipo) => (tipo === 'manga' && p === 'Viendo' ? 'Leyendo' : p);
  const insignia = (p, tipo) => `<span class="badge ${claseProgreso(p)}">${esc(etiquetaProgreso(p, tipo))}</span>`;

  function portada(src, titulo, clase = 'cover') {
    if (src) return `<div class="${clase}"><img src="${esc(src)}" alt="Portada de ${esc(titulo)}" loading="lazy" decoding="async"></div>`;
    const inicial = esc((String(titulo || '?').replace(/^Ejemplo:\s*/, '')[0] || '?').toUpperCase());
    const tono = [...String(titulo)].reduce((n, c) => n + c.charCodeAt(0), 0) % 360;
    return `<div class="${clase} cover-vacia" style="--tono:${tono}" aria-hidden="true"><span>${inicial}</span></div>`;
  }

  const estrellas = (n) => `<span class="stars" role="img" aria-label="${Number(n) || 0} de 5 estrellas"><span style="width:${Math.max(0, Math.min(5, Number(n) || 0)) * 20}%"></span></span>`;

  const miniatura = (obra) => obra.temporadas.find((t) => t.portada)?.portada || '';

  /* ---- temporadas de emisión ---- */
  function temporadaActual(fecha = new Date()) {
    return `${ESTACIONES[Math.floor(fecha.getMonth() / 3)]} ${fecha.getFullYear()}`;
  }
  function indiceTemporada(txt) {
    const [est, anio] = String(txt).split(' ');
    return Number(anio) * 4 + ESTACIONES.indexOf(est);
  }
  const temporadaDesdeIndice = (i) => `${ESTACIONES[((i % 4) + 4) % 4]} ${Math.floor(i / 4)}`;
  const diaDeHoy = () => API.CONSTANTES.DIAS[(new Date().getDay() + 6) % 7];

  /* ---- cabecera común ---- */
  const LOGO_PROVISIONAL = 'data:image/svg+xml,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x2="1" y2="1"><stop stop-color="#8b5cf6"/><stop offset="1" stop-color="#ec4899"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="url(#g)"/><path d="M20 46 32 17l12 29M25 36h14" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>');

  function cabecera() {
    const activa = document.body.dataset.seccion;
    const enlaces = [['inicio', 'index.html', 'Inicio'], ['biblioteca', 'biblioteca.html', 'Biblioteca'],
      ['calendario', 'calendario.html', 'Calendario'], ['stats', 'stats.html', 'Stats'], ['ia', 'ia.html', 'Animag IA']];
    const h = document.createElement('header');
    h.className = 'cabecera';
    h.innerHTML = `
      <a class="marca" href="index.html"><img src="Images/logo.png" alt="" loading="lazy"><span>AniMag</span></a>
      <nav aria-label="Principal">${enlaces.map(([id, url, txt]) =>
        `<a href="${url}" ${id === activa ? 'class="activa" aria-current="page"' : ''}>${txt}</a>`).join('')}</nav>`;
    const logo = $('img', h);
    logo.addEventListener('error', () => { logo.src = LOGO_PROVISIONAL; }, { once: true });
    document.body.prepend(h);
    const icono = document.createElement('link');
    icono.rel = 'icon';
    icono.href = 'Images/logo.png';
    document.head.appendChild(icono);
  }

  /* ---- avisos y diálogos ---- */
  function aviso(texto, error = false) {
    $('.toast')?.remove();
    const t = document.createElement('div');
    t.className = 'toast' + (error ? ' error' : '');
    t.setAttribute('role', error ? 'alert' : 'status');
    t.textContent = texto;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 4500);
  }

  /* Abre un <dialog>. Resuelve con el <form> si se acepta, o null si se cancela. */
  function dialogo(html, aceptar = 'Aceptar', peligro = false) {
    return new Promise((resolver) => {
      const d = document.createElement('dialog');
      d.className = 'modal';
      d.innerHTML = `<form method="dialog">${html}
        <div class="acciones fin">
          <button class="btn ghost" value="no" formnovalidate>Cancelar</button>
          <button class="btn ${peligro ? 'danger' : ''}" value="si">${esc(aceptar)}</button>
        </div></form>`;
      // el botón por defecto al pulsar Enter debe ser Aceptar
      $('form', d).addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && e.target.tagName === 'INPUT') { e.preventDefault(); $('button[value="si"]', d).click(); }
      });
      d.addEventListener('close', () => { const ok = d.returnValue === 'si'; d.remove(); resolver(ok ? $('form', d) : null); });
      document.body.appendChild(d);
      d.showModal();
    });
  }
  const confirmar = async (texto, boton = 'Eliminar') => Boolean(await dialogo(`<p>${esc(texto)}</p>`, boton, true));

  window.addEventListener('unhandledrejection', (e) => aviso(e.reason?.message || 'Ha ocurrido un error.', true));
  cabecera();

  window.UI = { $, esc, etiquetaProgreso, insignia, portada, estrellas, miniatura, temporadaActual, indiceTemporada, temporadaDesdeIndice, diaDeHoy, aviso, dialogo, confirmar };
})();
