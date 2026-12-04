/* =====================================================================
   Animag · Capa de datos
   ---------------------------------------------------------------------
   ÚNICO archivo que toca el almacenamiento. Hoy usa localStorage; para
   pasar a FastAPI sustituye el cuerpo de cada función pública por el
   fetch indicado en su comentario. Las páginas no cambian.

   Modelo (pensado para 2 tablas en SQLite: obras 1─N temporadas)

   Obra      { id, tipo_obra:'anime'|'manga', nombre, progreso_base,
               creado_en, temporadas:[Temporada] }
   Temporada { id, nombre, creador, estudio, genero, tipo, temporada,
               episodios, duracion, estado_emision,
               temporada_emision:'Otoño 2026', dia_emision:'Lunes', anio_publicacion,
               episodios_vistos, fecha_inicio_emision:'AAAA-MM-DD' (solo anime),
               sinopsis, progreso, plataformas:[], atributos:{...0-100},
               personajes:[], openings:[], endings:[], momentos,
               portada, estrellas:0-5 }
   progreso_base: progreso de una obra que aún no tiene formularios.
   ===================================================================== */
(function () {
  'use strict';

  const CLAVE = 'animag_db_v1';

  const CONSTANTES = Object.freeze({
    PROGRESOS: ['Viendo', 'Pendiente', 'Completado', 'En pausa', 'Dropeado'],
    TIPOS: {
      anime: ['Anime', 'Película', 'OVA', 'ONA'],
      manga: ['Manga', 'Manhwa', 'Manhua', 'One-shot', 'Novela ligera'],
    },
    ESTADOS_EMISION: ['En emisión', 'Finalizado', 'Próximamente'],
    ESTACIONES: ['Invierno', 'Primavera', 'Verano', 'Otoño'],
    DIAS: ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'],
    ATRIBUTOS: ['Romántico', 'Divertido', 'Triste', 'Emocionante', 'Frustrante'],
    PLATAFORMAS_MANGA: ['Físico', 'MangaOni', 'ManhwaWeb', 'InManga', 'MangaDex', 'Novel Cool'],
    PLATAFORMAS: ['Anime id', 'Netflix', 'Prime Video', 'AnimeFLV', 'AnimeFlash', 'AnimeFenix', 'AnimeMew', 'JKAnime', 'MonosChinos'],
  });

  /* Lista inicial heredada de tu index.html (solo se usa si no había índice guardado) */
  const INDICE_INICIAL = [
    'Naruto','Nanatsu no Taizai','Neon Genesis Evangelion','Wonder Egg Priority','Tokyo revengers',
    'Kimetsu no yaiba','Ousama ranking','Mushoku Tensei','Hanako kun','Jujutsu kaisen',
    'Dr.stone','No game no life','Sword art online','Konosuba','Fire force',
    'Shingeky no kioyin','Nagatoro','Kobayashi-san Chi no Maid Dragon','Boku no Hero Academia','Sk8',
    'Yakusoku no Neverland','Haikyuu','Dailyng in the franxx','Black clover','Blend s',
    'Himouto! Umaru-chan','Koe no Katachi','Gakou gurashi','Assasination classrom','Hunter x hunter (1999)',
    'Isekai quartet','Noragami','Made in abyss','Shigatsu wa Kimi no Uso','Hello world',
    'Her blue sky','Jose, los tigres i los peces','Kotaro vive solo','Saga of Tanya the Evil','Anohana',
    'Amor de Gata','Mi vecino Totoro','El viaje de Chijiro','Tatoeba Last Dungeon','Vanitas no carte',
    'Bishounen tentedai','Hoshiai no Sora','Hogar a la deriva','One piece','Yofukashi no Uta',
    'Isekai Yakkyoku','Komi-san wa, Comyushou desu','Re:zero','Spy x Family','Castillo ambulante',
    'Penguin Highway','Pupa','Fairy Tail','Burbuja','Edens Zero',
    'Ponyo','Buddy Daddies','Soul Eater','Tensei Shitara Slime Datta Ken',
    'Oshi No Ko','Owari no Seraph','Bungou Stray Dogs','Promare','Haru en el Reino de los Gatos',
    'Bocchi the Rock','Dark Gathering','Zom 100: Zombie ni Naru made ni Shitai 100 no Koto','Mashle','Magi to Dali',
    'Fullmetal Alchemist: Brotherhood','Arifureta Shokugyou de Sekai Saikyou','Kusuriya no Hitorigoto','Tengoku Daimakyou','Saijaku Tamer wa Gomi Hiroi no Tabi wo Hajimemashita',
    'Isekai de Mofumofu Nadenade suru Tame ni Ganbattemasu','Sengoku Youko','Black Bullet','Tomodachi Game','Tensei Shitara Dainana Ouji Datta Node, Kimama ni Majutsu wo Kiwamemasu',
    'Boku Dake ga Inai Machi','Tokidoki Bosotto Russia-go de Dereru Tonari no Alya-san','Giji Harem','The Elusive Samurai','The Eminence in Shadow',
    'Akame ga Kill','Makeine','Plastic Memories','Tsukimichi','Bokuyaba',
    'Tsuma, Shougakusei ni Naru','Horimiya','Seishun Buta Yarou wa Bunny Girl Senpai no Yume wo Minai','Kanojo, Okarishimasu','Kawaii dake ja Nai Shikimori-san',
    'Dandadan','Munou na Nana','Kimisen','Zero no Tsukaima','Spice and Wolf','Another','Chuunibyou demo Koi ga Shitai!',
    'Inu x Boku SS','Shangri-la Frontier','Kamisama hajimeashita','Gimai Seikatsu','Trinity Seven',
    'Danjo no Yuujou wa Seiritsu suru? (Iya, Shinai!!)','Loop 7-kaime no Akuyaku Reijou wa','Yubisaki to Renren','Takopii no Genzai',
  ];

  /* ---------------- utilidades internas ---------------- */
  const nuevoId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  const copia = (x) => JSON.parse(JSON.stringify(x));
  const norm = (s) => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();

  function leerJSON(clave) {
    try { return JSON.parse(localStorage.getItem(clave) || 'null'); }
    catch { return null; }
  }

  function escribir(db) {
    try { localStorage.setItem(CLAVE, JSON.stringify(db)); }
    catch { throw new Error('No se pudo guardar: el almacenamiento del navegador está lleno o bloqueado. Prueba con portadas más ligeras.'); }
  }

  function leer() {
    const crudo = localStorage.getItem(CLAVE);
    let db;
    if (crudo !== null) db = JSON.parse(crudo); // si está corrupto, falla: mejor que sobrescribirlo
    else {
      db = migrar({
        animeIndex: leerJSON('animeIndex'), animes: leerJSON('animes'),
        mangaIndex: leerJSON('mangaIndex'), mangas: leerJSON('mangas'),
      });
      escribir(db); // las claves antiguas NO se borran
    }
    // animes en «Viendo» sin fecha de estreno (datos anteriores): se les pone la de hoy
    let cambiado = false;
    db.obras.forEach((o) => o.temporadas.forEach((t) => { cambiado = fecharSiEmpieza(o, t) || cambiado; }));
    if (cambiado) { try { escribir(db); } catch { /* se reintentará en el próximo guardado */ } }
    return db;
  }

  const hoyISO = (f = new Date()) => `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, '0')}-${String(f.getDate()).padStart(2, '0')}`;

  function fecharSiEmpieza(obra, t) {
    if (obra.tipo_obra !== 'anime' || t.progreso !== 'Viendo' || t.fecha_inicio_emision) return false;
    t.fecha_inicio_emision = hoyISO();
    return true;
  }

  /* Capítulo oficial que toca esta semana: 1 el día del estreno y +1 cada 7 días, sin pasar del total.
     null si no hay fecha, aún no se ha estrenado o es una película. */
  function capituloOficial(t, fecha = new Date()) {
    const dia = (iso) => { const [a, m, d] = String(iso || '').split('-').map(Number); return Date.UTC(a, m - 1, d) / 864e5; };
    const dias = dia(hoyISO(fecha)) - dia(t.fecha_inicio_emision);
    if (t.tipo === 'Película' || !(dias >= 0)) return null;
    const cap = Math.floor(dias / 7) + 1;
    const total = totalEpisodios(t);
    return total ? Math.min(cap, total) : cap;
  }

  /* Total de capítulos como número, o null si es «?» o texto libre */
  function totalEpisodios(t) {
    const txt = String(t.episodios ?? '').trim();
    return /^\d+$/.test(txt) && Number(txt) > 0 ? Number(txt) : null;
  }

  function crearObra(nombre, tipo_obra, progreso_base) {
    return { id: nuevoId(), tipo_obra, nombre, progreso_base, creado_en: new Date().toISOString(), temporadas: [] };
  }

  function temporadaVacia(datos) {
    return Object.assign({
      id: nuevoId(), nombre: '', creador: '', estudio: '', genero: '', tipo: '', temporada: '',
      episodios: '', duracion: '', estado_emision: '', temporada_emision: '', dia_emision: '',
      sinopsis: '', anio_publicacion: '', progreso: 'Pendiente', plataformas: [],
      atributos: Object.fromEntries(CONSTANTES.ATRIBUTOS.map((a) => [a, 0])),
      personajes: [], openings: [], endings: [], momentos: '', portada: '', estrellas: 0,
    }, datos);
  }

  /* ---------------- migración desde la versión anterior ---------------- */
  function migrar({ animeIndex, animes, mangaIndex, mangas }) {
    const db = { version: 1, obras: [] };
    const buscar = (nombre, tipo) => db.obras.find((o) => o.tipo_obra === tipo && norm(o.nombre) === norm(nombre));
    const asegurar = (nombre, tipo) => {
      let o = buscar(nombre, tipo);
      if (!o) { o = crearObra(nombre, tipo, 'Completado'); db.obras.push(o); } // venían de "vistos / leídos"
      return o;
    };

    (Array.isArray(animeIndex) ? animeIndex : INDICE_INICIAL).forEach((n) => n && asegurar(n, 'anime'));
    (Array.isArray(mangaIndex) ? mangaIndex : []).forEach((n) => n && asegurar(n, 'manga'));

    (Array.isArray(animes) ? animes : []).forEach((f) => {
      if (!f || typeof f !== 'object') return;
      const nombre = f.name || 'Sin título';
      const atributos = Object.fromEntries(CONSTANTES.ATRIBUTOS.map((a) => {
        const previo = (f.attributes || []).find((x) => x.name === a);
        return [a, previo ? Math.min(100, (Number(previo.value) || 0) * 20) : 0];
      }));
      asegurar(nombre, 'anime').temporadas.push(temporadaVacia({
        nombre, creador: f.creator || '', estudio: f.genre || '', genero: f.animeGenre || '',
        tipo: Array.isArray(f.type) ? f.type[0] || '' : f.type || '',
        temporada: f.season || '', episodios: f.episodes || '', duracion: f.duration || '',
        estado_emision: f.status === 'Pendiente' ? '' : f.status || '',
        progreso: f.status === 'Pendiente' ? 'Pendiente' : 'Completado',
        sinopsis: f.synopsis || '', plataformas: f.platforms || [], atributos,
        personajes: f.characters || [], openings: f.openings || [], endings: f.endings || [],
        momentos: f.moments || '', portada: f.image || '', estrellas: Number(f.estrellas) || 0,
      }));
    });

    (Array.isArray(mangas) ? mangas : []).forEach((m) => {
      if (!m || typeof m !== 'object') return; // por si solo hubiera nombres
      const nombre = m.nombre || 'Sin título';
      asegurar(nombre, 'manga').temporadas.push(temporadaVacia({
        nombre, creador: m.autor || '', tipo: 'Manga', episodios: m.capitulos || '', duracion: m.tomos || '',
        estado_emision: m.estado === 'En publicación' ? 'En emisión' : m.estado || '',
        progreso: 'Completado', sinopsis: m.sinopsis || '', portada: m.imagen || '', estrellas: Number(m.rating) || 0,
      }));
    });
    return db;
  }

  /* =====================  API PÚBLICA  ===================== */

  // GET /api/obras?tipo_obra=anime
  async function obtenerObras({ tipo_obra } = {}) {
    const { obras } = leer();
    return copia(tipo_obra ? obras.filter((o) => o.tipo_obra === tipo_obra) : obras);
  }

  // GET /api/obras/{id}
  async function obtenerObra(id) {
    const o = leer().obras.find((x) => x.id === id);
    return o ? copia(o) : null;
  }

  // POST /api/obras   |   PUT /api/obras/{id}
  async function guardarObra(obra) {
    const db = leer();
    const nombre = String(obra.nombre || '').trim();
    if (!nombre) throw new Error('La obra necesita un nombre.');
    const repetida = db.obras.find((o) => o.id !== obra.id && o.tipo_obra === obra.tipo_obra && norm(o.nombre) === norm(nombre));
    if (repetida) throw new Error(`«${nombre}» ya está en tu biblioteca.`);
    let destino = db.obras.find((o) => o.id === obra.id);
    if (destino) destino.nombre = nombre;
    else { destino = crearObra(nombre, obra.tipo_obra || 'anime', obra.progreso_base || 'Pendiente'); db.obras.push(destino); }
    escribir(db);
    return copia(destino);
  }

  // DELETE /api/obras/{id}
  async function eliminarObra(id) {
    const db = leer();
    db.obras = db.obras.filter((o) => o.id !== id);
    escribir(db);
  }

  // POST /api/obras/{obraId}/temporadas   |   PUT /api/temporadas/{id}
  async function guardarTemporada(obraId, datos) {
    const db = leer();
    const obra = db.obras.find((o) => o.id === obraId);
    if (!obra) throw new Error('La obra ya no existe.');
    const i = obra.temporadas.findIndex((t) => t.id === datos.id);
    const temp = i >= 0 ? Object.assign({}, obra.temporadas[i], datos) : temporadaVacia(Object.assign({}, datos, { id: nuevoId() }));
    const antes = i >= 0 ? obra.temporadas[i].progreso : null;
    fecharSiEmpieza(obra, temp);
    if (temp.progreso !== 'Completado') delete temp.completado_en;
    else if (antes !== 'Completado') temp.completado_en = new Date().toISOString();
    if (i >= 0) obra.temporadas[i] = temp; else obra.temporadas.push(temp);
    escribir(db);
    return copia(temp);
  }

  // DELETE /api/temporadas/{id}
  async function eliminarTemporada(obraId, temporadaId) {
    const db = leer();
    const obra = db.obras.find((o) => o.id === obraId);
    if (!obra) return;
    obra.temporadas = obra.temporadas.filter((t) => t.id !== temporadaId);
    escribir(db);
  }

  // PUT /api/temporadas/{id}/obra   body: { obra_id: destinoId }
  async function moverTemporada(origenId, temporadaId, destinoId) {
    const db = leer();
    const origen = db.obras.find((o) => o.id === origenId);
    const destino = db.obras.find((o) => o.id === destinoId);
    const i = origen ? origen.temporadas.findIndex((t) => t.id === temporadaId) : -1;
    if (i < 0 || !destino) throw new Error('No se pudo mover: la obra o el formulario ya no existen.');
    if (origen.tipo_obra !== destino.tipo_obra) throw new Error('Solo se puede mover entre obras del mismo tipo.');
    if (origen !== destino) {
      const [temp] = origen.temporadas.splice(i, 1);
      temp.nombre = temp.nombre || origen.nombre;
      destino.temporadas.push(temp);
      escribir(db);
    }
  }

  // POST /api/portadas  (multipart; en FastAPI necesita python-multipart)
  // Backend: const fd = new FormData(); fd.append('archivo', file);
  //          return (await (await fetch('/api/portadas',{method:'POST',body:fd})).json()).url;
  async function subirPortada(file) {
    const url = URL.createObjectURL(file);
    try {
      const img = await new Promise((ok, mal) => {
        const i = new Image();
        i.onload = () => ok(i);
        i.onerror = () => mal(new Error('No se pudo leer la imagen.'));
        i.src = url;
      });
      const escala = Math.min(1, 440 / img.width, 640 / img.height); // reducida para no llenar localStorage
      const c = document.createElement('canvas');
      c.width = Math.round(img.width * escala);
      c.height = Math.round(img.height * escala);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      return c.toDataURL('image/jpeg', 0.82);
    } finally { URL.revokeObjectURL(url); }
  }

  // GET /api/noticias   (datos SIMULADOS). Campos opcionales: imagen, url
  async function obtenerNoticias() {
    return [
      'Se anuncia nueva temporada de una serie de fantasía',
      'Una película de animación confirma fecha de estreno',
      'Popular manga entra en su arco final',
      'Desvelado el reparto de voces de un nuevo anime',
      'Lista la parrilla de la próxima temporada',
    ].map((titulo, i) => ({ id: i + 1, etiqueta: 'Ejemplo', titulo, resumen: '', imagen: '', url: '' }));
  }

  // GET /api/vitrinas   (máx. 10 por bloque; lo completado más reciente primero)
  async function obtenerVitrinas() {
    const todas = leer().obras.flatMap((o) => o.temporadas.map((t) => ({
      obra_id: o.id, temporada_id: t.id, tipo_obra: o.tipo_obra, progreso: t.progreso,
      titulo: t.nombre || o.nombre, portada: t.portada, completado_en: t.completado_en || '',
    }))).reverse(); // sin fecha: lo añadido después, primero
    const bloque = (tipo, progreso) => todas.filter((x) => x.tipo_obra === tipo && x.progreso === progreso);
    const recientes = (tipo) => bloque(tipo, 'Completado').sort((a, b) => b.completado_en.localeCompare(a.completado_en)).slice(0, 10);
    return {
      anime_viendo: bloque('anime', 'Viendo').slice(0, 10), anime_completados: recientes('anime'),
      manga_viendo: bloque('manga', 'Viendo').slice(0, 10), manga_completados: recientes('manga'),
    };
  }

  /* ---- Jikan (MyAnimeList, API pública). Límite: 3 peticiones/s y 60/min ---- */
  const cacheJikan = new Map();
  const ESTACION_MAL = { winter: 'Invierno', spring: 'Primavera', summer: 'Verano', fall: 'Otoño' };

  // GET https://api.jikan.moe/v4/{anime|manga}?q=...&limit=5   (o a través de tu backend)
  async function buscarSugerencias(texto, tipo_obra, { signal } = {}) {
    const ruta = tipo_obra === 'manga' ? 'manga' : 'anime';
    const url = `https://api.jikan.moe/v4/${ruta}?q=${encodeURIComponent(texto)}&limit=5&sfw=true`;
    if (cacheJikan.has(url)) return cacheJikan.get(url);
    const r = await fetch(url, { signal });
    if (!r.ok) throw new Error(`Jikan respondió ${r.status}`);
    const lista = ((await r.json()).data || []).map((x) => {
      const inicio = (ruta === 'anime' ? x.aired : x.published)?.from || '';
      const anio = (ruta === 'anime' && x.year) || Number(inicio.slice(0, 4)) || '';
      // películas y OVAs no traen temporada: se deduce del mes de estreno
      const estacion = ESTACION_MAL[x.season] || (inicio ? CONSTANTES.ESTACIONES[Math.floor((Number(inicio.slice(5, 7)) - 1) / 3)] : '');
      return {
        titulo: x.title || '', tipo: x.type || '', anio, estacion: ruta === 'anime' ? estacion || '' : '',
        episodios: (ruta === 'anime' ? x.episodes : x.chapters) || '',
        // en manga Jikan no da la editorial, solo la revista de publicación
        estudio: ((ruta === 'anime' ? x.studios : x.serializations) || []).map((s) => s.name).join(', '),
        genero: (x.genres || []).map((g) => g.name).join(', '),
        sinopsis: String(x.synopsis || '').replace(/\s*\[Written by MAL Rewrite\]\s*$/, ''),
        miniatura: x.images?.jpg?.small_image_url || x.images?.jpg?.image_url || '',
        portada: x.images?.jpg?.large_image_url || x.images?.jpg?.image_url || '',
      };
    });
    cacheJikan.set(url, lista);
    return lista;
  }

  /* Intenta copiar una portada externa para poder exportarla; si el servidor no deja, guarda el enlace.
     Con backend, descárgala allí. */
  async function importarPortada(url) {
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(6000) });
      if (!r.ok) return url;
      return await subirPortada(await r.blob());
    } catch { return url; }
  }

  // GET /api/estadisticas
  async function obtenerEstadisticas() {
    const { obras } = leer();
    const vacio = () => Object.fromEntries(CONSTANTES.PROGRESOS.map((p) => [p, 0]));
    const res = { anime: vacio(), manga: vacio(), sin_formulario: 0, obras: { anime: 0, manga: 0 } };
    obras.forEach((o) => {
      res.obras[o.tipo_obra]++;
      if (!o.temporadas.length) { res.sin_formulario++; res[o.tipo_obra][o.progreso_base]++; return; }
      o.temporadas.forEach((t) => { res[o.tipo_obra][t.progreso]++; });
    });
    return res;
  }

  // POST /api/ia   body: { mensaje, buscar_en:'pendientes'|'nuevos', formato:'ambos'|'anime'|'manga' }
  // Respuesta: { texto, tarjetas:[{ titulo, tipo_obra, detalle, portada, obra_id? }] }
  // Esto es un SIMULADOR por palabras clave; la IA real (Gemini) irá en el backend,
  // nunca pongas la clave de la API en el frontend.
  const CATALOGO = [
    ['Frieren: Beyond Journey’s End', 'anime', 'Fantasía · Aventura', 'Emocionante Triste'],
    ['Steins;Gate', 'anime', 'Ciencia ficción · Suspense', 'Emocionante Triste'],
    ['Mob Psycho 100', 'anime', 'Acción · Comedia', 'Divertido Emocionante'],
    ['Violet Evergarden', 'anime', 'Drama', 'Triste Romántico'],
    ['Odd Taxi', 'anime', 'Misterio', 'Emocionante'],
    ['Monster', 'manga', 'Suspense · Naoki Urasawa', 'Emocionante Frustrante'],
    ['Vagabond', 'manga', 'Histórico · Takehiko Inoue', 'Emocionante'],
    ['Yotsuba&!', 'manga', 'Comedia cotidiana', 'Divertido'],
    ['Oyasumi Punpun', 'manga', 'Drama psicológico', 'Triste Frustrante'],
    ['A Sign of Affection', 'manga', 'Romance', 'Romántico'],
  ];
  const CLAVES = {
    Romántico: ['romant', 'romance', 'amor'], Divertido: ['divert', 'comedia', 'risa', 'gracios'],
    Triste: ['triste', 'llorar', 'drama'], Emocionante: ['emocion', 'accion', 'aventura', 'pelea', 'suspense', 'misterio'],
    Frustrante: ['frustr'],
  };

  async function consultarIA({ mensaje, buscar_en = 'pendientes', formato = 'ambos' }) {
    await new Promise((r) => setTimeout(r, 450));
    const texto = norm(mensaje);
    const animos = Object.keys(CLAVES).filter((a) => CLAVES[a].some((k) => texto.includes(k)));
    const { obras } = leer();
    let candidatas;

    if (buscar_en === 'pendientes') {
      candidatas = [];
      obras.forEach((o) => {
        const pendientes = o.temporadas.filter((t) => t.progreso === 'Pendiente');
        if (!pendientes.length && !(o.temporadas.length === 0 && o.progreso_base === 'Pendiente')) return;
        const t = pendientes[0];
        candidatas.push({
          titulo: t?.nombre || o.nombre, tipo_obra: o.tipo_obra, portada: t?.portada || '', obra_id: o.id,
          detalle: [t?.tipo, t?.genero].filter(Boolean).join(' · ') || 'Sin formulario todavía',
          etiquetas: norm(`${t?.genero || ''} ${Object.keys(t?.atributos || {}).filter((a) => t.atributos[a] >= 50).join(' ')}`),
        });
      });
    } else {
      const tengo = new Set(obras.map((o) => norm(o.nombre)));
      candidatas = CATALOGO.filter(([n]) => !tengo.has(norm(n)))
        .map(([titulo, tipo_obra, detalle, tags]) => ({ titulo, tipo_obra, detalle, portada: '', etiquetas: norm(`${detalle} ${tags}`) }));
    }

    if (formato !== 'ambos') candidatas = candidatas.filter((c) => c.tipo_obra === formato);
    let filtradas = candidatas;
    if (animos.length) {
      filtradas = candidatas.filter((c) => animos.some((a) => c.etiquetas.includes(norm(a)) || CLAVES[a].some((k) => c.etiquetas.includes(k))));
    }
    const sinCoincidencia = animos.length > 0 && !filtradas.length;
    if (sinCoincidencia) filtradas = candidatas;
    const tarjetas = filtradas.sort(() => Math.random() - 0.5).slice(0, 3).map(({ etiquetas, ...c }) => c);

    let respuesta;
    if (!tarjetas.length) respuesta = buscar_en === 'pendientes' ? 'No tienes pendientes con ese formato. Prueba con «Nuevos».' : 'No me quedan obras nuevas de ejemplo con ese formato.';
    else if (sinCoincidencia) respuesta = 'No he encontrado nada con ese tono, pero quizá te interese:';
    else respuesta = buscar_en === 'pendientes' ? 'De tus pendientes, te propongo:' : 'Algunas obras que no tienes en tu biblioteca:';
    return { texto: respuesta, tarjetas };
  }

  // GET /api/exportar
  async function exportarDatos() { return copia(leer()); }

  // POST /api/importar   (REEMPLAZA todo)
  // Acepta copias nuevas y el calificador_animes.json antiguo ({indice, fichas}).
  async function importarDatos(data) {
    let db;
    if (data && data.version === 1 && Array.isArray(data.obras) &&
        data.obras.every((o) => o && o.id && o.nombre && ['anime', 'manga'].includes(o.tipo_obra) && Array.isArray(o.temporadas))) {
      db = data;
    } else if (data && Array.isArray(data.indice) && Array.isArray(data.fichas)) {
      // el formato antiguo no incluía mangas: se conservan los actuales
      db = migrar({ animeIndex: data.indice, animes: data.fichas });
      db.obras.push(...leer().obras.filter((o) => o.tipo_obra === 'manga'));
    } else throw new Error('El archivo no tiene un formato reconocido.');
    escribir(db);
  }

  // Solo para probar la interfaz. Elimínala cuando tengas backend.
  async function cargarEjemplos({ dia, temporada_emision }) {
    const db = leer();
    [['Ejemplo: Academia Estelar', 'anime', 'Viendo', dia, 'Comedia', { Divertido: 80 }],
     ['Ejemplo: Bosque de Niebla', 'anime', 'Viendo', dia, 'Aventura', { Emocionante: 70, Triste: 30 }],
     ['Ejemplo: Carta de Verano', 'anime', 'Pendiente', 'Viernes', 'Romance', { Romántico: 90 }],
     ['Ejemplo: El Último Tomo', 'manga', 'Viendo', '', 'Misterio', { Emocionante: 60 }],
    ].forEach(([nombre, tipo, progreso, d, genero, attrs]) => {
      if (db.obras.some((o) => o.nombre === nombre)) return;
      const o = crearObra(nombre, tipo, progreso);
      const t = temporadaVacia({ nombre, tipo: tipo === 'anime' ? 'Anime' : 'Manga', genero, progreso,
        dia_emision: d, temporada_emision: tipo === 'anime' ? temporada_emision : '', estado_emision: 'En emisión' });
      Object.assign(t.atributos, attrs);
      o.temporadas.push(t);
      db.obras.push(o);
    });
    escribir(db);
  }

  window.API = Object.freeze({
    CONSTANTES, capituloOficial, totalEpisodios, obtenerObras, obtenerObra, guardarObra, eliminarObra,
    guardarTemporada, eliminarTemporada, moverTemporada, subirPortada, obtenerNoticias,
    obtenerEstadisticas, obtenerVitrinas, buscarSugerencias, importarPortada, consultarIA, exportarDatos, importarDatos, cargarEjemplos,
  });
})();
