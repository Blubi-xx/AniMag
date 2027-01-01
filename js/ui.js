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

  // Lista larga por tramos: se pintan los primeros al momento y el resto según se hace scroll (menos DOM y arranque más rápido)
  function tramos(cont, htmls, tamano = 48) {
    cont._observador?.disconnect();
    cont._observador = null;
    let pintadas = Math.min(tamano, htmls.length);
    cont.innerHTML = htmls.slice(0, pintadas).join('');
    if (pintadas >= htmls.length) return;
    if (!('IntersectionObserver' in window)) { cont.insertAdjacentHTML('beforeend', htmls.slice(pintadas).join('')); return; }
    const fin = document.createElement(/^(UL|OL)$/.test(cont.tagName) ? 'li' : 'div');
    fin.className = 'tramo-fin';
    fin.setAttribute('aria-hidden', 'true');
    cont.appendChild(fin);
    const obs = new IntersectionObserver((es) => {
      if (!es.some((e) => e.isIntersecting)) return;
      const hasta = Math.min(pintadas + tamano, htmls.length);
      fin.insertAdjacentHTML('beforebegin', htmls.slice(pintadas, hasta).join(''));
      pintadas = hasta;
      if (pintadas >= htmls.length) { obs.disconnect(); fin.remove(); cont._observador = null; return; }
      obs.unobserve(fin); obs.observe(fin); // si el final sigue a la vista, se vuelve a evaluar
    }, { rootMargin: '700px 0px' });
    obs.observe(fin);
    cont._observador = obs;
  }

  const estrellas = (n) => `<span class="stars" role="img role="img" aria-label="${Number(n) || 0} de 5 estrellas"><span style="width:${Math.max(0, Math.min(5, Number(n) || 0)) * 20}%"></span></span>`;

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
      ['calendario', 'calendario.html', 'Calendario'], ['stats', 'stats.html', 'Stats'], ['animusic', 'animusic.html', 'AniMusic'], ['ia', 'ia.html', 'Animag IA']];
    const h = document.createElement('header');
    h.className = 'cabecera';
    h.innerHTML = `
      <a class="marca" href="index.html"><img src="Images/logo.png" alt="" loading="lazy"><span>AniMag</span></a>
      <nav aria-label="Principal">${enlaces.map(([id, url, txt]) =>
        `<a href="${url}" data-id="${id}" ${id === activa ? 'class="activa" aria-current="page"' : ''}>${txt}</a>`).join('')}</nav>`;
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

  /* =====================================================================
     AniMusic · reproductor y Modo Radio
     El estado (pista, segundo exacto, cola, plegado…) se guarda en localStorage y cada página
     lo retoma al cargar, así la radio sigue sonando al navegar por la web.
     ===================================================================== */
  const Musica = (() => {
    const CLAVE_ESTADO = 'animag.musica';
    const CLAVE_FUENTES = 'animag.musica.fuentes';
    const TTL_FUENTE = 6 * 3600 * 1000;
    const YT_API = 'https://' + 'www.youtube.com/iframe_api'; // partida para que no se recorte al copiar y pegar

    const svg = (d, t = 20) => `<svg viewBox="0 0 24 24" width="${t}" height="${t}" aria-hidden="true">${d}</svg>`;
    const trazo = (d) => `<path d="${d}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>`;
    const ICONOS = {
      play: svg('<path fill="currentColor" d="M8 5v14l11-7z"/>', 22),
      pausa: svg('<path fill="currentColor" d="M6 5h4v14H6zm8 0h4v14h-4z"/>', 22),
      siguiente: svg('<path fill="currentColor" d="M6 6l9 6-9 6zM16 6h2v12h-2z"/>'),
      anterior: svg('<path fill="currentColor" d="M18 6l-9 6 9 6zM6 6h2v12H6z"/>'),
      aleatorio: svg(trazo('M3 7h3.5c1.6 0 2.5.6 3.5 2l4 6c1 1.4 1.9 2 3.5 2H21M3 17h3.5c1.6 0 2.5-.6 3.5-2M14 9c1-1.4 1.9-2 3.5-2H21M18.5 4.5L21 7l-2.5 2.5M18.5 14.5L21 17l-2.5 2.5')),
      repetir: svg(trazo('M4 12V9a3 3 0 013-3h11M15 3l3 3-3 3M20 12v3a3 3 0 01-3 3H6M9 21l-3-3 3-3')),
      repetirUno: svg(trazo('M4 12V9a3 3 0 013-3h11M15 3l3 3-3 3M20 12v3a3 3 0 01-3 3H6M9 21l-3-3 3-3M11 10.5l1.5-1v6'), 20),
      volumen: svg('<path fill="currentColor" d="M4 9v6h4l5 4V5L8 9z"/>' + trazo('M16 8.5a5 5 0 010 7M18.5 6a8.5 8.5 0 010 12')),
      silencio: svg('<path fill="currentColor" d="M4 9v6h4l5 4V5L8 9z"/>' + trazo('M16 9l5 6M21 9l-5 6')),
      abajo: svg(trazo('M6 9l6 6 6-6'), 18),
      arriba: svg(trazo('M6 15l6-6 6 6'), 18),
    };

    /* ---------- estado ---------- */
    const estado = {
      radio: false, minimizada: false, pista: null, cola: [], indice: 0, tiempo: 0, reproduciendo: false,
      guardado: 0, volumen: 0.8, aleatorio: true, repetir: 'todo', // repetir: 'todo' | 'uno' | 'no'
      radioTipo: 'todos', radioOrigen: 'todos',   // filtros de la radio: 'todos' | 'OP' | 'ED' y 'todos' | tipo de obra | 'fav'
    };
    try { Object.assign(estado, JSON.parse(localStorage.getItem(CLAVE_ESTADO)) || {}); } catch { /* sin datos previos */ }

    let motor = null, idMotor = 0, token = 0, fuente = null, anfitrion = null, retenida = false;
    let sonando = false, cargando = false, saliendo = false, fallos = 0, avisadoBloqueo = false;
    const oyentes = new Set();
    const emitir = (tipo) => { oyentes.forEach((f) => f(tipo)); pintarBarra(tipo); };
    const suscribir = (f) => { oyentes.add(f); return () => oyentes.delete(f); };

    function guardar() {
      try {
        if (motor && sonando) estado.tiempo = motor.tiempo();
        estado.guardado = Date.now();
        localStorage.setItem(CLAVE_ESTADO, JSON.stringify(estado));
      } catch { /* almacenamiento lleno o bloqueado */ }
    }

    const idPista = (temporadaId, tipo, titulo) => `${temporadaId}~${tipo}~${titulo}`;
    const mini = (p) => ({ id: p.id, temporada_id: p.temporada_id, obra_id: p.obra_id, tipo: p.tipo, titulo: p.titulo, anime: p.anime, portada: p.portada, numero: p.numero, url: p.url || '', artista: p.artista || '', tipoEntrada: p.tipoEntrada || 'anime' });
    // «Película», «Películas», «Especiales»… → clave estable para comparar tipos de obra
    const claveTipo = (x) => {
      const s = String(x || 'anime').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
      if (s.startsWith('especial')) return 'especial';
      return s.replace(/s$/, '') || 'anime';
    };
    const ORIGENES = [['todos', 'Todos'], ['anime', 'Animes'], ['pelicula', 'Películas'], ['ova', 'OVAs'], ['ona', 'ONAs'], ['especial', 'Especiales']];
    const barajar = (lista) => {
      const a = [...lista];
      for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
      return a;
    };

    /* ---------- biblioteca de temas (openings y endings de tus formularios) ---------- */
    let bibliotecaP = null;
    const biblioteca = (forzar = false) => (forzar && (bibliotecaP = null), bibliotecaP ||= API.obtenerObras({ tipo_obra: 'anime' }).then((obras) => obras.flatMap((o) => (o.temporadas || []).flatMap((t) =>
      [['openings', 'OP'], ['endings', 'ED']].flatMap(([campo, tipo]) => (t[campo] || []).map((titulo, i) => ({
        id: idPista(t.id, tipo, titulo), temporada_id: t.id, obra_id: o.id, tipo, titulo, numero: i + 1,
        url: t.temas_extra?.[`${tipo}~${titulo}`]?.url || '', artista: t.temas_extra?.[`${tipo}~${titulo}`]?.artista || '',
        anime: t.nombre || o.nombre, obra: o.nombre, portada: t.portada || o.temporadas.find((x) => x.portada)?.portada || '',
        genero: t.genero || '', estrellas: Number(t.estrellas) || 0, tipoEntrada: claveTipo(t.tipo),
        verificado: Boolean(t.temas_extra?.[`${tipo}~${titulo}`]?.url || t.temas_extra?.[`${tipo}~${titulo}`]?.verificado),
      })).filter((x) => x.verificado))))).catch((err) => { bibliotecaP = null; throw err; })); // sin enlace verificado no hay tema en AniMusic

    /* ---------- favoritos ---------- */
    let favoritos = new Set(), favoritosP = null;
    const cargarFavoritos = () => (favoritosP ||= API.obtenerFavoritosMusica().then((lista) => {
      favoritos = new Set(lista.map((f) => idPista(f.temporada_id, f.tipo, f.titulo)));
      emitir('favoritos');
    }).catch(() => { favoritosP = null; }));
    const esFavorito = (p) => Boolean(p) && favoritos.has(p.id);
    async function alternarFavorito(p) {
      const quitar = favoritos.has(p.id);
      if (quitar) favoritos.delete(p.id); else favoritos.add(p.id);
      emitir('favoritos');
      try { await API.marcarFavoritoMusica(p, !quitar); }
      catch (err) {
        if (quitar) favoritos.add(p.id); else favoritos.delete(p.id);
        emitir('favoritos');
        aviso(err.message, true);
      }
    }

    /* ---------- fuentes ya buscadas (evita repetir la búsqueda al cambiar de página) ---------- */
    const leerFuentes = () => { try { return JSON.parse(localStorage.getItem(CLAVE_FUENTES)) || {}; } catch { return {}; } };
    function fuenteGuardada(id) {
      const f = leerFuentes()[id];
      return f && Date.now() - f.en < TTL_FUENTE ? f.datos : null;
    }
    function guardarFuente(id, datos) {
      const todas = leerFuentes();
      todas[id] = { en: Date.now(), datos };
      const claves = Object.keys(todas).sort((a, b) => todas[b].en - todas[a].en).slice(0, 250);
      try { localStorage.setItem(CLAVE_FUENTES, JSON.stringify(Object.fromEntries(claves.map((k) => [k, todas[k]])))); } catch { /* sin espacio */ }
    }

    /* ---------- motores de reproducción ---------- */
    function motorVideo(f, host, visible, inicio, volumen, ev) {
      const soloAudio = false; // siempre vídeo: el mismo nodo vale para el visor grande y para sonar en segundo plano
      const el = document.createElement(soloAudio ? 'audio' : 'video');
      el.src = soloAudio ? f.audio_url : f.video_url;
      el.preload = 'auto';
      el.referrerPolicy = 'no-referrer'; // googlevideo no necesita (ni siempre acepta) el referer de tu web
      el.volume = volumen;
      if (!soloAudio) { el.playsInline = true; el.controls = true; el.className = 'musica-video'; }
      el.addEventListener('loadedmetadata', () => { if (inicio > 1 && inicio < el.duration - 1) el.currentTime = inicio; ev('meta'); });
      ['playing', 'pause', 'ended', 'error'].forEach((t) => el.addEventListener(t, () => ev(t)));
      el.addEventListener('volumechange', () => ev('volumen'));
      host.appendChild(el);
      return {
        play: () => el.play().catch((e) => { if (e.name === 'NotAllowedError') ev('bloqueado'); }),
        pause: () => el.pause(),
        seek: (s) => { el.currentTime = s; },
        volumen: (v) => { el.volume = v; },
        vol: () => el.volume,
        tiempo: () => el.currentTime || 0,
        duracion: () => (Number.isFinite(el.duration) ? el.duration : 0),
        enPausa: () => el.paused,
        terminado: () => el.ended,
        tipo: soloAudio ? 'audio' : 'video',
        // el mismo elemento cambia de sitio sin cortarse (quitar e insertar en el mismo instante no lo pausa)
        mover: (nuevo, vis) => { if (el.tagName === 'VIDEO') el.controls = vis; nuevo.appendChild(el); },
        destruir: () => { el.pause(); el.removeAttribute('src'); el.load(); el.remove(); },
      };
    }

    let promesaYT = null;
    const cargarYT = () => (promesaYT ||= new Promise((ok) => {
      if (window.YT?.Player) return ok(window.YT);
      const previo = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => { previo?.(); ok(window.YT); };
      const s = document.createElement('script');
      s.src = YT_API;
      document.head.appendChild(s);
    }));

    function motorYT(id, host, visible, inicio, volumen, reproducir, ev) {
      let jugador = null, listo = false, muerto = false;
      const pendientes = [];
      const cmd = (f) => (listo ? f(jugador) : pendientes.push(f));
      const div = document.createElement('div');
      host.appendChild(div);
      cargarYT().then((YT) => {
        if (muerto) return;
        jugador = new YT.Player(div, {
          width: '100%', height: '100%', videoId: id,
          playerVars: { autoplay: reproducir ? 1 : 0, controls: 1, playsinline: 1, rel: 0, start: Math.floor(inicio), ...(location.protocol.startsWith('http') && { origin: location.origin }) },
          events: {
            onReady: () => { listo = true; jugador.setVolume(Math.round(volumen * 100)); pendientes.splice(0).forEach((f) => f(jugador)); ev('meta'); },
            onStateChange: (e) => ev({ 0: 'ended', 1: 'playing', 2: 'pause', 3: 'waiting' }[e.data] || 'otro'),
            // 101 y 150: el propietario no permite incrustar el vídeo en otras webs
            onError: (e) => ev(e?.data === 101 || e?.data === 150 ? 'embed' : 'error'),
            onAutoplayBlocked: () => ev('bloqueado'),
          },
        });
      });
      return {
        play: () => cmd((j) => j.playVideo()),
        pause: () => cmd((j) => j.pauseVideo()),
        seek: (s) => cmd((j) => j.seekTo(s, true)),
        volumen: (v) => cmd((j) => j.setVolume(Math.round(v * 100))),
        vol: () => (listo ? jugador.getVolume() / 100 : volumen),
        tiempo: () => (listo && jugador.getCurrentTime ? jugador.getCurrentTime() : 0) || 0,
        duracion: () => (listo && jugador.getDuration ? jugador.getDuration() : 0) || 0,
        enPausa: () => !listo || [-1, 0, 2, 5].includes(jugador.getPlayerState?.()),
        terminado: () => listo && jugador.getPlayerState?.() === 0,
        destruir: () => { muerto = true; try { jugador?.destroy(); } catch { /* ya no está */ } div.remove(); },
      };
    }

    // Contenedor único y permanente del motor (<video> o iframe). Nunca cambia de padre —mover un iframe lo recargaría—:
    // en AniMusic se coloca justo encima del visor grande y fuera de AniMusic se aparta de la pantalla, sin cortar el sonido.
    const oculto = () => {
      let el = document.getElementById('musica-motor');
      if (!el) {
        el = document.createElement('div');
        el.id = 'musica-motor';
        el.setAttribute('aria-hidden', 'true');
        Object.assign(el.style, FUERA); // aunque la hoja de estilos esté en caché, nace apartado
        document.body.appendChild(el);
      }
      return el;
    };
    // apartado de la pantalla pero sin display:none (YouTube pausaría el audio de un iframe oculto)
    const FUERA = { position: 'fixed', left: '-9999px', bottom: '-9999px', top: 'auto', width: '320px', height: '180px', opacity: '0', pointerEvents: 'none', overflow: 'hidden', zIndex: '-1', visibility: 'visible' };
    let siguiendo = 0;
    function ajustar() {
      const el = oculto();
      const r = anfitrion?.isConnected ? anfitrion.getBoundingClientRect() : null;
      if (r && r.width > 0) {
        Object.assign(el.style, { position: 'fixed', left: `${r.left}px`, top: `${r.top}px`, bottom: 'auto', width: `${r.width}px`, height: `${r.height}px`, opacity: '1', pointerEvents: 'auto', zIndex: '5', borderRadius: getComputedStyle(anfitrion).borderRadius });
      } else {
        Object.assign(el.style, FUERA);
      }
    }
    function seguir() { // mientras haya visor, el contenedor acompaña a su posición (scroll, cambios de tamaño…)
      cancelAnimationFrame(siguiendo);
      ajustar();
      if (anfitrion?.isConnected) siguiendo = requestAnimationFrame(seguir);
    }
    function destruirMotor() { idMotor += 1; motor?.destruir(); motor = null; }

    /* ---------- carga y control ---------- */
    async function cargar(pista, { inicio = 0, reproducir = true } = {}) {
      const mio = ++token;
      destruirMotor();
      externo = '';
      Object.assign(estado, { pista: mini(pista), tiempo: inicio, reproduciendo: reproducir });
      sonando = false; cargando = true; avisadoBloqueo = false;
      emitir('pista'); guardar();
      const claveFuente = `${pista.id}|${pista.url || ''}`; // si cambias la URL del formulario no se reutiliza la fuente vieja
      let f = fuenteGuardada(claveFuente);
      if (!f) {
        try {
          f = await API.buscarMusica({ anime: pista.anime, tema: pista.titulo, tipo: pista.tipo, n: pista.numero, url: pista.url });
          guardarFuente(claveFuente, f);
          if (f.aviso && mio === token) aviso(f.aviso);
        }
        catch (err) { if (mio === token) { cargando = false; emitir('estado'); alError(err.message); } return; }
      }
      if (mio !== token) return;
      fuente = f;
      if (f.fuente === 'youtube' && f.youtube_id) { // primero se intenta el stream directo; el iframe queda de respaldo
        const directo = await resolverStream(f.youtube_id);
        if (mio !== token) return;
        if (directo) fuente = { ...f, stream_url: directo };
      }
      cargando = false;
      if (!estado.pista.artista && f.artista) { estado.pista.artista = f.artista; emitir('pista'); guardar(); } // artista de AnimeThemes o del canal
      montar(inicio, reproducir);
    }

    function montar(inicio, reproducir) {
      destruirMotor();
      const visible = true;
      const host = oculto();
      const mio = idMotor;
      const ev = (e) => { if (mio === idMotor) alEvento(e); }; // los avisos de un motor ya sustituido se ignoran
      motor = fuente.fuente === 'youtube' && !fuente.stream_url
        ? motorYT(fuente.youtube_id, host, visible, inicio, estado.volumen, reproducir, ev)
        : motorVideo(fuente.stream_url ? { ...fuente, video_url: fuente.stream_url } : fuente, host, visible, inicio, estado.volumen, ev);
      if (reproducir) { motor.play(); vigilarArranque(mio); }
      emitir('estado');
    }

    // si tras unos segundos no suena, casi seguro es el bloqueo de audio automático del navegador
    function vigilarArranque(mio) {
      setTimeout(() => { if (mio === idMotor && estado.reproduciendo && !sonando && !cargando) motor?.play(); }, 1800); // un segundo intento por si el primero llegó antes de tiempo
      setTimeout(() => {
        if (mio === idMotor && estado.reproduciendo && !sonando && !cargando && motor?.enPausa() && !avisadoBloqueo) {
          avisadoBloqueo = true;
          aviso('Si no suena, pulsa ▶: el navegador bloquea el audio automático.');
        }
      }, 4500);
    }

    function alEvento(e) {
      if (e === 'playing') { sonando = true; fallos = 0; emitir('estado'); }
      else if (e === 'pause') { sonando = false; if (!saliendo) estado.reproduciendo = false; emitir('estado'); guardar(); }
      else if (e === 'ended') { if (terminados.has(idMotor)) return; terminados.add(idMotor); sonando = false; alTerminar(); }
      else if (e === 'error') alError();
      else if (e === 'embed') alBloqueoEmbed();
      else if (e === 'bloqueado') { sonando = false; estado.reproduciendo = false; emitir('estado'); }
      else if (e === 'volumen' && motor) { estado.volumen = motor.vol(); emitir('volumen'); guardar(); }
      else if (e === 'meta') emitir('tiempo');
    }

    const sinUrl = new Set();
    // YouTube por yt-dlp: se reproduce en el <video> nativo (sin bloqueo de incrustación); si falla, vale el iframe
    const streams = new Map();   // id de YouTube -> { url, hasta }
    const sinStream = new Set(); // vídeos para los que yt-dlp falló en esta sesión
    let ytdlpFalta = false;
    async function resolverStream(id) {
      if (ytdlpFalta || sinStream.has(id)) return '';
      const c = streams.get(id);
      if (c && c.hasta > Date.now()) return c.url;
      try {
        const r = await API.streamYoutube(id);
        streams.set(id, { url: r.url, hasta: Date.now() + 50 * 60 * 1000 }); // 50 min: antes de que caduque la URL
        return r.url;
      } catch (err) {
        if (/no está instalado/.test(err.message)) ytdlpFalta = true; else sinStream.add(id);
        return '';
      }
    }
    const intentoAT = new Set(); // pistas para las que ya se buscó el sustituto en AnimeThemes
    let externo = '';            // enlace de YouTube cuando el vídeo no se puede incrustar y no hay alternativa
    // YouTube no deja incrustar este vídeo: 1) versión limpia de AnimeThemes, 2) otro resultado, 3) siguiente (radio) o botón «Abrir en YouTube»
    async function alBloqueoEmbed() {
      const p = estado.pista;
      if (!p) return;
      const mio = token;
      if (!intentoAT.has(p.id)) {
        intentoAT.add(p.id);
        try {
          const f = await API.buscarMusica({ anime: p.anime, tema: p.titulo, tipo: p.tipo, n: p.numero, solo: 'animethemes' });
          if (mio !== token) return;
          fuente = f;
          guardarFuente(`${p.id}|${p.url || ''}`, f);
          aviso('YouTube no permite incrustar ese vídeo: uso la versión de AnimeThemes.');
          return montar(estado.tiempo, estado.reproduciendo);
        } catch { if (mio !== token) return; /* no está en AnimeThemes */ }
      }
      if (fuente?.fuente === 'youtube' && fuente.alternativas?.length) {
        fuente = { ...fuente, youtube_id: fuente.alternativas[0], alternativas: fuente.alternativas.slice(1) };
        return montar(estado.tiempo, estado.reproduciendo);
      }
      fallos += 1;
      if (estado.radio && estado.cola.length > 1 && fallos < 5) {
        aviso(`«${p.titulo}» no se puede reproducir aquí; paso a la siguiente.`);
        return siguiente(true);
      }
      externo = fuente?.pagina || (fuente?.youtube_id ? `https://www.youtube.com/watch?v=${fuente.youtube_id}` : p.url || '');
      destruirMotor();
      sonando = false; estado.reproduciendo = false;
      emitir('externo'); emitir('estado'); guardar();
    }
    const terminados = new Set(); // motores cuyo final ya se trató (evento y sondeo no pueden saltar dos veces)
    function alError(mensaje) {
      if (!mensaje && fuente?.stream_url) { // el stream directo falló (URL caducada, 403…): respaldo con el iframe de YouTube
        sinStream.add(fuente.youtube_id);
        streams.delete(fuente.youtube_id);
        fuente = { ...fuente, stream_url: '' };
        return montar(estado.tiempo, estado.reproduciendo);
      }
      if (fuente?.fuente === 'youtube' && fuente.alternativas?.length) { // otro resultado de YouTube
        fuente = { ...fuente, youtube_id: fuente.alternativas[0], alternativas: fuente.alternativas.slice(1) };
        return montar(estado.tiempo, estado.reproduciendo);
      }
      if (estado.pista?.url && !sinUrl.has(estado.pista.id)) { // la URL manual no sirve aquí: se busca el tema como siempre
        sinUrl.add(estado.pista.id);
        aviso('No se pudo reproducir la URL manual; busco el tema por su nombre…');
        return cargar({ ...estado.pista, url: '' }, { inicio: estado.tiempo, reproducir: estado.reproduciendo });
      }
      fallos += 1;
      aviso(mensaje || `No se pudo reproducir «${estado.pista?.titulo}».`, true);
      sonando = false;
      if (estado.reproduciendo && fallos < 5 && estado.cola.length > 1) siguiente(true);
      else { estado.reproduciendo = false; emitir('estado'); }
    }

    function alTerminar() {
      if (estado.repetir === 'uno') { motor?.seek(0); motor?.play(); return; }
      siguiente(true);
    }

    async function reproducir(pista, lista = null) {
      const todos = listaRadio(await biblioteca()); // con la radio activa, solo lo que permiten sus filtros
      if (estado.radio && !estado.aleatorio) { // sin aleatorio: el orden de la cuadrícula de AniMusic, tal cual
        estado.cola = (todos.some((x) => x.id === pista.id) ? todos : [pista, ...todos]).map(mini);
        estado.indice = Math.max(0, estado.cola.findIndex((x) => x.id === pista.id));
        return cargar(pista, { reproducir: true });
      }
      let resto;
      if (lista) {
        const i = lista.findIndex((x) => x.id === pista.id);
        resto = i >= 0 ? [...lista.slice(i + 1), ...lista.slice(0, i)] : lista.filter((x) => x.id !== pista.id);
      } else resto = barajar(todos.filter((x) => x.id !== pista.id));
      estado.cola = [pista, ...resto].map(mini);
      estado.indice = 0;
      return cargar(pista, { reproducir: true });
    }

    function alternarPausa() {
      if (!estado.pista) return;
      if (!motor) return cargar(estado.pista, { inicio: estado.tiempo, reproducir: true });
      if (sonando) { estado.reproduciendo = false; motor.pause(); } else { estado.reproduciendo = true; motor.play(); }
      guardar();
    }

    async function siguiente(auto = false) {
      if (!estado.cola.length) return;
      let i = estado.indice + 1;
      if (i >= estado.cola.length) {
        if (!(estado.radio || estado.repetir === 'todo')) {
          if (auto) { estado.reproduciendo = false; sonando = false; emitir('estado'); guardar(); }
          return;
        }
        if (estado.aleatorio && estado.cola.length > 1) {
          const actual = estado.cola[estado.indice].id;
          do { estado.cola = barajar(estado.cola); } while (estado.cola[0].id === actual);
        }
        i = 0;
      }
      estado.indice = i;
      return cargar(estado.cola[i], { reproducir: true });
    }

    function anterior() {
      if (estado.tiempo > 3 || estado.indice === 0) { buscar(0); return; }
      estado.indice -= 1;
      return cargar(estado.cola[estado.indice], { reproducir: true });
    }

    function buscar(seg) { estado.tiempo = seg; motor?.seek(seg); emitir('tiempo'); guardar(); }
    function establecerVolumen(v) { estado.volumen = Math.min(1, Math.max(0, v)); motor?.volumen(estado.volumen); emitir('volumen'); guardar(); }

    async function alternarAleatorio() {
      estado.aleatorio = !estado.aleatorio;
      const actual = estado.pista && estado.cola[estado.indice];
      if (actual) {
        if (estado.aleatorio) { estado.cola = [actual, ...barajar(estado.cola.filter((x) => x.id !== actual.id))]; estado.indice = 0; }
        else { // orden real de la cuadrícula, continuando desde la pista actual
          const orden = listaRadio(await biblioteca()).map(mini);
          const i = orden.findIndex((x) => x.id === actual.id);
          if (i >= 0) { estado.cola = orden; estado.indice = i; }
        }
      }
      emitir('estado'); guardar();
    }
    function alternarRepeticion() {
      estado.repetir = { todo: 'uno', uno: 'no', no: 'todo' }[estado.repetir] || 'todo';
      emitir('estado'); guardar();
    }

    /* ---------- filtros de la radio: tipo (Ops / Eds) y origen (tipo de obra o favoritos) ---------- */
    const coincideRadio = (p) => (estado.radioTipo === 'todos' || p.tipo === estado.radioTipo)
      && (estado.radioOrigen === 'todos' || (estado.radioOrigen === 'fav' ? esFavorito(p) : (p.tipoEntrada || 'anime') === estado.radioOrigen));
    const listaRadio = (lista) => (estado.radio ? lista.filter(coincideRadio) : lista);
    // reconstruye la cola al instante con los filtros actuales (mezclada si Shuffle está activo; si no, en el orden de la lista)
    async function aplicarFiltrosRadio() {
      guardar();
      if (!estado.radio) { emitir('radio'); return; }
      let todos;
      try { todos = await biblioteca(); } catch { return; }
      const lista = todos.filter(coincideRadio);
      const actual = estado.pista ? (estado.cola[estado.indice] || estado.pista) : null;
      if (!lista.length) { aviso('No hay temas con enlace que cumplan esos filtros.', true); emitir('radio'); return; }
      const sigue = actual && lista.some((x) => x.id === actual.id); // lo que suena y cumple los filtros no se corta
      if (estado.aleatorio) {
        estado.cola = [...(sigue ? [actual] : []), ...barajar(lista.filter((x) => x.id !== actual?.id))].map(mini);
        estado.indice = 0;
      } else {
        estado.cola = lista.map(mini);
        estado.indice = sigue ? Math.max(0, lista.findIndex((x) => x.id === actual.id)) : 0;
      }
      emitir('radio');
      guardar();
      if (!sigue) await cargar(estado.cola[estado.indice], { reproducir: estado.reproduciendo || !estado.pista });
    }
    function filtrarRadio(cambio) { Object.assign(estado, cambio); return aplicarFiltrosRadio(); }

    /* ---------- Modo Radio ---------- */
    async function modoRadio(activar) {
      if (activar === estado.radio) return;
      if (activar) {
        let todos;
        try { todos = await biblioteca(); } catch (err) { return aviso(err.message, true); }
        if (!todos.length) return aviso('Aún no hay openings ni endings con enlace en tus formularios.', true);
        Object.assign(estado, { radio: true, minimizada: false });
        await cargarFavoritos();
        if (!todos.some(coincideRadio)) { // los filtros guardados no dejan ningún tema: se restablecen
          Object.assign(estado, { radioTipo: 'todos', radioOrigen: 'todos' });
          aviso('Ningún tema cumplía los filtros de la radio: se han restablecido.', true);
        }
        todos = todos.filter(coincideRadio);
        const orden = (lista, actual) => { // aleatorio: mezcla (lo que suena va primero); si no, orden de la cuadrícula
          if (estado.aleatorio) { estado.cola = [...(actual ? [actual] : []), ...barajar(lista.filter((x) => x.id !== actual?.id))].map(mini); estado.indice = 0; }
          else { estado.cola = lista.map(mini); estado.indice = Math.max(0, lista.findIndex((x) => x.id === actual?.id)); }
        };
        if (estado.pista && motor) { // lo que ya suena sigue y la radio continúa a partir de ahí
          orden(todos, estado.pista);
          emitir('radio');
        } else {
          orden(todos, null);
          emitir('radio');
          await cargar(estado.cola[0], { reproducir: true });
        }
      } else {
        estado.radio = false;
        if (!anfitrion) { destruirMotor(); sonando = false; estado.reproduciendo = false; }
        emitir('radio');
      }
      guardar();
    }
    function minimizar(si) { estado.minimizada = si; emitir('radio'); guardar(); }

    /* ---------- dónde se ve el vídeo ---------- */
    function anclar(el) {
      if (anfitrion === el) return;
      anfitrion = el;
      seguir();
      if (retenida) return;
      if (!el && !estado.radio) { seguir(); destruirMotor(); sonando = false; estado.reproduciendo = false; emitir('estado'); return; }
      seguir(); // el motor no se toca: solo cambia dónde se ve
    }
    const retenerReanudacion = () => { retenida = true; };
    function reanudar() {
      retenida = false;
      if (!estado.radio || !estado.pista || motor || cargando) return;
      // lo que tardó la página en cargar se descuenta para que no se note el salto
      const extra = estado.reproduciendo ? (Date.now() - estado.guardado) / 1000 : 0;
      cargar(estado.pista, { inicio: estado.tiempo + extra, reproducir: estado.reproduciendo });
    }

    /* ---------- barra inferior estilo Spotify ---------- */
    let raiz = null, arrastrando = false;
    const hhmm = (s) => { s = Math.max(0, Math.floor(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };

    function montarBarra() {
      raiz = document.createElement('div');
      raiz.className = 'radio';
      raiz.id = 'barraRadio';
      raiz.innerHTML = `
        <button type="button" class="radio-pill flotante" data-acc="radio" aria-pressed="false">Modo Radio: <b>OFF</b></button>
        <button type="button" class="radio-flecha arriba" data-acc="desplegar" aria-label="Mostrar el reproductor">${ICONOS.arriba}</button>
        <div class="radio-barra" role="region" aria-label="Reproductor de AniMusic">
          <button type="button" class="radio-flecha" data-acc="plegar" aria-label="Ocultar el reproductor">${ICONOS.abajo}</button>
          <div class="rb-pista">
            <a class="rb-enlace" href="animusic.html" data-campo="enlace"><span data-campo="portada"></span>
              <span class="rb-textos"><strong data-campo="titulo"></strong><small data-campo="anime"></small></span></a>
            <button type="button" class="estrella" data-acc="favorito" aria-label="Favorito" aria-pressed="false">★</button>
          </div>
          <div class="rb-centro">
            <div class="rb-controles">
              <button type="button" class="rb-btn" data-acc="aleatorio" aria-label="Aleatorio">${ICONOS.aleatorio}</button>
              <button type="button" class="rb-btn" data-acc="anterior" aria-label="Anterior">${ICONOS.anterior}</button>
              <button type="button" class="rb-play" data-acc="pausa" aria-label="Reproducir">${ICONOS.play}</button>
              <button type="button" class="rb-btn" data-acc="siguiente" aria-label="Siguiente">${ICONOS.siguiente}</button>
              <button type="button" class="rb-btn" data-acc="repetir" aria-label="Repetir">${ICONOS.repetir}</button>
            </div>
            <div class="rb-tiempos"><span data-campo="t0">0:00</span>
              <input type="range" class="rango" data-campo="progreso" min="0" max="1000" value="0" aria-label="Progreso">
              <span data-campo="t1">--:--</span></div>
          </div>
          <div class="rb-derecha">
            <button type="button" class="rb-btn" data-acc="silencio" aria-label="Silenciar" data-campo="icono-vol">${ICONOS.volumen}</button>
            <input type="range" class="rango vol" data-campo="volumen" min="0" max="100" value="80" aria-label="Volumen">
            <div class="rb-filtros">
              <select class="am-select rb-select" data-campo="origen" aria-label="Qué reproducir: origen">${[...ORIGENES, ['fav', 'Favoritos']].map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select>
              <div class="rb-tipos" role="radiogroup" aria-label="Qué reproducir: tipo">${[['OP', 'Ops'], ['ED', 'Eds'], ['todos', 'Ops & Eds']].map(([v, t]) => `<label class="rb-radio"><input type="radio" name="rb-tipo" value="${v}"><span class="rb-circulo" aria-hidden="true"></span>${t}</label>`).join('')}</div>
            </div>
            <button type="button" class="radio-pill" data-acc="radio" aria-pressed="true">Modo Radio: <b>ON</b></button>
          </div>
        </div>`;
      document.body.appendChild(raiz);
      const $c = (c) => raiz.querySelector(`[data-campo="${c}"]`);
      const acciones = {
        radio: () => modoRadio(!estado.radio), plegar: () => minimizar(true), desplegar: () => minimizar(false),
        pausa: alternarPausa, siguiente: () => siguiente(), anterior, aleatorio: alternarAleatorio, repetir: alternarRepeticion,
        favorito: () => estado.pista && alternarFavorito(estado.pista),
        silencio: () => establecerVolumen(estado.volumen > 0 ? 0 : 0.8),
      };
      raiz.addEventListener('click', (e) => { const b = e.target.closest('[data-acc]'); if (b) acciones[b.dataset.acc]?.(); });
      const prog = $c('progreso');
      prog.addEventListener('input', () => { arrastrando = true; prog.style.setProperty('--p', `${prog.value / 10}%`); $c('t0').textContent = hhmm(prog.value / 1000 * (motor?.duracion() || 0)); });
      prog.addEventListener('change', () => { arrastrando = false; const d = motor?.duracion() || 0; if (d) buscar(prog.value / 1000 * d); });
      $c('volumen').addEventListener('input', (e) => establecerVolumen(e.target.value / 100));
      $c('origen').addEventListener('change', (e) => filtrarRadio({ radioOrigen: e.target.value }));
      raiz.querySelectorAll('input[name="rb-tipo"]').forEach((r) => r.addEventListener('change', () => { if (r.checked) filtrarRadio({ radioTipo: r.value }); }));
      pintarBarra('radio');
    }

    function pintarBarra(tipo) {
      if (!raiz) return;
      const $c = (c) => raiz.querySelector(`[data-campo="${c}"]`);
      if (tipo === 'tiempo' || tipo === 'volumen') {
        const d = motor?.duracion() || 0;
        if (!arrastrando) {
          $c('progreso').value = d ? Math.min(1000, estado.tiempo / d * 1000) : 0;
          $c('progreso').style.setProperty('--p', `${$c('progreso').value / 10}%`);
          $c('t0').textContent = hhmm(estado.tiempo);
        }
        $c('t1').textContent = d ? hhmm(d) : '--:--';
        $c('volumen').value = Math.round(estado.volumen * 100);
        $c('volumen').style.setProperty('--p', `${Math.round(estado.volumen * 100)}%`);
        $c('icono-vol').innerHTML = estado.volumen > 0 ? ICONOS.volumen : ICONOS.silencio;
        if (tipo === 'tiempo') return;
      }
      const modo = !estado.radio ? 'off' : estado.minimizada ? 'min' : 'on';
      raiz.dataset.modo = modo;
      document.body.classList.toggle('con-barra', modo === 'on');
      const p = estado.pista;
      raiz.querySelector('.radio-barra').toggleAttribute('data-vacia', !p);
      if (tipo === 'pista' || tipo === 'radio' || !$c('titulo').textContent) {
        $c('portada').innerHTML = p ? portada(p.portada, p.anime, 'rb-cover') : '';
        $c('titulo').textContent = p ? p.titulo : 'Preparando la radio…';
        $c('anime').textContent = p ? `${p.anime} · ${p.tipo === 'OP' ? 'Opening' : 'Ending'} ${p.numero || ''}`.trim() : '';
        $c('enlace').href = p ? `animusic.html?pista=${encodeURIComponent(p.id)}` : 'animusic.html';
      }
      const fav = esFavorito(p);
      const estrella = raiz.querySelector('.estrella');
      estrella.classList.toggle('es-fav', fav);
      estrella.setAttribute('aria-pressed', String(fav));
      const play = raiz.querySelector('[data-acc="pausa"]');
      play.innerHTML = sonando ? ICONOS.pausa : ICONOS.play;
      play.setAttribute('aria-label', sonando ? 'Pausa' : 'Reproducir');
      raiz.querySelector('[data-acc="aleatorio"]').classList.toggle('activo', estado.aleatorio);
      const rep = raiz.querySelector('[data-acc="repetir"]');
      rep.innerHTML = estado.repetir === 'uno' ? ICONOS.repetirUno : ICONOS.repetir;
      rep.classList.toggle('activo', estado.repetir !== 'no');
      $c('origen').value = estado.radioOrigen;
      raiz.querySelectorAll('input[name="rb-tipo"]').forEach((r) => { r.checked = r.value === estado.radioTipo; });
      raiz.querySelectorAll('.radio-pill').forEach((b) => { b.querySelector('b').textContent = estado.radio ? 'ON' : 'OFF'; b.setAttribute('aria-pressed', String(estado.radio)); });
      if ('mediaSession' in navigator && p) {
        navigator.mediaSession.metadata = new MediaMetadata({ title: p.titulo, artist: p.anime, artwork: p.portada ? [{ src: p.portada }] : [] });
        navigator.mediaSession.playbackState = sonando ? 'playing' : 'paused';
      }
    }

    function arrancar() {
      montarBarra();
      if ('mediaSession' in navigator) {
        [['play', alternarPausa], ['pause', alternarPausa], ['nexttrack', () => siguiente()], ['previoustrack', anterior]]
          .forEach(([a, f]) => { try { navigator.mediaSession.setActionHandler(a, f); } catch { /* no soportado */ } });
      }
      if (estado.radio) cargarFavoritos();
      if (!retenida) reanudar();
      setInterval(() => {
        if (!motor || cargando) return;
        // el estado real del motor manda: si algún evento se perdiera, los botones y el siguiente automático siguen funcionando
        const real = !motor.enPausa();
        if (real !== sonando) { sonando = real; emitir('estado'); }
        if (motor.terminado?.() && !terminados.has(idMotor)) alEvento('ended');
        if (sonando) { estado.tiempo = motor.tiempo(); emitir('tiempo'); }
      }, 250);
      setInterval(() => { if (estado.pista) guardar(); }, 1000);
      const salir = () => { saliendo = true; guardar(); };
      window.addEventListener('animag:datos', () => { bibliotecaP = null; }); // las obras cambiaron: la lista de temas se vuelve a pedir
      window.addEventListener('pagehide', salir);
      window.addEventListener('beforeunload', salir);
      window.addEventListener('pageshow', () => { saliendo = false; }); // volver con «atrás» desde la caché
    }

    return {
      estado, suscribir, biblioteca, cargarFavoritos, esFavorito, alternarFavorito, idPista, claveTipo, ORIGENES, filtrarRadio,
      reproducir, alternarPausa, siguiente, anterior, buscar, establecerVolumen, modoRadio, minimizar,
      anclar, retenerReanudacion, reanudar, arrancar,
      externo: () => externo, sonando: () => sonando, cargando: () => cargando, tiempo: () => estado.tiempo, duracion: () => motor?.duracion() || 0,
    };
  })();

  window.addEventListener('unhandledrejection', (e) => aviso(e.reason?.message || 'Ha ocurrido un error.', true));
  cabecera();
  Musica.arrancar();

  /* =====================================================================
     Navegación sin recarga: se descarga la página destino, se cambia solo el <main> y se cargan los
     scripts de esa vista. Esta página (con la barra y el reproductor de abajo) no se recarga nunca,
     así que el <video>/<audio> sigue sonando sin cortes al moverte por la web.
     ===================================================================== */
  const Router = (() => {
    const original = { doc: document.addEventListener.bind(document), win: window.addEventListener.bind(window) };
    const quitar = { doc: document.removeEventListener.bind(document), win: window.removeEventListener.bind(window) };
    let registro = []; // oyentes de document/window que añade la vista actual: se retiran al salir de ella
    // Solo se retiran los oyentes de los scripts de la vista. Los de librerías externas (la API de YouTube escucha «message»
    // en window) no se tocan: si se quitaran, el reproductor dejaría de recibir su estado y los botones no responderían.
    const hostRe = location.host.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const foraneo = new RegExp(`https?://(?!${hostRe})`);
    const esPropio = () => !foraneo.test(new Error().stack || '');
    document.addEventListener = (t, f, o) => { if (esPropio()) registro.push(['doc', t, f, o]); original.doc(t, f, o); };
    window.addEventListener = (t, f, o) => { if (esPropio()) registro.push(['win', t, f, o]); original.win(t, f, o); };

    const SCRIPTS_FIJOS = new Set(['api.js', 'ui.js']);
    const nombreArchivo = (src) => new URL(src, location.href).pathname.split('/').pop();
    const cargados = new Set([...document.scripts].map((s) => s.src).filter(Boolean));
    let vista = location.pathname;
    let version = 0;

    function cargarScript({ src, texto, tipo }) {
      return new Promise((listo) => {
        const s = document.createElement('script');
        s.async = false;
        if (tipo) s.type = tipo;
        if (src) {
          const externo = new URL(src, location.href).origin !== location.origin;
          if (externo && cargados.has(src)) return listo(); // librerías externas (Chart.js…): una sola vez
          cargados.add(src);
          s.src = externo ? src : `${src}${src.includes('?') ? '&' : '?'}_=${Date.now()}`; // así la vista se ejecuta de nuevo
          s.onload = s.onerror = () => { s.remove(); listo(); };
        } else s.textContent = texto;
        document.body.appendChild(s);
        if (!src) { s.remove(); listo(); }
      });
    }

    function limpiarVista() {
      registro.forEach(([donde, t, f, o]) => quitar[donde](t, f, o));
      registro = [];
      document.querySelectorAll('dialog.modal, .toast').forEach((e) => e.remove());
    }

    async function ir(url, { empujar = true } = {}) {
      const destino = new URL(url, location.href);
      const mio = ++version;
      let doc;
      try {
        const r = await fetch(destino.href, { headers: { Accept: 'text/html' }, signal: AbortSignal.timeout(12000) }); // sin respuesta: navegación normal
        if (!r.ok) throw new Error(String(r.status));
        doc = new DOMParser().parseFromString(await r.text(), 'text/html');
        if (!doc.querySelector('main')) throw new Error('sin main');
      } catch { location.href = destino.href; return; } // si algo falla, navegación normal
      if (mio !== version) return;

      Musica.anclar(null); // el vídeo pasa a la sombra ANTES de quitar la vista: así no se pausa
      limpiarVista();
      if (empujar) history.pushState(null, '', destino.pathname + destino.search + destino.hash);
      vista = destino.pathname;
      document.title = doc.title;
      document.body.dataset.seccion = doc.body.dataset.seccion || '';
      document.querySelectorAll('.cabecera nav a').forEach((a) => {
        const activa = a.dataset.id === document.body.dataset.seccion;
        a.classList.toggle('activa', activa);
        if (activa) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
      });
      document.querySelector('main').replaceWith(document.adoptNode(doc.querySelector('main')));
      window.scrollTo(0, 0);

      for (const s of doc.querySelectorAll('script')) {
        if (mio !== version) return;
        const src = s.getAttribute('src');
        if (src && SCRIPTS_FIJOS.has(nombreArchivo(src))) continue;
        await cargarScript({ src: src && new URL(src, destino).href, texto: s.textContent, tipo: s.type });
      }
    }

    function esInterno(a, e) {
      if (!a || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return false;
      if (a.target && a.target !== '_self') return false;
      if (a.hasAttribute('download') || a.hasAttribute('data-abrir') || a.hasAttribute('data-local')) return false;
      const u = new URL(a.href, location.href);
      return u.origin === location.origin && /\.html$/.test(u.pathname);
    }
    original.doc('click', (e) => {
      const a = e.target.closest('a[href]');
      if (!esInterno(a, e)) return;
      e.preventDefault();
      ir(a.href);
    });
    original.win('popstate', () => { if (location.pathname !== vista) ir(location.href, { empujar: false }); });
    return { ir };
  })();

  /* =====================================================================
     Volver tras un rato de inactividad: el navegador puede haber suspendido la pestaña y el servidor / Nginx cerrado las
     conexiones keep-alive. Al volver se descartan las respuestas guardadas, se pausan los sondeos mientras la pestaña está oculta
     (`esperarVisible`) y, si la página se restaura desde la caché de «atrás/adelante» (pageshow persisted), la vista se vuelve a pintar
     para que no quede ningún estado de carga a medias.
     ===================================================================== */
  const esperarVisible = () => new Promise((listo) => {
    if (!document.hidden) return listo();
    const f = () => { if (!document.hidden) { document.removeEventListener('visibilitychange', f); listo(); } };
    document.addEventListener('visibilitychange', f);
  });
  (() => {
    const anadir = (o, t, f) => EventTarget.prototype.addEventListener.call(o, t, f); // el original: los oyentes de la vista se retiran al navegar, estos no
    let ocultaDesde = 0;
    anadir(document, 'visibilitychange', () => {
      if (document.hidden) { ocultaDesde = Date.now(); return; }
      if (ocultaDesde && Date.now() - ocultaDesde > 30000) API.olvidarCache(); // lo pedido antes de la suspensión puede estar obsoleto o colgado
      ocultaDesde = 0;
    });
    anadir(window, 'pageshow', (e) => {
      if (!e.persisted) return;
      API.olvidarCache();
      Router.ir(location.href, { empujar: false }).catch(() => { location.reload(); });
    });
    anadir(window, 'pagehide', () => { API.olvidarCache(); });
  })();

  window.UI = { musica: Musica, esperarVisible, $, esc, etiquetaProgreso, insignia, portada, tramos, estrellas, miniatura, temporadaActual, indiceTemporada, temporadaDesdeIndice, diaDeHoy, aviso, dialogo, confirmar };
})();
