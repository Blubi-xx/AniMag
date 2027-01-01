(async function () {
  const { $, esc, etiquetaProgreso, insignia, portada, estrellas, aviso, confirmar, dialogo } = UI;
  const C = API.CONSTANTES;
  const params = new URLSearchParams(location.search);
  let obra = params.get('obra') && await API.obtenerObra(params.get('obra'));
  const caja = $('#contenido');
  if (!obra) { caja.innerHTML = '<div class="vacio">Obra no encontrada.</div>'; return; }

  const idTemp = params.get('temporada');
  let temp = obra.temporadas.find((t) => t.id === idTemp);
  if (idTemp && !temp) { caja.innerHTML = '<div class="vacio">Este formulario ya no existe.</div>'; return; }

  const esAnime = obra.tipo_obra === 'anime';
  const urlTemporadas = () => `temporadas.html?obra=${encodeURIComponent(obra.id)}`;
  const pintarVolver = () => { $('#volver').href = urlTemporadas(); $('#volver').textContent = `← ${obra.nombre}`; };
  pintarVolver();

  const hermanas = (await API.obtenerObras({ tipo_obra: obra.tipo_obra })).sort((a, b) => a.nombre.localeCompare(b.nombre, 'es'));
  const opcionesObra = () => hermanas.map((o) => `<option value="${esc(o.id)}" ${o.id === obra.id ? 'selected' : ''}>${esc(o.nombre)}</option>`).join('');
  const PLATAFORMAS = esAnime ? C.PLATAFORMAS : C.PLATAFORMAS_MANGA;
  const ETQ_REVISTO = esAnime ? 'Rewatch' : 'Reread';
  const etiquetaEstado = (e) => (!esAnime && e === 'En emisión' ? 'En publicación' : e);
  // fichas antiguas de manga que tenían el año en «temporada»
  const anioPublicacion = (d) => d.anio_publicacion || (/^\d{4}$/.test(d.temporada || '') ? d.temporada : '');

  /* Banderas en SVG propio: el emoji de bandera sale como letras («JP», «ES») en Windows */
  const SVG_BANDERAS = {
    jp: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3 2"><rect width="3" height="2" fill="#fff"/><circle cx="1.5" cy="1" r=".6" fill="#bc002d"/></svg>',
    es: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3 2"><rect width="3" height="2" fill="#aa151b"/><rect y=".5" width="3" height="1" fill="#f1bf00"/></svg>',
  };
  const bandera = (pais, nombre) => `<img class="bandera" src="data:image/svg+xml,${encodeURIComponent(SVG_BANDERAS[pais])}" alt="${esc(nombre)}" title="${esc(nombre)}" width="22" height="15">`;

  // Editorial de un manga: la original (Japón) y la de España; solo se muestra la que tenga texto
  function editorialesVista() {
    const filas = [['jp', 'Japón', temp.estudio], ['es', 'España', temp.editorial_espana]].filter(([, , v]) => v);
    return `<div class="field"><span class="etq">${T.estudio}</span>${filas.length
      ? `<div class="editoriales-vista">${filas.map(([p, n, v]) => `<p class="dato con-bandera">${bandera(p, n)}<span>${esc(v)}</span></p>`).join('')}</div>`
      : '<p class="dato">—</p>'}</div>`;
  }

  /* Contador en la vista de lectura, según el progreso. Sirve para episodios/capítulos y para tomos:
     campo = dónde se guarda lo visto; campoTotal = dónde se guarda el total */
  const TOTALES = { episodios_vistos: () => API.totalEpisodios(temp), tomos_leidos: () => API.totalTomos(temp) };
  function campoContador(etq, campo, campoTotal) {
    const total = TOTALES[campo]();
    const hechos = Math.max(0, Number(temp[campo]) || 0);
    const hechosTope = total ? Math.min(hechos, total) : hechos;
    const etiqueta = `<span class="etq">${etq}</span>`;
    // un re-visionado (anime «Completado» que se vuelve a ver) lleva el episodio actual como si estuviera «Viendo»
    if (temp.progreso === 'Viendo') { // también durante un Rewatch / Reread (ahí el progreso es «Viendo»)
      return `<div class="field">${etiqueta}<div class="contador">
        <input class="input" type="number" min="0" ${total ? `max="${total}"` : ''} step="1" value="${hechosTope}" data-campo="${campo}"
          aria-label="${etq} ${esAnime ? 'vistos' : 'leídos'}">
        <span>/ ${total ?? '?'}</span></div></div>`;
    }
    let texto;
    if (temp.progreso === 'En pausa' || temp.progreso === 'Dropeado') texto = `${hechosTope} / ${total ?? '?'}`;
    else if (temp.progreso === 'Completado') texto = total ? `${total} / ${total}` : String(hechos);
    else texto = total ? String(total) : (temp[campoTotal] || '?');
    return `<div class="field">${etiqueta}<p class="dato">${esc(texto)}</p></div>`;
  }
  const campoEpisodios = () => campoContador(T.episodios, 'episodios_vistos', 'episodios');
  const campoTomos = () => campoContador('Tomos', 'tomos_leidos', 'tomos');

  // los cambios de los contadores se guardan uno tras otro, sin pisarse
  let colaVistos = Promise.resolve();
  function guardarContador(e) {
    const input = e.currentTarget;
    const campo = input.dataset.campo;
    const total = TOTALES[campo]();
    let n = Math.floor(Number(input.value));
    if (!Number.isFinite(n) || n < 0) n = 0;
    if (total) n = Math.min(n, total);
    input.value = n;
    // llegar al total de capítulos o al de tomos completa la obra
    const completa = Boolean(total) && n >= total;
    colaVistos = colaVistos.then(async () => {
      try {
        const terminaRevision = completa && temp.reviendo; // llegar al final del re-visionado lo da por terminado (el contador de veces se conserva)
        temp = await API.guardarTemporada(obra.id, { id: temp.id, [campo]: n, ...(completa ? { progreso: 'Completado', ...(terminaRevision ? { reviendo: false } : {}) } : {}) });
        if (completa) { verFicha(); aviso(terminaRevision ? (esAnime ? 'Rewatch terminado.' : 'Reread terminado.') : '¡Completado!'); }
      } catch (err) { aviso(err.message, true); }
    });
  }

  /* Cambia el formulario a otra obra del índice */
  async function mover(destinoId) {
    const origen = obra;
    await API.moverTemporada(origen.id, temp.id, destinoId);
    obra = await API.obtenerObra(destinoId);
    temp = obra.temporadas.find((t) => t.id === temp.id);
    history.replaceState(null, '', `formulario.html?obra=${encodeURIComponent(obra.id)}&temporada=${encodeURIComponent(temp.id)}`);
    pintarVolver();
    const resto = await API.obtenerObra(origen.id);
    if (resto && !resto.temporadas.length && await confirmar(`«${resto.nombre}» se ha quedado sin formularios. ¿Eliminarla del índice?`)) {
      await API.eliminarObra(resto.id);
      hermanas.splice(hermanas.findIndex((o) => o.id === resto.id), 1);
    }
  }

  const T = {
    creador: esAnime ? 'Creador' : 'Autor', estudio: esAnime ? 'Estudio de animación' : 'Editorial',
    episodios: esAnime ? 'Episodios' : 'Capítulos',
    duracion: esAnime ? 'Duración' : 'Tomos',
  };
  const LISTAS_INFO = esAnime ? [['openings', 'Openings'], ['endings', 'Endings']] : []; // van bajo la sinopsis
  const TIPO_TEMA = { openings: 'OP', endings: 'ED' };
  const LISTAS_NOTA = [['personajes', 'Personajes favoritos']];
  const LISTAS = [...LISTAS_NOTA, ...LISTAS_INFO];

  /* ---------------- vista ---------------- */
  function verFicha() {
    const dato = (etq, v, clase = '') => `<div class="field ${clase}"><span class="etq">${etq}</span><p class="dato">${esc(v || '—')}</p></div>`;
    const nombre = temp.nombre || obra.nombre;
    const listaVista = ([k, etq]) => {
      const etiqueta = k === 'personajes' ? 'ul' : 'ol';
      // openings y endings abren la pista en AniMusic
      const tipoTema = TIPO_TEMA[k];
      const item = (x) => {
        if (!tipoTema) return `<li>${esc(x)}</li>`;
        const extra = temp.temas_extra?.[`${tipoTema}~${x}`] || {};
        const por = extra.artista ? ` by ${esc(extra.artista)}` : '';
        // con enlace verificado (sugerencia o URL manual) abre AniMusic; si no, es solo texto
        return extra.url || extra.verificado
          ? `<li><a class="tema-enlace" href="animusic.html?pista=${encodeURIComponent(`${temp.id}~${tipoTema}~${x}`)}" title="Escuchar en AniMusic">${esc(x)}</a>${por}</li>`
          : `<li>${esc(x)}${por}</li>`;
      };
      return `<div class="field"><span class="etq">${etq}</span>${temp[k]?.length
        ? `<${etiqueta} class="dato-lista">${temp[k].map(item).join('')}</${etiqueta}>` : '<p class="dato">—</p>'}</div>`;
    };
    caja.innerHTML = `
      <div class="obra-padre"><span>Obra: <strong>${esc(obra.nombre)}</strong></span><button class="btn ghost" id="cambiarObra">Cambiar</button></div>
      <div class="ficha">
        <div class="lateral">${portada(temp.portada, nombre)}<div>${estrellas(temp.estrellas)}</div></div>
        <div>
          <section class="panel">
            <h1>${esc(nombre)}</h1>
            <div class="campos">
              ${dato(T.creador, temp.creador)}${esAnime ? dato(T.estudio, temp.estudio) : editorialesVista()}
              ${dato('Género', temp.genero)}${dato('Tipo', temp.tipo)}
              ${campoEpisodios()}${esAnime ? dato(T.duracion, temp.duracion) : campoTomos()}
              ${dato('Estado', etiquetaEstado(temp.estado_emision))}
              ${esAnime ? dato('Temporada de emisión', temp.temporada_emision) + dato('Día de emisión', temp.dia_emision)
                + dato('Fecha de estreno', temp.fecha_inicio_emision?.split('-').reverse().join('/'))
                : dato('Año de publicación', anioPublicacion(temp))}
              ${dato('Sinopsis', temp.sinopsis, 'ancho')}
              ${LISTAS_INFO.map(listaVista).join('')}
            </div>
          </section>
          <section class="panel">
            <h2>Mi calificación</h2>
            <div class="campos">
              <div class="field"><span class="etq">Progreso</span>${temp.reviendo && temp.progreso === 'Viendo' ? `<span class="badge p-${ETQ_REVISTO.toLowerCase()}">${ETQ_REVISTO}</span>` : insignia(temp.progreso, obra.tipo_obra)}</div>
              ${dato('Plataforma', (temp.plataformas || []).join(', '))}
              <div class="ancho">${C.ATRIBUTOS.map((a) => {
                const v = Number(temp.atributos?.[a]) || 0;
                return `<div class="atributo"><span>${a}</span><div class="medidor"><span style="width:${v}%"></span></div><span>${v}%</span></div>`;
              }).join('')}</div>
              ${LISTAS_NOTA.map(listaVista).join('')}
              ${dato('Notas', temp.momentos, 'ancho')}
            </div>
          </section>
          <div class="acciones">
            <button class="btn editar" id="editar">Editar</button>
            <button class="btn danger" id="eliminar">Eliminar</button>
          </div>
        </div>
      </div>`;
    $('#editar').onclick = editarFicha;
    caja.querySelectorAll('.contador input').forEach((i) => { i.onchange = guardarContador; });
    $('#cambiarObra').onclick = async () => {
      const form = await dialogo(`<h2>Cambiar de obra</h2><div class="field"><label for="destino">Obra del índice</label>
        <select class="select" id="destino" name="destino">${opcionesObra()}</select></div>`, 'Mover');
      if (!form || form.elements.destino.value === obra.id) return;
      try { await mover(form.elements.destino.value); verFicha(); aviso(`Movido a «${obra.nombre}».`); }
      catch (err) { aviso(err.message, true); }
    };
    $('#eliminar').onclick = async () => {
      if (!await confirmar(`¿Eliminar el formulario «${nombre}»?`)) return;
      await API.eliminarTemporada(obra.id, temp.id);
      location.href = urlTemporadas();
    };
  }

  /* ---------------- edición ---------------- */
  function editarFicha() {
    const d = temp || { nombre: obra.nombre, progreso: obra.temporadas.length ? 'Pendiente' : obra.progreso_base };
    const listas = Object.fromEntries(LISTAS.map(([k]) => [k, [...(d[k] || [])]]));
    let imagen = d.portada || '';

    const texto = (campo, etq, clase = '') => `<div class="field ${clase}"><label for="${campo}">${etq}</label>
      <input class="input" id="${campo}" name="${campo}" value="${esc(d[campo])}"></div>`;
    const desplegable = (campo, etq, opciones, actual, vacio = true, extra = '') => {
      // conserva valores antiguos que no estén en la lista
      const todas = actual && !opciones.includes(actual) ? [...opciones, actual] : opciones;
      return `<div class="field${extra ? ' ancho' : ''}"><label for="${campo}">${etq}</label>${extra ? '<div class="fila-progreso">' : ''}<select class="select" id="${campo}" name="${campo}">
        ${vacio ? '<option value="">—</option>' : ''}
        ${todas.map((o) => `<option value="${esc(o)}" ${o === actual ? 'selected' : ''}>${esc(campo === 'progreso' ? etiquetaProgreso(o, obra.tipo_obra) : campo === 'estado_emision' ? etiquetaEstado(o) : o)}</option>`).join('')}
      </select>${extra}${extra ? '</div>' : ''}</div>`;
    };
    const [estacion, anio] = (d.temporada_emision || '').split(' ');
    const otras = (d.plataformas || []).filter((p) => !PLATAFORMAS.includes(p));

    const editorialesEdicion = () => `<div class="field"><span class="etq" id="et-editorial">${T.estudio}</span>
      <div class="editoriales" role="group" aria-labelledby="et-editorial">
        <label class="editorial">${bandera('jp', 'Editorial en Japón')}<input class="input" name="estudio" value="${esc(d.estudio)}" placeholder="Japón" aria-label="Editorial en Japón"></label>
        <label class="editorial">${bandera('es', 'Editorial en España')}<input class="input" name="editorial_espana" value="${esc(d.editorial_espana)}" placeholder="España" aria-label="Editorial en España"></label>
      </div></div>`;

    const ICONO_ENLACE = '<svg class="ico-enlace" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M10 14a4.5 4.5 0 006.4 0l3-3a4.5 4.5 0 00-6.4-6.4l-1 1M14 10a4.5 4.5 0 00-6.4 0l-3 3a4.5 4.5 0 006.4 6.4l1-1"/></svg>';
    const extras = { ...(d.temas_extra || {}) }; // «OP~título» → { url, artista }
    let sug = { openings: [], endings: [] };       // temas oficiales de AnimeThemes para el anime actual
    let sugDe = '';
    const elegidos = {};                           // lista → sugerencia oficial elegida (se recuerda hasta pulsar Enter)
    const nombreActual = () => ($('#nombre')?.value || '').trim() || obra.nombre;

    const listaEdicion = ([k, etq]) => (TIPO_TEMA[k] ? `<div class="field ancho"><label for="n-${k}">${etq}</label>
      <div class="con-sugerencias">
        <div class="fila-tema">
          <input class="input" id="n-${k}" data-lista="${k}" placeholder="Escribe y presiona Enter" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="dd-${k}" aria-autocomplete="list">
          <input class="input artista-tema" data-artista="${k}" placeholder="Artista o grupo" aria-label="Artista o grupo" autocomplete="off">
          <input class="input url-tema" data-url="${k}" type="url" placeholder="URL" aria-label="URL manual del ${etq === 'Openings' ? 'opening' : 'ending'}" autocomplete="off" hidden>
          <button type="button" class="btn-url" data-urlbtn="${k}" aria-expanded="false" aria-label="URL manual" title="URL manual (opcional)"><span class="url-mas" aria-hidden="true"></span>${ICONO_ENLACE}</button>
        </div>
        <div class="desplegable" id="dd-${k}" role="listbox" hidden></div>
      </div><div class="chips" id="c-${k}"></div></div>`
      : `<div class="field ancho"><label for="n-${k}">${etq}</label>
      <input class="input" id="n-${k}" data-lista="${k}" placeholder="Escribe y presiona Enter"><div class="chips" id="c-${k}"></div></div>`);

    caja.innerHTML = `
      <div class="obra-padre"><label for="obraDestino">Obra:</label><select class="select" id="obraDestino">${opcionesObra()}</select></div>
      <form class="ficha" id="form">
        <div class="lateral">
          <div id="vista"></div>
          <label class="btn ghost" for="fichero">Subir portada</label>
          <input type="file" id="fichero" accept="image/*" style="position:absolute;opacity:0;width:1px;height:1px">
          <button type="button" class="btn ghost" id="sinImagen">Quitar portada</button>
          <div id="vistaEstrellas"></div>
          <input class="input nota-estrellas" id="estrellas" name="estrellas" type="number" min="0" max="5" step="0.5"
            value="${Number(d.estrellas) || 0}" aria-label="Estrellas, de 0 a 5">
        </div>
        <div>
          <section class="panel">
            <h2>Info</h2>
            <div class="campos">
              <div class="field ancho con-sugerencias"><label for="nombre">Nombre</label>
                <input class="input" id="nombre" name="nombre" required value="${esc(d.nombre)}" autocomplete="off"
                  role="combobox" aria-expanded="false" aria-controls="sugerenciasNombre" aria-autocomplete="list">
                <div class="desplegable" id="sugerenciasNombre" role="listbox" hidden></div></div>
              ${texto('creador', T.creador)}${esAnime ? texto('estudio', T.estudio) : editorialesEdicion()}
              ${texto('genero', 'Género')}${desplegable('tipo', 'Tipo', C.TIPOS[obra.tipo_obra], d.tipo)}
              ${texto('episodios', T.episodios)}${esAnime ? texto('duracion', T.duracion) : texto('tomos', T.duracion)}
              ${desplegable('estado_emision', 'Estado', C.ESTADOS_EMISION, d.estado_emision)}
              ${esAnime ? `<div class="field"><label for="estacion">Temporada de emisión</label>
                <div style="display:flex;gap:8px">
                  <select class="select" id="estacion" name="estacion"><option value="">—</option>
                    ${C.ESTACIONES.map((e) => `<option ${e === estacion ? 'selected' : ''}>${e}</option>`).join('')}</select>
                  <input class="input" name="anio" type="number" min="1950" max="2100" placeholder="Año" aria-label="Año de emisión" value="${esc(anio)}">
                </div></div>
              ${desplegable('dia_emision', 'Día de emisión', C.DIAS, d.dia_emision)}
              <div class="field"><label for="fecha_inicio_emision">Fecha de estreno</label>
                <input class="input" id="fecha_inicio_emision" name="fecha_inicio_emision" type="date" value="${esc(d.fecha_inicio_emision)}"></div>`
              : `<div class="field"><label for="anio_publicacion">Año de publicación</label>
                <input class="input" id="anio_publicacion" name="anio_publicacion" type="number" min="1900" max="2100" value="${esc(anioPublicacion(d))}"></div>`}
              <div class="field"><label for="mal_id">MAL ID <span class="suave">(opcional)</span></label>
                <div style="display:flex;gap:8px;align-items:center">
                  <input class="input" id="mal_id" name="mal_id" type="number" min="1" step="1" inputmode="numeric" placeholder="p. ej. 52991" value="${esc(d.mal_id || '')}">
                  <a id="enlaceMal" class="btn ghost" target="_blank" rel="noopener noreferrer" ${d.mal_id ? '' : 'hidden'}
                    href="https://myanimelist.net/${esAnime ? 'anime' : 'manga'}/${esc(d.mal_id || '')}">Abrir en MAL ↗</a>
                </div></div>
              <div class="field ancho"><label for="sinopsis">Sinopsis</label><textarea class="textarea" id="sinopsis" name="sinopsis">${esc(d.sinopsis)}</textarea></div>
              ${LISTAS_INFO.map(listaEdicion).join('')}
            </div>
          </section>
          <section class="panel">
            <h2>Mi calificación</h2>
            <div class="campos">
              ${desplegable('progreso', 'Progreso', ['Completado', 'Viendo', 'Pendiente', 'En pausa', 'Dropeado'], d.progreso, false,
                `<label class="chip"><input type="checkbox" name="reviendo" ${d.reviendo ? 'checked' : ''}>${ETQ_REVISTO}</label>
                <input class="input num-revisto" type="number" name="veces_revisto" min="1" step="1" value="${d.reviendo ? Math.max(1, d.veces_revisto || 1) : ''}" ${d.reviendo ? '' : 'hidden'}
                  aria-label="Veces que lo has ${esAnime ? 'vuelto a ver' : 'vuelto a leer'}">`)}
              <div class="field ancho"><span class="etq">Plataformas</span><div class="chips">
                ${PLATAFORMAS.map((p) => `<label class="chip"><input type="checkbox" name="plataforma" value="${p}" ${d.plataformas?.includes(p) ? 'checked' : ''}>${p}</label>`).join('')}
                <input class="input otra-plataforma" name="otra" value="${esc(otras.join(', '))}" placeholder="Otra plataforma" aria-label="Otra plataforma">
              </div></div>
              <div class="ancho">${C.ATRIBUTOS.map((a, i) => {
                const v = Number(d.atributos?.[a]) || 0;
                return `<div class="atributo"><label for="a${i}">${a}</label><input type="range" id="a${i}" data-atributo="${a}" min="0" max="100" step="5" value="${v}"><output>${v}%</output></div>`;
              }).join('')}</div>
              ${LISTAS_NOTA.map(listaEdicion).join('')}
              <div class="field ancho"><label for="momentos">Notas</label><textarea class="textarea" id="momentos" name="momentos">${esc(d.momentos)}</textarea></div>
            </div>
          </section>
          <div class="acciones">
            <button class="btn primary" id="guardar">Guardar</button>
            <button type="button" class="btn ghost" id="cancelar">Cancelar</button>
          </div>
        </div>
      </form>`;

    const form = $('#form');
    // Rewatch / Reread: al marcarla el progreso pasa a «Viendo» y aparece el contador (veces guardadas + 1); solo «En pausa» la conserva; cualquier otro progreso la termina
    const casillaRev = form.elements.reviendo, numRev = form.elements.veces_revisto, selProgreso = form.elements.progreso;
    const vecesBase = () => Math.max(0, (temp?.veces_revisto || 0) - (temp?.reviendo ? 1 : 0)); // lo acumulado sin contar el re-visionado en curso
    casillaRev.addEventListener('change', () => {
      numRev.hidden = !casillaRev.checked;
      if (casillaRev.checked) { selProgreso.value = 'Viendo'; numRev.value = vecesBase() + 1; }
    });
    selProgreso.addEventListener('change', () => {
      if (!['Viendo', 'En pausa'].includes(selProgreso.value) && casillaRev.checked) { // solo Completado (u otro estado que no sea pausa) lo termina
        casillaRev.checked = false; numRev.hidden = true;
      }
    });
    const pintarImagen = () => { $('#vista').innerHTML = portada(imagen, $('#nombre').value || obra.nombre); $('#sinImagen').hidden = !imagen; };
    const pintarEstrellas = () => { $('#vistaEstrellas').innerHTML = estrellas($('#estrellas').value); };
    const pintarLista = (k) => {
      $(`#c-${k}`).innerHTML = listas[k].map((v, i) => {
        const info = (TIPO_TEMA[k] && extras[`${TIPO_TEMA[k]}~${v}`]) || {};
        const url = info.url;
        return `<span class="chip">${esc(v)}${info.artista ? ` by ${esc(info.artista)}` : ''}${url ? `<span class="chip-enlace" title="${esc(url)}">${ICONO_ENLACE}</span>` : ''}<button type="button" data-k="${k}" data-i="${i}" aria-label="Quitar ${esc(v)}">✕</button></span>`;
      }).join('');
    };
    const conmutarUrl = (k, abrir, enfocar = true) => {
      const campoUrl = form.querySelector(`[data-url="${k}"]`);
      const boton = form.querySelector(`[data-urlbtn="${k}"]`);
      if (!campoUrl) return;
      const abierto = abrir ?? campoUrl.hidden;
      campoUrl.hidden = !abierto;
      if (!abierto) campoUrl.value = ''; // cerrar descarta la URL
      boton.setAttribute('aria-expanded', String(abierto));
      boton.title = abierto ? 'Quitar la URL manual' : 'URL manual (opcional)';
      if (abierto && enfocar) campoUrl.focus();
    };
    const cargarSugerencias = async (nombre) => {
      if (!esAnime || !nombre) return sug;
      const clave = nombre.toLowerCase();
      if (clave === sugDe) return sug;
      sugDe = clave;
      try {
        const r = await API.sugerirTemas(nombre);
        sug = { openings: r.openings || [], endings: r.endings || [] };
      } catch { sugDe = ''; /* sin red: se escribe a mano */ }
      return sug;
    };
    // añade el tema a la lista (sin validar); devuelve false si ya estaba
    // verificado: el tema viene de una sugerencia (AnimeThemes / AnisongDB / YouTube) o tiene URL manual → aparece en AniMusic
    const agregar = (k, { titulo, artista = '', url = '', verificado = false }) => {
      const tipo = TIPO_TEMA[k];
      if (listas[k].some((x) => x.toLowerCase() === titulo.toLowerCase())) return false;
      listas[k].push(titulo);
      if (tipo && (url || artista || verificado)) extras[`${tipo}~${titulo}`] = { ...(url && { url }), ...(artista && { artista }), ...((url || verificado) && { verificado: true }) };
      pintarLista(k);
      return true;
    };
    const limpiarFila = (k) => {
      const campoArtista = form.querySelector(`[data-artista="${k}"]`);
      if (campoArtista) campoArtista.value = '';
      conmutarUrl(k, false);
    };
    // true si el tema quedó añadido (o no había nada que añadir); false si se rechazó
    const anadirALista = async (input, { enfocar = false } = {}) => {
      const k = input.dataset.lista;
      let v = input.value.trim();
      if (!v) return true;
      const tipo = TIPO_TEMA[k];
      const campoUrl = tipo ? form.querySelector(`[data-url="${k}"]`) : null;
      const campoArtista = tipo ? form.querySelector(`[data-artista="${k}"]`) : null;
      let url = campoUrl && !campoUrl.hidden ? campoUrl.value.trim() : '';
      let artista = campoArtista ? campoArtista.value.trim() : '';
      if (tipo && !artista) { // «HIBANA by MindaRyn» escrito de una vez se separa solo
        const m = v.match(/^(.+?)\s+by\s+(.+)$/i);
        if (m) { v = m[1].trim(); artista = m[2].trim(); }
      }
      if (url && !/^https?:\/\/\S+$/i.test(url)) { aviso('La URL debe empezar por http:// o https://', true); return false; }
      if (listas[k].some((x) => x.toLowerCase() === v.toLowerCase())) { input.value = ''; limpiarFila(k); return true; }
      artista ||= sug[k]?.find((s) => s.titulo.toLowerCase() === v.toLowerCase())?.artista || '';
      // ¿viene de una sugerencia oficial elegida (y no retocada)? Entonces su enlace queda verificado
      const oficial = tipo && elegidos[k] && elegidos[k].titulo.toLowerCase() === v.toLowerCase() ? elegidos[k] : null;
      const verificado = Boolean(url || oficial);
      if (oficial && !url) url = oficial.url || '';
      if (tipo && esAnime && !url) { // sin URL propia, se comprueba que el tema sea de este anime
        input.disabled = true;
        try {
          const r = await API.validarTema({ anime: nombreActual(), tema: v, tipo });
          if (r.estado === 'otro_anime') {
            aviso(`«${v}» pertenece a ${r.otros.map((o) => `«${o}»`).join(' / ')}, no a «${nombreActual()}». No se ha añadido.`, true);
            return false;
          }
          if (r.estado === 'ok') artista ||= r.artista || '';
        } catch { /* AnimeThemes no responde: se acepta lo escrito */ } finally {
          input.disabled = false;
          if (enfocar) input.focus();
        }
      }
      agregar(k, { titulo: v, artista, url, verificado });
      delete elegidos[k];
      input.value = '';
      limpiarFila(k);
      return true;
    };
    // desplegable con miniaturas al escribir un opening/ending (temas oficiales + vídeos de YouTube)
    const activarDesplegableTema = (k) => {
      const tipo = TIPO_TEMA[k];
      const campo = form.querySelector(`[data-lista="${k}"]`);
      const panel = $(`#dd-${k}`);
      let espera, peticion, items = [], marcada = -1;
      const cerrar = () => { clearTimeout(espera); peticion?.abort(); panel.hidden = true; marcada = -1; campo.setAttribute('aria-expanded', 'false'); };
      const pintar = (html) => { panel.innerHTML = html; panel.hidden = false; campo.setAttribute('aria-expanded', 'true'); };
      const fila = (s, i) => (s.fuente === 'at'
        ? `<button type="button" class="sugerencia" role="option" aria-selected="false" data-i="${i}" tabindex="-1"><span class="yt-mini nota" aria-hidden="true">♪</span><span><strong>${esc(s.titulo)}</strong><small>${esc(s.artista || 'Sin artista')} · AnimeThemes</small></span></button>`
        : `<button type="button" class="sugerencia" role="option" aria-selected="false" data-i="${i}" tabindex="-1"><img class="yt-mini" src="${esc(s.miniatura)}" alt="" loading="lazy"><span><strong>${esc(s.titulo_video || s.titulo)}</strong><small>${esc([s.canal, s.duracion].filter(Boolean).join(' · '))}</small></span></button>`);
      async function buscar(texto) {
        peticion = new AbortController();
        const { signal } = peticion;
        const q = texto.toLowerCase();
        const oficiales = (sug[k] || []).filter((s) => s.titulo.toLowerCase().includes(q)).slice(0, 3).map((s) => ({ ...s, fuente: 'at' }));
        items = [...oficiales];
        marcada = -1;
        pintar(`${items.map(fila).join('')}<p class="estado">Buscando en YouTube…</p>`);
        try {
          const r = await API.sugerirVideos({ q: texto, anime: nombreActual(), tipo }, { signal });
          if (signal.aborted) return;
          items = [...oficiales, ...(r.videos || []).map((v) => ({ ...v, fuente: 'yt' }))];
          marcada = -1;
          pintar(items.length ? items.map(fila).join('') : '<p class="estado">Sin sugerencias</p>');
        } catch {
          if (!signal.aborted) pintar(`${items.map(fila).join('')}<p class="estado">YouTube no responde ahora mismo</p>`);
        }
      }
      // la sugerencia solo rellena la fila: título y artista se pueden retocar antes de pulsar Enter
      function elegir(s) {
        cerrar();
        campo.value = s.titulo;
        form.querySelector(`[data-artista="${k}"]`).value = s.artista || '';
        const campoUrl = form.querySelector(`[data-url="${k}"]`);
        if (s.fuente === 'yt') { conmutarUrl(k, true, false); campoUrl.value = s.url; delete elegidos[k]; }
        else { conmutarUrl(k, false); elegidos[k] = { titulo: s.titulo, url: s.url || '' }; }
        campo.focus();
        campo.setSelectionRange(campo.value.length, campo.value.length);
      }
      campo.addEventListener('input', () => {
        clearTimeout(espera);
        peticion?.abort();
        const t = campo.value.trim();
        if (t.length < 2) return cerrar();
        espera = setTimeout(() => buscar(t), 350);
      });
      campo.addEventListener('keydown', (e) => {
        if (panel.hidden) return;
        const op = [...panel.querySelectorAll('.sugerencia')];
        if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && op.length) {
          e.preventDefault();
          marcada = (marcada + (e.key === 'ArrowDown' ? 1 : -1) + op.length) % op.length;
          op.forEach((o, i) => o.setAttribute('aria-selected', String(i === marcada)));
          op[marcada].scrollIntoView({ block: 'nearest' });
        } else if (e.key === 'Escape') { e.stopPropagation(); cerrar(); }
        else if (e.key === 'Enter' && marcada >= 0) { e.preventDefault(); e.stopPropagation(); elegir(items[marcada]); }
      });
      panel.addEventListener('mousedown', (e) => e.preventDefault()); // el campo no pierde el foco al pulsar
      panel.addEventListener('click', (e) => { const b = e.target.closest('.sugerencia'); if (b) elegir(items[Number(b.dataset.i)]); });
      campo.addEventListener('blur', () => setTimeout(cerrar, 150));
    };
    // al elegir un anime de AniList se rellenan sus openings y endings oficiales (solo si no hay nada escrito)
    const alElegirAnime = async (titulo) => {
      if (!esAnime || listas.openings.length || listas.endings.length) return;
      const r = await cargarSugerencias(titulo);
      if (!form.isConnected || listas.openings.length || listas.endings.length) return;
      let total = 0;
      Object.entries(TIPO_TEMA).forEach(([k, tipo]) => {
        (r[k] || []).forEach((s) => {
          if (agregar(k, { titulo: s.titulo, artista: s.artista, url: s.url || '', verificado: true })) total += 1;
        });
      });
      if (total) aviso(`Openings y endings añadidos desde AnimeThemes (${total}).`);
    };
    pintarImagen();
    pintarEstrellas();
    LISTAS.forEach(([k]) => pintarLista(k));

    activarSugerencias(form, (portadaNueva) => {
      if (imagen) return; // la portada elegida a mano no se toca
      imagen = portadaNueva;
      pintarImagen();
    }, () => Boolean(imagen), alElegirAnime);
    Object.keys(TIPO_TEMA).forEach((k) => { if (form.querySelector(`[data-lista="${k}"]`)) activarDesplegableTema(k); });
    form.addEventListener('focusin', (e) => { if (TIPO_TEMA[e.target.dataset?.lista]) cargarSugerencias(nombreActual()); });

    // si tocas el día a mano, ya cuenta como planificado
    $('#dia_emision')?.addEventListener('change', () => { delete form.dataset.diaAuto; });
    $('#estrellas').oninput = pintarEstrellas;
    $('#fichero').onchange = async (e) => {
      if (!e.target.files[0]) return;
      try { imagen = await API.subirPortada(e.target.files[0]); pintarImagen(); }
      catch (err) { aviso(err.message, true); }
    };
    $('#sinImagen').onclick = () => { imagen = ''; $('#fichero').value = ''; pintarImagen(); };
    form.addEventListener('input', (e) => { if (e.target.dataset.atributo) e.target.nextElementSibling.textContent = `${e.target.value}%`; });
    form.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' || e.target.tagName !== 'INPUT') return;
      e.preventDefault(); // Enter no debe guardar el formulario
      const lista = e.target.dataset.lista || e.target.dataset.url || e.target.dataset.artista;
      if (lista) anadirALista(form.querySelector(`[data-lista="${lista}"]`), { enfocar: true });
    });
    form.addEventListener('click', (e) => {
      const alternar = e.target.closest('[data-urlbtn]');
      if (alternar) return conmutarUrl(alternar.dataset.urlbtn);
      const { k, i } = e.target.dataset;
      if (k) {
        const [quitado] = listas[k].splice(Number(i), 1);
        if (TIPO_TEMA[k]) delete extras[`${TIPO_TEMA[k]}~${quitado}`];
        pintarLista(k);
      }
    });
    // el enlace a MyAnimeList sigue lo que se escribe en el campo
    $('#mal_id').oninput = (e) => {
      const id = Math.floor(Number(e.target.value));
      const enlace = $('#enlaceMal');
      enlace.hidden = !(id > 0);
      if (id > 0) enlace.href = `https://myanimelist.net/${esAnime ? 'anime' : 'manga'}/${id}`;
    };
    $('#cancelar').onclick = () => { if (temp) verFicha(); else location.href = urlTemporadas(); };

    form.onsubmit = async (e) => {
      e.preventDefault();
      // lo escrito sin pulsar Enter no se pierde; si un tema es de otro anime se cancela el guardado
      for (const campoLista of form.querySelectorAll('[data-lista]')) {
        if (!await anadirALista(campoLista)) return;
      }
      const f = new FormData(form);
      const v = (n) => String(f.get(n) || '').trim();
      if (esAnime && Boolean(v('estacion')) !== Boolean(v('anio'))) return aviso('Indica estación y año de emisión (o deja los dos vacíos).', true);
      const datos = {
        id: temp?.id, portada: imagen, estrellas: Number(v('estrellas')),
        ...(esAnime
          ? { temporada_emision: v('estacion') ? `${v('estacion')} ${v('anio')}` : '', dia_emision: v('dia_emision'), fecha_inicio_emision: v('fecha_inicio_emision') }
          : { anio_publicacion: v('anio_publicacion') }),
        plataformas: [...new Set([...f.getAll('plataforma'), ...v('otra').split(',').map((s) => s.trim()).filter(Boolean)])],
        atributos: Object.fromEntries([...form.querySelectorAll('[data-atributo]')].map((r) => [r.dataset.atributo, Number(r.value)])),
        ...listas,
        temas_extra: extras,
      };
      ['nombre', 'creador', 'estudio', 'genero', 'tipo', 'episodios', 'estado_emision', 'sinopsis', 'progreso', 'momentos']
        .forEach((n) => { datos[n] = v(n); });
      // 0 = borrar el vínculo (el servidor ignora los null); un ID válido evita que la sincronización duplique la entrada
      const malId = Math.floor(Number(v('mal_id')));
      if (v('mal_id') && !(malId > 0)) return aviso('MAL ID: escribe un número entero positivo o déjalo vacío.', true);
      datos.mal_id = v('mal_id') ? malId : 0;
      datos.reviendo = f.get('reviendo') === 'on';
      if (datos.reviendo) {
        if (datos.progreso !== 'En pausa') datos.progreso = 'Viendo'; // pausar un Rewatch / Reread no lo termina
        datos.veces_revisto = Math.max(1, Math.floor(Number(v('veces_revisto'))) || 1);
        // empieza de cero: un «Completado» que se vuelve a ver no arranca con todo ya visto
        if (!temp?.reviendo && temp?.progreso === 'Completado') { datos.episodios_vistos = 0; datos.tomos_leidos = 0; }
      } else {
        datos.veces_revisto = temp?.veces_revisto || 0; // el total histórico se conserva al terminar
        if (temp?.reviendo && datos.progreso === 'Completado') { // terminar el re-visionado desde la edición: queda todo visto
          const te = API.totalEpisodios(temp), tt = API.totalTomos(temp);
          if (te) datos.episodios_vistos = te;
          if (!esAnime && tt) datos.tomos_leidos = tt;
        }
      }
      if (esAnime) datos.duracion = v('duracion');
      else { datos.editorial_espana = v('editorial_espana'); datos.tomos = v('tomos'); }
      if (esAnime) {
        // un «Pendiente» con el día puesto por AniList no se planifica solo en el calendario
        if (datos.progreso === 'Pendiente' && form.dataset.diaAuto) datos.temporada = API.SIN_PLANIFICAR;
        else if (temp?.temporada === API.SIN_PLANIFICAR
          && (datos.progreso !== 'Pendiente' || datos.dia_emision !== temp.dia_emision)) datos.temporada = '';
      }
      $('#guardar').disabled = true;
      try {
        const destinoId = $('#obraDestino').value;
        if (!temp && destinoId !== obra.id) { // formulario nuevo: se crea directamente en la obra elegida
          obra = await API.obtenerObra(destinoId);
          pintarVolver();
        }
        temp = await API.guardarTemporada(obra.id, datos);
        history.replaceState(null, '', `formulario.html?obra=${encodeURIComponent(obra.id)}&temporada=${encodeURIComponent(temp.id)}`);
        if (destinoId !== obra.id) await mover(destinoId);
        verFicha();
        window.scrollTo(0, 0);
        aviso('Guardado.');
      } catch (err) { aviso(err.message, true); $('#guardar').disabled = false; }
    };
  }

  /* ---------------- autocompletado del nombre (AniList) ---------------- */
  function activarSugerencias(form, ponerPortada, hayPortada, alElegirAnime) {
    const campo = $('#nombre');
    const panel = $('#sugerenciasNombre');
    let espera, peticion, resultados = [], marcada = -1, enCurso = 0;

    const cerrar = () => {
      clearTimeout(espera);
      peticion?.abort();
      panel.hidden = true;
      campo.setAttribute('aria-expanded', 'false');
      marcada = -1;
    };
    const abrir = (html) => { panel.innerHTML = html; panel.hidden = false; campo.setAttribute('aria-expanded', 'true'); };

    async function buscar(texto) {
      peticion = new AbortController();
      const { signal } = peticion;
      abrir('<p class="estado">Buscando…</p>');
      try {
        const lista = await API.buscarSugerencias(texto, obra.tipo_obra, { signal });
        if (signal.aborted) return;
        resultados = lista;
        marcada = -1;
        abrir(lista.length ? lista.map((s, i) => `
          <button type="button" class="sugerencia" role="option" aria-selected="false" data-i="${i}" tabindex="-1">
            ${portada(s.miniatura, s.titulo, 'cover mini')}
            <span><strong>${esc(s.titulo)}</strong><small>${esc([s.tipo, s.anio, s.episodios && `${s.episodios} ${esAnime ? 'ep.' : 'cap.'}`].filter(Boolean).join(' · '))}</small></span>
          </button>`).join('') : '<p class="estado">Sin resultados</p>');
      } catch (err) {
        if (!signal.aborted) abrir('<p class="estado">AniList no responde ahora mismo</p>');
      }
    }

    async function elegir(s) {
      cerrar();
      // el nombre solo se completa si estaba a medias (así no se pierde un «T-2» tuyo)
      if (s.titulo.toLowerCase().startsWith(campo.value.trim().toLowerCase())) campo.value = s.titulo;
      const rellenar = (n, valor) => { const el = form.elements[n]; if (el && valor && ['', '?'].includes(el.value.trim())) el.value = valor; };
      if (s.dia_emision && form.elements.dia_emision?.value === '') form.dataset.diaAuto = '1';
      ['creador', 'estudio', 'genero', 'tipo', 'episodios', 'tomos', 'duracion', 'estado_emision',
        'fecha_inicio_emision', 'dia_emision'].forEach((n) => rellenar(n, s[n]));
      if (!esAnime) rellenar('anio_publicacion', s.anio);
      else if (!form.elements.estacion.value && !form.elements.anio.value && s.estacion && s.anio) {
        form.elements.estacion.value = s.estacion;
        form.elements.anio.value = s.anio;
      }

      alElegirAnime?.(s.titulo);
      const tareas = [];
      const sinopsis = form.elements.sinopsis;
      if (s.sinopsis && !sinopsis.value.trim()) {
        const anterior = sinopsis.placeholder;
        sinopsis.placeholder = 'Traduciendo…';
        tareas.push(API.traducirSinopsis(s.sinopsis).then((texto) => {
          sinopsis.placeholder = anterior;
          rellenar('sinopsis', texto); // no pisa lo que hayas escrito mientras tanto
        }));
      }
      if (s.portada && !hayPortada()) {
        tareas.push(API.importarPortada(s.portada).then((nueva) => { if (form.isConnected) ponerPortada(nueva); }));
      }
      if (!tareas.length) return;
      // esperar a la sinopsis y la portada antes de guardar
      enCurso += 1;
      $('#guardar').disabled = true;
      await Promise.allSettled(tareas);
      enCurso -= 1;
      if (!enCurso && form.isConnected) $('#guardar').disabled = false;
    }

    campo.addEventListener('input', () => {
      cerrar();
      const texto = campo.value.trim();
      if (texto.length >= 3) espera = setTimeout(() => buscar(texto), 450);
    });
    campo.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') return cerrar();
      const opciones = [...panel.querySelectorAll('.sugerencia')];
      if (panel.hidden || !opciones.length) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const paso = e.key === 'ArrowDown' ? 1 : -1;
        marcada = marcada < 0 && paso < 0 ? opciones.length - 1 : (marcada + paso + opciones.length) % opciones.length;
        opciones.forEach((o, i) => o.setAttribute('aria-selected', String(i === marcada)));
      } else if (e.key === 'Enter' && marcada >= 0) {
        e.preventDefault();
        elegir(resultados[marcada]);
      }
    });
    campo.addEventListener('blur', cerrar);
    panel.addEventListener('mousedown', (e) => e.preventDefault()); // que el campo no pierda el foco
    panel.addEventListener('click', (e) => {
      const boton = e.target.closest('.sugerencia');
      if (boton) elegir(resultados[Number(boton.dataset.i)]);
    });
  }

  if (temp) verFicha(); else editarFicha();
})();
