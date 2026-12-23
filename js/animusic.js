/* AniMusic: rejilla de openings/endings y reproductor. El motor de audio/vídeo y la radio viven en UI.musica. */
(async function () {
  const { $, esc, portada, aviso } = UI;
  const M = UI.musica;
  const app = $('#app');

  let temas = [];
  // siempre datos frescos: así un tema recién añadido en un formulario aparece al entrar
  try { temas = await M.biblioteca(true); } catch (err) { aviso(err.message, true); }
  await M.cargarFavoritos();

  const nombreTipo = (t) => (t.tipo === 'OP' ? 'Opening' : 'Ending');
  const etiquetaTema = (t) => `${nombreTipo(t)} ${t.numero}`;
  const mezclar = (l) => { const a = [...l]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  const porId = (id) => temas.find((t) => t.id === id);
  const estrella = (t, clase = '') => `<button type="button" class="estrella ${clase} ${M.esFavorito(t) ? 'es-fav' : ''}" data-fav="${esc(t.id)}" aria-pressed="${M.esFavorito(t)}" aria-label="Favorito" title="Favorito">★</button>`;

  /* ---------- tarjetas ---------- */
  const tarjeta = (t) => `
    <article class="am-card" data-id="${esc(t.id)}">
      <a class="am-miniatura" href="animusic.html?pista=${encodeURIComponent(t.id)}" data-abrir="${esc(t.id)}">
        ${portada(t.portada, t.anime, 'am-thumb')}<span class="am-tipo ${t.tipo}">${t.tipo}</span>
        <span class="am-play" aria-hidden="true"></span>
      </a>
      <div class="am-info">
        <div class="am-textos"><a class="am-titulo" href="animusic.html?pista=${encodeURIComponent(t.id)}" data-abrir="${esc(t.id)}">${esc(t.titulo)}</a>
          <span class="am-anime">${esc(t.anime)} · ${etiquetaTema(t)}</span></div>
        ${estrella(t)}
      </div>
    </article>`;

  /* ---------- vista de rejilla ---------- */
  let filtro = 'todos', texto = '', tipoObra = 'todos';
  function vistaRejilla() {
    M.anclar(null);
    document.title = 'AniMag - AniMusic';
    app.innerHTML = `
      <div class="am-barra">
        <h2>AniMusic</h2>
        <input type="search" id="amBuscar" placeholder="Buscar tema o anime…" aria-label="Buscar" value="${esc(texto)}">
        <div class="segmentos" role="group" aria-label="Filtro">${[['todos', 'Ops & Eds'], ['OP', 'Openings'], ['ED', 'Endings'], ['fav', 'Favoritos']]
          .map(([v, t]) => `<button type="button" data-f="${v}" class="${filtro === v ? 'activo' : ''}">${t}</button>`).join('')}</div>
        <select class="am-select" id="amTipoObra" aria-label="Tipo de obra">${M.ORIGENES
          .map(([v, t]) => `<option value="${v}" ${tipoObra === v ? 'selected' : ''}>${t}</option>`).join('')}</select>
      </div>
      <div class="am-rejilla" id="amRejilla"></div>`;
    $('#amBuscar').oninput = (e) => { texto = e.target.value; pintarRejilla(); };
    $('#amTipoObra').onchange = (e) => { tipoObra = e.target.value; pintarRejilla(); };
    app.querySelectorAll('[data-f]').forEach((b) => { b.onclick = () => { filtro = b.dataset.f; app.querySelectorAll('[data-f]').forEach((x) => x.classList.toggle('activo', x === b)); pintarRejilla(); }; });
    pintarRejilla();
  }
  function pintarRejilla() {
    const q = texto.trim().toLowerCase();
    const lista = temas.filter((t) => (filtro === 'todos' || (filtro === 'fav' ? M.esFavorito(t) : t.tipo === filtro))
      && (tipoObra === 'todos' || t.tipoEntrada === tipoObra)
      && (!q || `${t.titulo} ${t.anime}`.toLowerCase().includes(q)));
    UI.tramos($('#amRejilla'), lista.length ? lista.map(tarjeta) : [`<p class="suave am-vacio">${
      !temas.length ? 'Aún no hay openings ni endings con enlace: elígelos de las sugerencias o ponles una URL en los formularios de tus animes.'
        : filtro === 'fav' && !q ? 'Todavía no tienes favoritos: pulsa la ★ de cualquier tema.' : 'Sin resultados.'}</p>`], 48);
  }

  /* ---------- vista de reproductor ---------- */
  let pestana = 'todos', actual = null, listaTodos = [];
  const recomendados = (p) => {
    const generos = new Set(String(p.genero || '').split(',').map((g) => g.trim().toLowerCase()).filter(Boolean));
    const puntos = (t) => (t.obra_id === p.obra_id ? 100 : 0)
      + [...generos].filter((g) => String(t.genero || '').toLowerCase().includes(g)).length * 10
      + (t.estrellas >= 4 ? 5 + (t.estrellas - 4) : 0);
    return temas.filter((t) => t.id !== p.id).map((t) => [t, puntos(t)]).filter(([, n]) => n > 0)
      .sort((a, b) => b[1] - a[1]).map(([t]) => t).slice(0, 24);
  };
  const listaPestana = () => {
    if (pestana === 'fav') return temas.filter((t) => M.esFavorito(t));
    if (pestana === 'rec') return actual ? recomendados(actual) : [];
    return listaTodos;
  };

  const fila = (t) => `
    <li class="am-fila ${actual && t.id === actual.id ? 'actual' : ''}" data-id="${esc(t.id)}">
      <a class="am-miniatura" href="animusic.html?pista=${encodeURIComponent(t.id)}" data-abrir="${esc(t.id)}">${portada(t.portada, t.anime, 'am-thumb')}<span class="am-tipo ${t.tipo}">${t.tipo}</span></a>
      <div class="am-textos"><a class="am-titulo" href="animusic.html?pista=${encodeURIComponent(t.id)}" data-abrir="${esc(t.id)}">${esc(t.titulo)}</a>
        <span class="am-anime">${esc(t.anime)}</span></div>
      ${estrella(t)}
    </li>`;

  function pintarLateral() {
    const l = listaPestana();
    $('#amLista').innerHTML = l.map(fila).join('') || `<li class="suave am-vacio">${pestana === 'fav' ? 'Aún no hay favoritos.' : 'Nada que recomendar todavía.'}</li>`;
    app.querySelectorAll('[data-p]').forEach((b) => b.classList.toggle('activo', b.dataset.p === pestana));
  }
  // artista: el guardado en el formulario o el que ha encontrado AnimeThemes / el canal del vídeo
  function pintarArtista() {
    const el = $('#amArtista');
    if (!el || !actual) return;
    const propio = M.estado.pista?.id === actual.id ? M.estado.pista.artista : '';
    const artista = actual.artista || propio || '';
    el.textContent = artista;
    el.hidden = !artista;
  }
  // vídeo que YouTube no deja incrustar y sin sustituto: botón para verlo directamente en YouTube
  function pintarExterno() {
    const el = $('#amYT');
    if (!el) return;
    const url = M.externo();
    el.hidden = !url;
    el.innerHTML = url ? `<a class="btn primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Abrir en YouTube ↗</a><span class="suave">Este vídeo no permite reproducirse aquí.</span>` : '';
  }
  function pintarFicha() {
    if (!actual) return;
    $('#amTitulo').textContent = actual.titulo;
    pintarArtista();
    // el nombre del anime abre su formulario
    $('#amSub').innerHTML = `<a class="am-anime-enlace" href="formulario.html?obra=${encodeURIComponent(actual.obra_id)}&temporada=${encodeURIComponent(actual.temporada_id)}" title="Abrir la ficha del anime">${esc(actual.anime)}</a> · ${esc(etiquetaTema(actual))}`;
    const f = M.esFavorito(actual);
    const b = $('#amFavorito');
    b.classList.toggle('es-fav', f);
    b.setAttribute('aria-pressed', String(f));
    b.textContent = f ? '★ Favorito' : '☆ Favorito';
    $('#amFila').innerHTML = recomendados(actual).slice(0, 12).map(tarjeta).join('') || '<p class="suave am-vacio">Sin recomendaciones por ahora.</p>';
    document.title = `AniMag - ${actual.titulo}`;
  }

  function vistaReproductor(t, { iniciar }) {
    actual = t;
    if (!listaTodos.length) listaTodos = mezclar(temas).slice(0, 30);
    if (!listaTodos.some((x) => x.id === t.id)) listaTodos = [t, ...listaTodos.slice(0, 29)];
    app.innerHTML = `
      <p><a class="am-volver" href="animusic.html" id="amVolver" data-local>← Todos los temas</a></p>
      <div class="am-reproductor">
        <section class="am-principal">
          <div class="am-aviso-yt" id="amYT" hidden></div>
          <div class="am-video" id="amVideo"><div class="am-cargando" id="amCargando">Buscando vídeo…</div></div>
          <h1 id="amTitulo"></h1>
          <p class="am-artista" id="amArtista" hidden></p>
          <div class="am-meta"><span class="suave" id="amSub"></span>
            <button type="button" class="btn ghost" id="amFavorito" aria-pressed="false">☆ Favorito</button></div>
        </section>
        <aside class="am-lateral panel">
          <h3>Siguientes</h3>
          <div class="segmentos" role="tablist">${[['todos', 'Todos'], ['rec', 'Recomendado'], ['fav', 'Favoritos']]
            .map(([v, n]) => `<button type="button" role="tab" data-p="${v}">${n}</button>`).join('')}</div>
          <ol class="am-lista" id="amLista"></ol>
        </aside>
      </div>
      <h2>Más para escuchar</h2>
      <div class="am-fila-h" id="amFila"></div>`;
    $('#amFavorito').onclick = () => actual && M.alternarFavorito(actual);
    app.querySelectorAll('[data-p]').forEach((b) => { b.onclick = () => { pestana = b.dataset.p; pintarLateral(); }; });
    pintarFicha(); pintarLateral(); pintarExterno();
    M.anclar($('#amVideo'));
    if (iniciar) M.reproducir(t, listaPestana());
  }

  /* ---------- navegación sin recargar (así no se corta lo que suena) ---------- */
  function mostrar(idPista, { iniciar = true } = {}) {
    const t = idPista && porId(idPista);
    if (idPista && !t) aviso('Ese tema ya no está en tus formularios.', true);
    if (!t) return vistaRejilla();
    const mismo = M.estado.radio && M.estado.pista?.id === t.id; // la radio ya lo estaba reproduciendo
    vistaReproductor(t, { iniciar: iniciar && !mismo });
  }
  // ?pista=<id> o, alternativamente, ?temporada=<id>&tipo=OP|ED&idx=<n> (n empieza en 1)
  const idDeUrl = () => {
    const q = new URLSearchParams(location.search);
    if (q.get('pista')) return q.get('pista');
    const tipo = (q.get('tipo') || '').toUpperCase();
    const t = q.get('temporada') && temas.find((x) => x.temporada_id === q.get('temporada') && x.tipo === tipo && x.numero === Number(q.get('idx')));
    return t ? t.id : null;
  };

  document.addEventListener('click', (e) => {
    const a = e.target.closest('[data-abrir]');
    if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.button === 0) {
      e.preventDefault();
      history.pushState(null, '', `animusic.html?pista=${encodeURIComponent(a.dataset.abrir)}`);
      mostrar(a.dataset.abrir);
      window.scrollTo({ top: 0 });
      return;
    }
    if (e.target.closest('#amVolver')) {
      e.preventDefault();
      history.pushState(null, '', 'animusic.html');
      mostrar(null);
      return;
    }
    const f = e.target.closest('[data-fav]');
    if (f && app.contains(f)) { const t = porId(f.dataset.fav); if (t) M.alternarFavorito(t); }
  });
  window.addEventListener('popstate', () => { if (location.pathname.endsWith('animusic.html')) mostrar(idDeUrl(), { iniciar: true }); });

  // cambios de pista (siguiente automático, barra inferior…) y de favoritos
  M.suscribir((tipo) => {
    if (tipo === 'externo' || tipo === 'pista') pintarExterno();
    if (tipo === 'pista') {
      const p = M.estado.pista && porId(M.estado.pista.id);
      if (p && $('#amVideo') && p.id === actual?.id) pintarArtista();
      if (p && $('#amVideo') && p.id !== actual?.id) {
        actual = p;
        history.replaceState(null, '', `animusic.html?pista=${encodeURIComponent(p.id)}`);
        pintarFicha(); pintarLateral();
      }
    } else if (tipo === 'favoritos') {
      app.querySelectorAll('[data-fav]').forEach((b) => { const t = porId(b.dataset.fav); if (t) { b.classList.toggle('es-fav', M.esFavorito(t)); b.setAttribute('aria-pressed', String(M.esFavorito(t))); } });
      if ($('#amFavorito')) pintarFicha();
      if ($('#amLista') && pestana === 'fav') pintarLateral();
      if ($('#amRejilla') && filtro === 'fav') pintarRejilla();
    } else if (tipo === 'estado' && $('#amCargando')) {
      $('#amCargando').hidden = M.sonando() || !M.cargando();
    }
  });

  mostrar(idDeUrl());
})();
