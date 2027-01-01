/* =====================================================================
   Animag · Capa de datos
   ---------------------------------------------------------------------
   ÚNICO archivo que toca el almacenamiento. Hoy usa localStorage; para
   pasar a FastAPI sustituye el cuerpo de cada función pública por el
   fetch indicado en su comentario. Las páginas no cambian.

   Modelo (pensado para 2 tablas en SQLite: obras 1─N temporadas)

   Obra      { id, tipo_obra:'anime'|'manga', nombre, progreso_base,
               creado_en, temporadas:[Temporada] }
   Temporada { id, nombre, creador, estudio, editorial_espana (manga), genero, tipo, temporada,
               episodios, duracion, estado_emision,
               temporada_emision:'Otoño 2026', dia_emision:'Lunes', anio_publicacion,
               episodios_vistos, tomos (manga), tomos_leidos, fecha_inicio_emision:'AAAA-MM-DD' (solo anime),
               sinopsis, progreso, plataformas:[], atributos:{...0-100},
               personajes:[], openings:[], endings:[], momentos,
               portada, estrellas:0-5, actualizado_en }
   progreso_base: progreso de una obra que aún no tiene formularios.
   ===================================================================== */
(function () {
  'use strict';

  const CONSTANTES = Object.freeze({
    PROGRESOS: ['Viendo', 'Pendiente', 'Completado', 'En pausa', 'Dropeado'],
    TIPOS: {
      anime: ['Anime', 'Película', 'OVA', 'ONA', 'Especial'],
      manga: ['Manga', 'Manhwa', 'Manhua', 'One-shot', 'Novela ligera'],
    },
    ESTADOS_EMISION: ['En emisión', 'Finalizado', 'Próximamente'],
    ESTACIONES: ['Invierno', 'Primavera', 'Verano', 'Otoño'],
    DIAS: ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'],
    ATRIBUTOS: ['Romántico', 'Divertido', 'Triste', 'Emocionante', 'Frustrante'],
    PLATAFORMAS_MANGA: ['Físico', 'MangaOni', 'ManhwaWeb', 'InManga', 'MangaDex', 'Novel Cool'],
    GENEROS: ['Acción', 'Aventura', 'Comedia', 'Drama', 'Ecchi', 'Fantasía', 'Terror', 'Mahou Shoujo', 'Mecha', 'Música',
      'Deportes', 'Misterio', 'Psicológico', 'Romance', 'Ciencia ficción', 'Slice of life', 'Yuri', 'Yaoi', 'Gore', 'Hentai'],
    PLATAFORMAS: ['Anime id', 'Netflix', 'Prime Video', 'AnimeFLV', 'AnimeFlash', 'AnimeFenix', 'AnimeMew', 'JKAnime', 'MonosChinos',
      'Crunchyroll', 'AnimeAV1', 'Anime Online Ninja'],
  });

  // La lista de obras se pide muchas veces (cada página, cada autocompletado): peticiones iguales a la vez comparten una sola
  // y el resultado vale 20 s. Cualquier guardado la invalida.
  const cacheObras = new Map();
  const VIGENCIA_OBRAS = 20000;

  /* fetch que nunca se queda colgado: si el servidor o Nginx cerraron una conexión keep-alive tras un rato de inactividad, la petición
     muerta se corta a los `ms` ms (respetando una `signal` externa) en lugar de congelar la interfaz hasta recargar. */
  const ESPERA_MS = 15000;
  const ESPERA_LARGA_MS = 120000; // IA, noticias, búsquedas de música, importar / exportar, emisión, intercambio del código de MAL
  const LENTAS = ['/api/ia', '/api/noticias', '/api/musica/', '/api/importar', '/api/exportar', '/api/emision/', '/api/mal/auth/codigo', '/api/portadas'];
  async function fetchConEspera(url, opciones = {}, ms = ESPERA_MS) {
    const ctrl = new AbortController();
    const externa = opciones.signal;
    if (externa) { if (externa.aborted) ctrl.abort(); else externa.addEventListener('abort', () => ctrl.abort(), { once: true }); }
    const reloj = setTimeout(() => ctrl.abort(), ms);
    try {
      return await fetch(url, { ...opciones, signal: ctrl.signal });
    } catch (err) {
      if (err.name === 'AbortError' && !externa?.aborted) throw new Error('El servidor no responde. Vuelve a intentarlo en unos segundos.');
      throw err;
    } finally { clearTimeout(reloj); }
  }

  async function req(url, opciones = {}) {
    const ms = LENTAS.some((p) => url.startsWith(p)) ? ESPERA_LARGA_MS : ESPERA_MS;
    const pedir = () => fetchConEspera(url, {
      headers: { 'Content-Type': 'application/json', ...(opciones.headers || {}) },
      ...opciones,
    }, ms);
    let res;
    try {
      res = await pedir();
    } catch (err) {
      // una lectura (GET) que falla por una conexión muerta se repite una vez con conexión nueva; los guardados no se repiten
      const esLectura = !opciones.method || opciones.method === 'GET';
      if (!esLectura || opciones.signal?.aborted) throw err;
      res = await pedir();
    }
    if (!res.ok) {
      let msg = `Error ${res.status}`;
      try {
        const err = await res.json();
        if (err.detail) msg = err.detail;
      } catch {}
      throw new Error(msg);
    }
    // cualquier cambio en obras/temporadas avisa a quien guarde copias (la lista de temas de AniMusic)
    if (opciones.method && opciones.method !== 'GET' && !url.includes('/musica/')) {
      cacheObras.clear();
      window.dispatchEvent(new Event('animag:datos'));
    }
    return res.json();
  }

  async function obtenerObras({ tipo_obra } = {}) {
    const q = tipo_obra ? `?tipo_obra=${encodeURIComponent(tipo_obra)}` : '';
    let c = cacheObras.get(q);
    if (!c || Date.now() - c.t > VIGENCIA_OBRAS) {
      c = { t: Date.now(), p: req(`/api/obras${q}`) };
      cacheObras.set(q, c);
      c.p.catch(() => { if (cacheObras.get(q) === c) cacheObras.delete(q); });
    }
    return (await c.p).slice(); // copia del array: quien la ordene no descoloca a los demás
  }

  async function obtenerObra(id) {
    try {
      return await req(`/api/obras/${encodeURIComponent(id)}`);
    } catch {
      return null;
    }
  }

  async function guardarObra(obra) {
    return req('/api/obras', { method: 'POST', body: JSON.stringify(obra) });
  }

  // orden personalizado del índice: ids de ese tipo en el orden deseado
  async function reordenarObras(tipo_obra, ids) {
    return req('/api/obras/orden', { method: 'PUT', body: JSON.stringify({ tipo_obra, ids }) });
  }

  async function eliminarObra(id) {
    await req(`/api/obras/${encodeURIComponent(id)}`, { method: 'DELETE' });
  }

  async function guardarTemporada(obraId, datos) {
    return req(`/api/obras/${encodeURIComponent(obraId)}/temporadas`, {
      method: 'POST',
      body: JSON.stringify(datos),
    });
  }

  async function eliminarTemporada(_obraId, temporadaId) {
    await req(`/api/temporadas/${encodeURIComponent(temporadaId)}`, { method: 'DELETE' });
  }

  async function moverTemporada(origenId, temporadaId, destinoId) {
    await req(`/api/temporadas/${encodeURIComponent(temporadaId)}/obra`, {
      method: 'PUT',
      body: JSON.stringify({ origen_id: origenId, destino_id: destinoId }),
    });
  }

  async function subirPortada(file) {
    const fd = new FormData();
    fd.append('archivo', file);
    const res = await fetchConEspera('/api/portadas', { method: 'POST', body: fd }, ESPERA_LARGA_MS);
    if (!res.ok) throw new Error('No se pudo subir la imagen al servidor.');
    const data = await res.json();
    return data.url;
  }

  /* ---- Géneros y año de una ficha ---- */
  const GENEROS_ES = {
    action: 'Acción', adventure: 'Aventura', comedy: 'Comedia', drama: 'Drama', fantasy: 'Fantasía', horror: 'Terror',
    music: 'Música', sports: 'Deportes', mystery: 'Misterio', psychological: 'Psicológico', romance: 'Romance',
    'sci-fi': 'Ciencia ficción', supernatural: 'Sobrenatural', thriller: 'Suspense', 'slice of life': 'Slice of life',
  };
  const listaGeneros = (texto) => String(texto || '').split(/[,/·]/).map((g) => g.trim()).filter(Boolean)
    .map((g) => GENEROS_ES[g.toLowerCase()] || g);
  const traducirGeneros = (texto) => listaGeneros(texto).join(', ');

  // para comparar sin importar mayúsculas, tildes o si se guardó en inglés
  const claveGenero = (g) => String(g).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
  const generosDe = (t) => listaGeneros(t?.genero).map(claveGenero);

  // año de emisión o publicación de una ficha; null si no consta
  function anioDe(t) {
    const m = /(?:19|20)\d{2}/.exec([t?.temporada_emision, t?.anio_publicacion, t?.fecha_inicio_emision, t?.temporada]
      .find((v) => /(?:19|20)\d{2}/.test(v || '')) || '');
    return m ? Number(m[0]) : null;
  }

  /* ---- Stats calculadas a partir de las obras ---- */
  // máx. 10 por vitrina; en completados, lo más reciente primero
  async function obtenerVitrinas() {
    const todas = (await obtenerObras()).flatMap((o) => (o.temporadas || []).map((t) => ({
      obra_id: o.id, temporada_id: t.id, tipo_obra: o.tipo_obra, progreso: t.progreso,
      titulo: t.nombre || o.nombre, portada: t.portada,
      // cuándo pasó a «Completado» (el servidor lo conserva al editar otros datos); si no consta, la última vez que se guardó
      fecha: String(t.completado_en || t.actualizado_en || t.creado_en || o.creado_en || ''),
      futura: (comienzoTemporada(t.temporada_emision) ?? 0) > Date.now(),
    })));
    const bloque = (tipo, progreso) => todas.filter((x) => x.tipo_obra === tipo && x.progreso === progreso);
    const recientes = (tipo) => bloque(tipo, 'Completado').sort((a, b) => b.fecha.localeCompare(a.fecha)).slice(0, 10);
    return {
      anime_viendo: bloque('anime', 'Viendo').filter((x) => !x.futura).slice(0, 10), anime_completados: recientes('anime'),
      manga_viendo: bloque('manga', 'Viendo').slice(0, 10), manga_completados: recientes('manga'),
    };
  }

  // cuenta obras (no formularios): con alguno completado, o sin formularios y completadas
  async function obtenerTitulosCompletados() {
    const total = { anime: 0, manga: 0 };
    (await obtenerObras()).forEach((o) => {
      const ts = o.temporadas || [];
      const completada = ts.length
        ? ts.some((t) => t.progreso === 'Completado')
        : o.progreso_base === 'Completado';
      if (completada) total[o.tipo_obra]++;
    });
    return total;
  }

  async function obtenerNoticias() {
    return req('/api/noticias');
  }

  async function obtenerEstadisticas() {
    return req('/api/estadisticas');
  }

  async function consultarIA({ mensaje, buscar_en = 'pendientes', formato = 'ambos' }) {
    return req('/api/ia', {
      method: 'POST',
      body: JSON.stringify({ mensaje, buscar_en, formato }),
    });
  }

  async function exportarDatos() {
    return req('/api/exportar');
  }

  /* ---- AniMusic ---- */
  async function buscarMusica({ anime, tema, tipo, n, url, solo }) {
    const q = new URLSearchParams({ anime, tema: tema || '', tipo: tipo || 'OP' });
    if (n) q.set('n', n);
    if (url) q.set('url', url);
    if (solo) q.set('solo', solo); // 'animethemes': sin respaldo de YouTube
    return req(`/api/musica/buscar?${q}`);
  }
  // openings y endings oficiales de un anime (con artista) para autocompletar el formulario
  const sugerirTemas = (anime) => req(`/api/musica/sugerencias?${new URLSearchParams({ anime })}`);
  const sugerirVideos = ({ q, anime, tipo }, opciones = {}) =>
    req(`/api/musica/sugerencias?${new URLSearchParams({ q, anime: anime || '', tipo: tipo || 'OP' })}`, opciones);
  // URL directa de un vídeo de YouTube (yt-dlp) para el <video> nativo
  const streamYoutube = (id) => req(`/api/musica/stream?${new URLSearchParams({ id })}`);
  // estado: ok | otro_anime | desconocido
  const validarTema = ({ anime, tema, tipo }) => req(`/api/musica/validar?${new URLSearchParams({ anime, tema, tipo })}`);
  // openings y endings oficiales listos para guardar en una temporada: { openings, endings, temas_extra }
  // (el mismo servicio y formato que al autocompletar un formulario: título, artista y vídeo; todos con enlace verificado)
  async function temasOficiales(...nombres) {
    for (const nombre of [...new Set(nombres.filter(Boolean))]) {
      let r;
      try { r = await sugerirTemas(nombre); } catch { continue; }
      const temas_extra = {};
      const lista = (arr, tipo) => (arr || []).map((s) => {
        temas_extra[`${tipo}~${s.titulo}`] = { ...(s.url && { url: s.url }), ...(s.artista && { artista: s.artista }), verificado: true };
        return s.titulo;
      });
      const openings = lista(r.openings, 'OP'), endings = lista(r.endings, 'ED');
      if (openings.length || endings.length) return { openings, endings, temas_extra };
    }
    return null;
  }
  const obtenerFavoritosMusica = () => req('/api/musica/favoritos');
  const marcarFavoritoMusica = ({ temporada_id, tipo, titulo }, favorito = true) =>
    req('/api/musica/favoritos', { method: 'POST', body: JSON.stringify({ temporada_id, tipo, titulo, favorito }) });

  async function importarDatos(data) {
    await req('/api/importar', { method: 'POST', body: JSON.stringify(data) });
  }

  // Copia grande (decenas de MB con portadas): se envía el archivo tal cual como multipart, sin leerlo ni reserializarlo en el navegador
  async function importarArchivo(archivo) {
    const form = new FormData();
    form.append('archivo', archivo, archivo.name || 'copia.json');
    const res = await fetchConEspera('/api/importar/archivo', { method: 'POST', body: form }, 15 * 60 * 1000); // sin Content-Type: el navegador pone el boundary
    if (!res.ok) {
      let msg = `Error ${res.status}`;
      if (res.status === 413) msg = 'El archivo es demasiado grande para el servidor (si hay un proxy delante, sube su límite: nginx client_max_body_size 200m).';
      try { const err = await res.json(); if (err.detail) msg = err.detail; } catch {}
      throw new Error(msg);
    }
    cacheObras.clear();
    window.dispatchEvent(new Event('animag:datos'));
    return res.json();
  }

  /* ---- MyAnimeList y emisiones ---- */
  const estadoMal = () => req('/api/mal/estado');
  const urlAutorizacionMal = () => req('/api/mal/auth/url');
  const enviarCodigoMal = (code) => req('/api/mal/auth/codigo', { method: 'POST', body: JSON.stringify({ code }) });
  const desconectarMal = () => req('/api/mal/desconectar', { method: 'POST', body: '{}' });
  const sincronizarMal = (tipo) => req('/api/sync/mal', { method: 'POST', body: JSON.stringify({ tipo }) });
  const estadoSincronizacionMal = () => req('/api/sync/mal/estado');
  const comprobarEmision = () => req('/api/emision/comprobar', { method: 'POST', body: '{}' });

  // fecha ('AAAA-MM-DD…' o marca de tiempo) como día sin horas; null si no vale
  function diaDe(valor) {
    if (!valor) return null;
    if (typeof valor === 'number') {
      const f = new Date(valor < 1e11 ? valor * 1000 : valor); // segundos o milisegundos
      return Date.UTC(f.getFullYear(), f.getMonth(), f.getDate());
    }
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(valor);
    return m ? Date.UTC(+m[1], m[2] - 1, +m[3]) : null;
  }

  // primer día de «Otoño 2026», etc.
  function comienzoTemporada(txt) {
    const [estacion, anio] = String(txt || '').split(' ');
    const i = CONSTANTES.ESTACIONES.indexOf(estacion);
    return i >= 0 && Number(anio) ? Date.UTC(Number(anio), i * 3, 1) : null;
  }

  /* Capítulo de esta semana (siempre 1 o más). Sin fecha_inicio_emision se estima
     desde la fecha de creación, nunca antes del comienzo de su temporada. */
  function capituloOficial(t, creadoEn) {
    let inicio = diaDe(t.fecha_inicio_emision);
    if (inicio === null) {
      const creado = diaDe(t.creado_en || creadoEn);
      if (creado !== null) inicio = Math.max(creado, comienzoTemporada(t.temporada_emision) ?? creado);
    }
    if (inicio === null) return 1;
    const ahora = new Date();
    const hoy = Date.UTC(ahora.getFullYear(), ahora.getMonth(), ahora.getDate());
    const cap = Math.max(1, Math.floor((hoy - inicio) / (7 * 86400000)) + 1);
    const total = totalEpisodios(t);
    return total ? Math.min(cap, total) : cap;
  }
  function totalEpisodios(t) {
    const n = Number(t?.episodios);
    return Number.isInteger(n) && n > 0 ? n : null;
  }
  function totalTomos(t) {
    const n = Number(t?.tomos);
    return Number.isInteger(n) && n > 0 ? n : null;
  }

  /* ---- AniList (GraphQL público, sin clave). Límite aproximado: 30 peticiones/min ---- */
  // la URL va partida para que no se recorte al copiar y pegar
  const ANILIST = 'https://' + 'graphql.anilist.co';
  const ESTACION_ANILIST = { WINTER: 'Invierno', SPRING: 'Primavera', SUMMER: 'Verano', FALL: 'Otoño' };
  // Respuestas de AniList: en memoria y en localStorage (6 h), para no repetir peticiones al recargar o cambiar de página
  const cacheAniList = (() => {
    const CLAVE = 'animag.anilist', VIGENCIA = 6 * 3600 * 1000, MAX = 200;
    let datos = null, guardando = 0;
    const cargar = () => {
      if (datos) return datos;
      try { datos = JSON.parse(localStorage.getItem(CLAVE) || '{}'); } catch { datos = {}; }
      return datos;
    };
    const vivo = (e) => e && Date.now() - e.t < VIGENCIA;
    return {
      has: (k) => vivo(cargar()[k]),
      get: (k) => cargar()[k].v,
      set(k, v) {
        cargar()[k] = { t: Date.now(), v };
        clearTimeout(guardando);
        guardando = setTimeout(() => {
          try {
            const vivas = Object.entries(datos).filter(([, e]) => vivo(e)).sort((a, b) => b[1].t - a[1].t).slice(0, MAX);
            datos = Object.fromEntries(vivas);
            localStorage.setItem(CLAVE, JSON.stringify(datos));
          } catch { /* sin espacio: la caché en memoria sigue valiendo */ }
        }, 400);
      },
    };
  })();
  const enVuelo = new Map(); // peticiones idénticas a AniList a la vez: una sola

  const consultaAniList = (cuantas, orden) => `
    query ($search: String, $type: MediaType) {
      Page(perPage: ${cuantas}) {
        media(search: $search, type: $type, sort: ${orden}, isAdult: false) {
          title { romaji english }
          format status season seasonYear
          startDate { year month day }
          episodes chapters volumes duration
          nextAiringEpisode { airingAt }
          staff(sort: [RELEVANCE], perPage: 10) { edges { role node { name { full } } } }
          studios { edges { isMain node { name } } }
          externalLinks { site type language }
          genres
          description(asHtml: false)
          coverImage { medium large }
        }
      }
    }`;

  const TIPO_ANILIST = {
    TV: 'Anime', TV_SHORT: 'Anime', MOVIE: 'Película', OVA: 'OVA', ONA: 'ONA', SPECIAL: 'Especial',
    MANGA: 'Manga', ONE_SHOT: 'One-shot', NOVEL: 'Novela ligera',
  };
  const ESTADO_ANILIST = { FINISHED: 'Finalizado', RELEASING: 'En emisión', NOT_YET_RELEASED: 'Próximamente' };

  // creador original o, si no hay, autor de la historia o director principal (por ese orden)
  const ROLES_CREADOR = [
    /^original creator/i, /^original story/i, /^story & art/i, /^story( \(|$)/i,
    /^(chief )?director( \(|$)/i, /^art( \(|$)/i,
  ];
  function creadorDe(staff) {
    for (const rol of ROLES_CREADOR) {
      const quien = (staff?.edges || []).find((e) => rol.test(e.role || ''));
      if (quien?.node?.name?.full) return quien.node.name.full;
    }
    return '';
  }

  function duracionTexto(minutos) {
    if (!minutos) return '';
    if (minutos < 60) return `${minutos} min`;
    const resto = minutos % 60;
    return `${Math.floor(minutos / 60)}h${resto ? ` ${resto} min` : ''}`;
  }

  // 'AAAA-MM-DD' solo si AniList da la fecha completa
  function fechaIso({ year, month, day } = {}) {
    if (!year || !month || !day) return '';
    return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  }

  // en emisión manda el próximo capítulo (en tu hora local); si no, la fecha de estreno
  function diaEmision(m, fecha) {
    const proximo = m.status === 'RELEASING' && m.nextAiringEpisode?.airingAt;
    const d = proximo ? new Date(proximo * 1000) : fecha ? new Date(`${fecha}T12:00:00`) : null;
    return d ? CONSTANTES.DIAS[(d.getDay() + 6) % 7] : '';
  }

  /* AniList no guarda editorial ni revista de un manga: se usa su «studio» si lo tiene y,
     si no, la web de publicación en el idioma original. A menudo no hay ninguna. */
  const REDES = /official|twitter|^x$|instagram|youtube|tiktok|facebook|pixiv$|weibo|bilibili|wikipedia/i;
  function estudioDe(m, type) {
    const todos = m.studios?.edges || [];
    const elegidos = type === 'ANIME' ? todos.filter((e) => e.isMain) : todos;
    const nombres = elegidos.map((e) => e.node?.name).filter(Boolean).join(', ');
    if (nombres || type === 'ANIME') return nombres;
    return (m.externalLinks || []).find((l) => ['Japanese', 'Korean', 'Chinese'].includes(l.language) && !REDES.test(l.site))?.site || '';
  }

  function textoPlano(html) {
    const conSaltos = String(html || '').replace(/\n/g, ' ').replace(/<br\s*\/?>/gi, '\n');
    // DOMParser quita las etiquetas y traduce entidades sin ejecutar nada
    const texto = new DOMParser().parseFromString(conSaltos, 'text/html').body.textContent;
    return texto.replace(/[ \t]+\n/g, '\n').replace(/\n[ \t]+/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  }

  function pedirAniList(texto, tipoObra, query, preferido, signal) {
    const type = tipoObra === 'manga' ? 'MANGA' : 'ANIME';
    const clave = JSON.stringify([query, type, texto.toLowerCase()]);
    if (cacheAniList.has(clave)) return Promise.resolve(cacheAniList.get(clave));
    if (signal) return pedirAniListRed(texto, type, clave, query, preferido, signal); // cancelable: no se comparte
    if (!enVuelo.has(clave)) enVuelo.set(clave, pedirAniListRed(texto, type, clave, query, preferido).finally(() => enVuelo.delete(clave)));
    return enVuelo.get(clave);
  }

  async function pedirAniListRed(texto, type, clave, query, preferido, signal) {

    // se corta a los 8 s, o antes si quien llama cancela
    const control = new AbortController();
    const cortar = () => control.abort();
    signal?.addEventListener('abort', cortar);
    const reloj = setTimeout(cortar, 8000);
    try {
      const res = await fetch(ANILIST, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ query, variables: { search: texto, type } }),
        signal: control.signal,
      });
      if (!res.ok) throw new Error(`AniList respondió ${res.status}`);
      const lista = ((await res.json()).data?.Page?.media || []).map((m) => {
        const titulos = [m.title?.english, m.title?.romaji].filter(Boolean);
        const mes = m.startDate?.month;
        const estaciones = CONSTANTES.ESTACIONES;
        const fecha = type === 'ANIME' ? fechaIso(m.startDate || {}) : '';
        return {
          // si escribes en romaji se muestra en romaji; si no, en inglés
          titulo: titulos.find((t) => t.toLowerCase().startsWith(preferido.toLowerCase())) || titulos[0] || '',
          tipo: TIPO_ANILIST[m.format] || '',
          creador: creadorDe(m.staff),
          duracion: type === 'ANIME' ? duracionTexto(m.duration) : '',
          estado_emision: ESTADO_ANILIST[m.status] || '',
          fecha_inicio_emision: fecha,
          dia_emision: type === 'ANIME' ? diaEmision(m, fecha) : '',
          anio: String((type === 'ANIME' && m.seasonYear) || m.startDate?.year || ''),
          estacion: type === 'ANIME'
            ? ESTACION_ANILIST[m.season] || (mes ? estaciones[Math.floor((mes - 1) / 3)] : '')
            : '',
          episodios: String((type === 'ANIME' ? m.episodes : m.chapters) || ''),
          tomos: type === 'MANGA' ? String(m.volumes || '') : '',
          titulos,
          estudio: estudioDe(m, type),
          genero: traducirGeneros((m.genres || []).join(', ')),
          sinopsis: textoPlano(m.description),
          miniatura: m.coverImage?.medium || m.coverImage?.large || '',
          portada: m.coverImage?.large || m.coverImage?.medium || '',
        };
      });
      cacheAniList.set(clave, lista);
      return lista;
    } finally {
      clearTimeout(reloj);
      signal?.removeEventListener('abort', cortar);
    }
  }

  /* ---- Traducción de sinopsis (inglés → español), sin clave ---- */
  const TRADUCTOR_GOOGLE = 'https://' + 'translate.googleapis.com/translate_a/single'; // no oficial
  const TRADUCTOR_MYMEMORY = 'https://' + 'api.mymemory.translated.net/get'; // reserva: 500 bytes por petición

  async function pedirJson(url) {
    const res = await fetch(url, { signal: AbortSignal.timeout(6000) });
    if (!res.ok) throw new Error(`El traductor respondió ${res.status}`);
    return res.json();
  }

  async function conGoogle(texto) {
    const q = new URLSearchParams({ client: 'gtx', sl: 'en', tl: 'es', dt: 't', q: texto });
    const datos = await pedirJson(`${TRADUCTOR_GOOGLE}?${q}`);
    const salida = datos[0].map((frase) => frase[0]).join('').trim();
    if (!salida) throw new Error('Traducción vacía');
    return salida;
  }

  // trocea por palabras sin pasar del límite de bytes
  function trocear(texto, limite = 480) {
    const bytes = (x) => new TextEncoder().encode(x).length;
    const trozos = [];
    let actual = '';
    for (const palabra of texto.split(' ')) {
      const junto = actual ? `${actual} ${palabra}` : palabra;
      if (actual && bytes(junto) > limite) {
        // mejor cortar al final de la última frase completa
        const punto = Math.max(actual.lastIndexOf('. '), actual.lastIndexOf('! '), actual.lastIndexOf('? '));
        const resto = punto > 0 ? actual.slice(punto + 2) : '';
        trozos.push(punto > 0 ? actual.slice(0, punto + 1) : actual);
        actual = resto ? `${resto} ${palabra}` : palabra;
        if (bytes(actual) > limite) { trozos.push(resto); actual = palabra; }
      } else actual = junto;
    }
    if (actual) trozos.push(actual);
    return trozos.filter(Boolean);
  }

  async function conMyMemory(texto) {
    const lineas = [];
    for (const linea of texto.split('\n')) {
      const partes = [];
      for (const trozo of linea.trim() ? trocear(linea) : []) {
        const q = new URLSearchParams({ q: trozo, langpair: 'en|es' });
        const datos = await pedirJson(`${TRADUCTOR_MYMEMORY}?${q}`);
        const salida = datos.responseData?.translatedText;
        // al agotar el cupo diario devuelve un aviso en lugar de la traducción
        if (Number(datos.responseStatus) !== 200 || !salida || /^MYMEMORY WARNING/i.test(salida)) {
          throw new Error('MyMemory no pudo traducir');
        }
        partes.push(salida);
      }
      lineas.push(partes.join(' '));
    }
    return lineas.join('\n');
  }

  // nunca falla: si no se puede traducir devuelve el original en inglés
  async function traducirSinopsis(texto) {
    if (!texto) return '';
    for (const traductor of [conGoogle, conMyMemory]) {
      try { return await traductor(texto); }
      catch (err) { console.warn('[Traducción]', err.message); }
    }
    return texto;
  }

  // sugerencias del formulario
  async function buscarSugerencias(texto, tipoObra, { signal } = {}) {
    return pedirAniList(texto, tipoObra, consultaAniList(5, 'POPULARITY_DESC'), texto, signal);
  }

  // la coincidencia más cercana a un título concreto (carátulas de Animag IA); null si no hay
  async function buscarFicha(titulo, tipoObra) {
    const [ficha] = await pedirAniList(titulo, tipoObra, consultaAniList(1, 'SEARCH_MATCH'), titulo);
    return ficha || null;
  }

  /* ---- Ficha completa para guardar sin pasar por el formulario ---- */
  const MARCA_TEMPORADA = /(?:(?<!['’])\b(?:T|S)[-\s]?|\b(?:temporada|season)\s*)(\d{1,2})\b/i;
  const MARCA_EXTRA = /pel[ií]cula|movie|\bova\b|\bona\b|especial/i;

  const esTemporada = (titulos, n) => {
    const romano = ['', 'I', 'II', 'III', 'IV', 'V', 'VI'][n];
    const patron = new RegExp(`season ${n}\\b|\\b${n}(nd|rd|th) season| ${n}$${romano ? `| ${romano}\\b` : ''}`, 'i');
    return titulos.some((t) => patron.test(t));
  };

  // una sugerencia de AniList convertida en campos para guardar (sinopsis en español y portada importada)
  async function datosDeFicha(ficha, tipoObra) {
    const [sinopsis, portada] = await Promise.all([
      traducirSinopsis(ficha.sinopsis),
      ficha.portada ? importarPortada(ficha.portada) : '',
    ]);
    return sinVacios({
      creador: ficha.creador, estudio: ficha.estudio, genero: ficha.genero, sinopsis, portada,
      tipo: ficha.tipo, episodios: ficha.episodios, duracion: ficha.duracion, estado_emision: ficha.estado_emision,
      ...(tipoObra === 'manga' ? { anio_publicacion: ficha.anio, tomos: ficha.tomos } : {
        temporada_emision: ficha.estacion && ficha.anio ? `${ficha.estacion} ${ficha.anio}` : '',
        fecha_inicio_emision: ficha.fecha_inicio_emision, dia_emision: ficha.dia_emision,
      }),
    });
  }
  const sinVacios = (datos) => Object.fromEntries(Object.entries(datos).filter(([, v]) => v));

  /* ---- Qué sale en el calendario ----
     Un anime añadido como «Pendiente» desde Animag IA o la Biblioteca guarda el día de AniList, pero aún
     no está planificado. Se marca en el campo «temporada», que los animes no usan para nada más. */
  const SIN_PLANIFICAR = 'sin planificar';
  const enCalendario = (t) => Boolean(t.dia_emision) && !(t.progreso === 'Pendiente' && t.temporada === SIN_PLANIFICAR);

  /* Devuelve { datos, parcial } o null si AniList no responde o no encuentra nada.
     «parcial»: se pidió una temporada, película u OVA que no se ha podido identificar,
     así que solo se rellena lo común a toda la franquicia. */
  async function fichaCompleta(titulo, tipoObra, { entrada = '' } = {}) {
    try {
      const todo = `${titulo} ${entrada}`;
      const marca = MARCA_TEMPORADA.exec(todo);
      const numero = marca ? Number(marca[1]) : 0;
      // algo aparte de la serie: lo escrito en «opcional» o «(Película …)» en el título
      const extra = !marca && (Boolean(entrada) || (titulo.match(/\([^)]*\)/g) || []).some((x) => MARCA_EXTRA.test(x)));
      const base = titulo.replace(MARCA_TEMPORADA, ' ').replace(/\([^)]*\)/g, ' ').replace(/\s+/g, ' ').trim() || titulo;

      let ficha = numero > 1 ? await buscarFicha(`${base} season ${numero}`, tipoObra) : null;
      let parcial = extra;
      if (numero > 1 && !(ficha && esTemporada(ficha.titulos, numero))) parcial = true;
      if (!ficha || parcial) ficha = await buscarFicha(base, tipoObra);
      if (!ficha) return null;

      if (!parcial) return { datos: await datosDeFicha(ficha, tipoObra), parcial };
      const tipo = /pel[ií]cula|movie/i.test(todo) ? 'Película' : /\bova\b/i.test(todo) ? 'OVA' : /\bona\b/i.test(todo) ? 'ONA' : /especial|special/i.test(todo) ? 'Especial' : '';
      return { datos: sinVacios({ creador: ficha.creador, estudio: ficha.estudio, genero: ficha.genero, tipo }), parcial };
    } catch (err) {
      console.warn(`[AniList] ${titulo}: ${err.message}`);
      return null;
    }
  }

  /* Intenta copiar la portada a tu servidor (/uploads); si no se puede, se guarda el enlace. */
  async function importarPortada(url) {
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(8000) });
      if (!res.ok) return url;
      const blob = await res.blob();
      const ext = { 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/gif': 'gif' }[blob.type];
      if (!ext) return url;
      return await subirPortada(new File([blob], `portada.${ext}`, { type: blob.type }));
    } catch {
      return url;
    }
  }

  window.API = Object.freeze({
    CONSTANTES,
    buscarSugerencias,
    buscarFicha,
    traducirSinopsis,
    traducirGeneros,
    generosDe,
    claveGenero,
    anioDe,
    fichaCompleta,
    datosDeFicha,
    SIN_PLANIFICAR,
    enCalendario,
    importarPortada,
    capituloOficial,
    totalEpisodios,
    totalTomos,
    obtenerObras,
    obtenerObra,
    guardarObra,
    eliminarObra,
    reordenarObras,
    importarArchivo,
    estadoMal,
    urlAutorizacionMal,
    enviarCodigoMal,
    desconectarMal,
    sincronizarMal,
    estadoSincronizacionMal,
    comprobarEmision,
    guardarTemporada,
    eliminarTemporada,
    moverTemporada,
    subirPortada,
    obtenerNoticias,
    obtenerEstadisticas,
    olvidarCache: () => cacheObras.clear(),
    obtenerVitrinas,
    obtenerTitulosCompletados,
    consultarIA,
    exportarDatos,
    importarDatos,
    buscarMusica,
    sugerirTemas,
    temasOficiales,
    sugerirVideos,
    streamYoutube,
    validarTema,
    obtenerFavoritosMusica,
    marcarFavoritoMusica,
  });
})();