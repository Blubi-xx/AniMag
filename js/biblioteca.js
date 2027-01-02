(async function () {
  const { $, esc, etiquetaProgreso, insignia, portada, miniatura, aviso, dialogo, confirmar } = UI;
  const { PROGRESOS, GENEROS } = API.CONSTANTES;
  const ESTADOS = ['Viendo', 'Completado', 'Pendiente', 'En pausa', 'Dropeado'];
  const params = new URLSearchParams(location.search);
  const estado = {
    tipo: params.get('tipo') === 'manga' ? 'manga' : 'anime',
    texto: '', progreso: [...PROGRESOS, 'Rewatch'].includes(params.get('progreso')) ? params.get('progreso') : '', orden: 'cronologico', genero: '', anio: '', editando: false,
  };
  let obras = [];
  const desplegadas = new Set(); // obras con todas sus etiquetas de estado a la vista

  const actualizarUrl = () => history.replaceState(null, '',
    `?tipo=${estado.tipo}${estado.progreso ? `&progreso=${encodeURIComponent(estado.progreso)}` : ''}`);

  const filtro = (id, etiqueta, clave) => crearDesplegable($(id), {
    etiqueta,
    alCambiar: (v) => { estado[clave] = v; if (clave === 'progreso') actualizarUrl(); pintar(); },
  });
  const filtroGenero = filtro('#genero', 'Género', 'genero');
  const filtroAnio = filtro('#anio', 'Año', 'anio');
  const filtroEstado = filtro('#estado', 'Estado', 'progreso');
  filtroGenero.poner(GENEROS.map((g) => ({ valor: g, texto: g })));

  function pintarEstados() {
    // «Rewatch» (anime) / «Reread» (manga): entradas con la casilla activa y en «Viendo» (las pausadas no cuentan)
    const opciones = ['Viendo', 'Rewatch', 'Completado', 'Pendiente', 'En pausa', 'Dropeado'];
    filtroEstado.poner(opciones.map((p) => ({ valor: p, texto: p === 'Rewatch' ? (estado.tipo === 'manga' ? 'Reread' : 'Rewatch') : etiquetaProgreso(p, estado.tipo) })), estado.progreso);
  }

  // del año más alto guardado (o el actual si no hay ninguno) hasta 1940
  function pintarAnios() {
    const guardados = obras.flatMap((o) => o.temporadas.map(API.anioDe)).filter(Boolean);
    const ultimo = guardados.length ? Math.max(...guardados) : new Date().getFullYear();
    const anios = Array.from({ length: Math.max(1, ultimo - 1939) }, (_, i) => String(ultimo - i));
    estado.anio = filtroAnio.poner(anios.map((a) => ({ valor: a, texto: a })), estado.anio);
  }

  // género, año y estado deben cumplirse en la misma ficha
  function coincide(o) {
    if (!estado.genero && !estado.anio && !estado.progreso) return true;
    if (!o.temporadas.length) return !estado.genero && !estado.anio && o.progreso_base === estado.progreso;
    return o.temporadas.some((t) => (!estado.progreso || (estado.progreso === 'Rewatch' ? t.reviendo && t.progreso === 'Viendo' : t.progreso === estado.progreso))
      && (!estado.anio || String(API.anioDe(t)) === estado.anio)
      && (!estado.genero || API.generosDe(t).includes(API.claveGenero(estado.genero))));
  }

  // un anime / manga con Rewatch / Reread activo (y en «Viendo») muestra ese tag morado en lugar de «Viendo»; en pausa se ve «En pausa»
  const progresosDe = (o) => o.temporadas.length ? [...new Set(o.temporadas.map((t) => (t.reviendo && t.progreso === 'Viendo' ? 'Rewatch' : t.progreso)))] : [o.progreso_base];
  const badge = (p, tipo) => (p === 'Rewatch' ? `<span class="badge p-${tipo === 'manga' ? 'reread' : 'rewatch'}">${tipo === 'manga' ? 'Reread' : 'Rewatch'}</span>` : insignia(p, tipo));

  // un estado se ve siempre; el resto cuelga de un «N+» que los muestra u oculta
  function estadosHtml(o) {
    const todos = progresosDe(o);
    // sin estados extra, un hueco invisible reserva el sitio del «N+» para que todos los badges queden en columna
    if (todos.length === 1) return `<span class="estados" style="display:inline-flex;align-items:center;justify-content:flex-end;gap:6px;flex-wrap:wrap">${badge(todos[0], o.tipo_obra)}<span class="mas-estados" style="display:inline-block;flex:none;width:34px;text-align:center" aria-hidden="true"></span></span>`;
    const abierta = desplegadas.has(o.id);
    const visibles = abierta ? todos : todos.slice(0, 1);
    return `<span class="estados" style="display:inline-flex;align-items:center;justify-content:flex-end;gap:6px;flex-wrap:wrap">${visibles.map((p) => badge(p, o.tipo_obra)).join('')}
      <button type="button" class="mas-estados" style="display:inline-block;flex:none;width:34px;text-align:center" data-id="${esc(o.id)}" aria-expanded="${abierta}"
        aria-label="${abierta ? 'Ocultar' : 'Mostrar'} los demás estados">${abierta ? '−' : `${todos.length - 1}+`}</button></span>`;
  }

  function pintar() {
    document.querySelectorAll('#tipos button').forEach((b) => b.classList.toggle('activo', b.dataset.tipo === estado.tipo));
    const q = estado.texto.toLowerCase();
    const delTipo = obras.filter((o) => o.tipo_obra === estado.tipo);
    // el número refleja el orden cronológico y no cambia al filtrar
    const numeros = new Map(delTipo.map((o, i) => [o.id, i + 1]));
    const lista = delTipo.filter((o) => o.nombre.toLowerCase().includes(q) && coincide(o));
    if (estado.orden !== 'cronologico') lista.sort((a, b) => a.nombre.localeCompare(b.nombre, 'es') * (estado.orden === 'za' ? -1 : 1));
    // solo se reordena la lista completa en su orden personalizado (con filtros u otro orden, arrastrar no tendría un sitio claro)
    const sinFiltros = !q && !estado.genero && !estado.anio && !estado.progreso;
    const puedeOrdenar = estado.editando && sinFiltros && estado.orden === 'cronologico';
    const ayuda = $('#ayudaEdicion');
    ayuda.hidden = !estado.editando;
    ayuda.textContent = puedeOrdenar
      ? 'Modo edición: arrastra ⠿ para reordenar, pulsa un título para cambiarle el nombre o ✖ para eliminar.'
      : 'Modo edición: pulsa un título para cambiarle el nombre o ✖ para eliminar. Para reordenar, quita la búsqueda y los filtros y usa el orden «Cronológico».';
    $('#obras').classList.toggle('editando', estado.editando);

    $('#contador').textContent = `${lista.length} de ${delTipo.length} ${estado.tipo === 'anime' ? 'animes' : 'mangas'}`;
    UI.tramos($('#obras'), lista.length ? lista.map((o) => `
      <li data-id="${esc(o.id)}" ${puedeOrdenar ? 'draggable="true" class="arrastrable"' : ''}>
        ${puedeOrdenar ? '<span class="asa" aria-hidden="true" title="Arrastra para reordenar">⠿</span>' : ''}
        <a class="fila" draggable="false" href="temporadas.html?obra=${encodeURIComponent(o.id)}">
          <span class="num">${numeros.get(o.id)}</span>
          ${portada(miniatura(o), o.nombre, 'cover mini').replace('<img', '<img draggable="false"')}
          <span class="titulo">${esc(o.nombre)}<small>${o.temporadas.length ? `${o.temporadas.length} entrada(s)` : 'Sin entradas'}</small></span>
          ${estadosHtml(o)}
        </a>
        ${estado.editando ? `<button class="quitar" data-id="${esc(o.id)}" aria-label="Eliminar ${esc(o.nombre)}">✖</button>` : ''}
      </li>`) : ['<li><span class="vacio">No hay obras que coincidan.</span></li>'], estado.editando ? Math.max(lista.length, 1) : 60);
  }

  async function recargar() { obras = await API.obtenerObras(); pintarAnios(); pintar(); }

  $('#tipos').onclick = (e) => {
    if (!e.target.dataset.tipo) return;
    estado.tipo = e.target.dataset.tipo;
    actualizarUrl();
    pintarEstados();
    pintar();
  };
  $('#buscar').oninput = (e) => { estado.texto = e.target.value; pintar(); };
  $('#orden').onchange = (e) => { estado.orden = e.target.value; pintar(); };

  $('#modoEditar').onclick = (e) => {
    estado.editando = !estado.editando;
    e.currentTarget.textContent = estado.editando ? 'Terminar edición' : 'Editar';
    pintar();
  };

  $('#obras').onclick = async (e) => {
    const mas = e.target.closest('button.mas-estados');
    if (mas) { // no abre la obra
      e.preventDefault();
      e.stopPropagation();
      const id = mas.dataset.id;
      if (!desplegadas.delete(id)) desplegadas.add(id);
      pintar();
      $(`.mas-estados[data-id="${CSS.escape(id)}"]`)?.focus();
      return;
    }
    if (estado.editando && e.target.closest('a.fila')) { // en modo edición la fila no abre la ficha; el título renombra
      e.preventDefault();
      const idFila = e.target.closest('li')?.dataset.id;
      if (e.target.closest('.titulo') && idFila) await renombrar(obras.find((x) => x.id === idFila));
      return;
    }
    const id = e.target.closest('.quitar')?.dataset.id;
    if (!id) return;
    const o = obras.find((x) => x.id === id);
    if (!await confirmar(`¿Eliminar «${o.nombre}» y sus ${o.temporadas.length} entrada(s)?`)) return;
    await API.eliminarObra(id);
    await recargar();
  };

  // el mismo modal sirve para añadir y para cambiar el nombre (sin selector de progreso)
  const modalObra = ({ titulo, nombre = '', conProgreso, boton }) => dialogo(`
      <h2>${esc(titulo)}</h2>
      <div class="field"><label for="n">Nombre</label><input class="input" id="n" name="nombre" value="${esc(nombre)}" required autofocus></div>
      ${conProgreso ? `<div class="field"><label for="p">Progreso</label><select class="select" id="p" name="progreso">
        ${PROGRESOS.map((p) => `<option value="${p}" ${p === 'Pendiente' ? 'selected' : ''}>${etiquetaProgreso(p, estado.tipo)}</option>`).join('')}</select></div>` : ''}`, boton);

  $('#anadir').onclick = async () => {
    const f = await modalObra({ titulo: `Añadir ${estado.tipo === 'anime' ? 'anime' : 'manga'}`, conProgreso: true, boton: 'Añadir' });
    if (!f) return;
    try {
      await API.guardarObra({ tipo_obra: estado.tipo, nombre: f.elements.nombre.value, progreso_base: f.elements.progreso.value });
      await recargar();
      aviso('Obra añadida.');
    } catch (err) { aviso(err.message, true); }
  };

  async function renombrar(o) {
    if (!o) return;
    const f = await modalObra({ titulo: 'Cambiar nombre', nombre: o.nombre, conProgreso: false, boton: 'Guardar' });
    if (!f) return;
    const nombre = f.elements.nombre.value.trim();
    if (!nombre || nombre === o.nombre) return;
    try {
      await API.guardarObra({ id: o.id, tipo_obra: o.tipo_obra, nombre, progreso_base: o.progreso_base });
      o.nombre = nombre; // al instante, sin esperar a recargar
      pintar();
      recargar().catch(() => {});
      aviso('Nombre cambiado.');
    } catch (err) { aviso(err.message, true); }
  }

  /* ---- arrastrar y soltar para reordenar (solo en modo edición) ---- */
  const lista = $('#obras');
  let arrastrada = null;
  const quitarMarcas = () => lista.querySelectorAll('.soltar-antes, .soltar-despues').forEach((x) => x.classList.remove('soltar-antes', 'soltar-despues'));
  lista.addEventListener('dragstart', (e) => {
    const li = e.target.closest?.('li.arrastrable');
    if (!li) return;
    arrastrada = li.dataset.id;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', arrastrada); // Firefox lo exige
    setTimeout(() => li.classList.add('arrastrando'), 0);
  });
  lista.addEventListener('dragover', (e) => {
    if (!arrastrada) return;
    e.preventDefault();
    // desplazamiento automático al acercarse a los bordes de la lista
    const r = lista.getBoundingClientRect();
    if (e.clientY < r.top + 40) lista.scrollTop -= 14;
    else if (e.clientY > r.bottom - 40) lista.scrollTop += 14;
    const li = e.target.closest('li.arrastrable');
    quitarMarcas();
    if (!li || li.dataset.id === arrastrada) return;
    const caja = li.getBoundingClientRect();
    li.classList.add(e.clientY < caja.top + caja.height / 2 ? 'soltar-antes' : 'soltar-despues');
  });
  lista.addEventListener('dragend', () => { arrastrada = null; quitarMarcas(); lista.querySelector('.arrastrando')?.classList.remove('arrastrando'); });
  lista.addEventListener('drop', async (e) => {
    const li = e.target.closest('li.arrastrable');
    if (!arrastrada || !li) return;
    e.preventDefault();
    const antes = li.classList.contains('soltar-antes');
    const origen = arrastrada, destino = li.dataset.id;
    arrastrada = null;
    quitarMarcas();
    if (origen === destino) return;
    const tipo = estado.tipo;
    const delTipo = obras.filter((o) => o.tipo_obra === tipo);
    const mover = delTipo.find((o) => o.id === origen);
    const resto = delTipo.filter((o) => o.id !== origen);
    const pos = resto.findIndex((o) => o.id === destino) + (antes ? 0 : 1);
    resto.splice(pos, 0, mover);
    const respaldo = obras;
    obras = [...obras.filter((o) => o.tipo_obra !== tipo), ...resto]; // al instante
    pintar();
    try { await API.reordenarObras(tipo, resto.map((o) => o.id)); }
    catch (err) { obras = respaldo; pintar(); aviso('No se pudo guardar el orden: ' + err.message, true); }
  });

  $('#exportar').onclick = () => {
    // descarga directa en streaming: el navegador la guarda según llega, sin armar 70 MB en memoria
    const a = Object.assign(document.createElement('a'), { href: '/api/exportar/descarga', download: 'animag_copia.json' });
    document.body.appendChild(a);
    a.click();
    a.remove();
    aviso('Descargando la copia con las portadas incluidas…');
  };
  $('#apagarServidor').onclick = async (e) => {
    const boton = e.currentTarget;
    if (!await confirmar('¿Apagar el servidor ahora? Tendrás que despertarlo con Wake-on-LAN para volver a entrar.', 'Apagar')) return;
    boton.disabled = true;
    try {
      const res = await fetch('/api/apagar', { method: 'POST' });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Error ${res.status}`);
      aviso('Apagando el servidor… Se desconectará en unos segundos.');
    } catch (err) {
      boton.disabled = false;
      aviso('No se pudo apagar: ' + err.message, true);
    }
  };
  $('#importar').onclick = () => $('#archivo').click();
  $('#archivo').onchange = async (e) => {
    const archivo = e.target.files[0];
    e.target.value = '';
    if (!archivo || !await confirmar('Importar sustituirá tus datos actuales. ¿Continuar?', 'Importar')) return;
    try {
      aviso(`Subiendo la copia (${(archivo.size / 1048576).toFixed(1)} MB)…`);
      await API.importarArchivo(archivo);
      await recargar();
      aviso('Importación completada (portadas restauradas).');
    } catch (err) { aviso('No se pudo importar: ' + err.message, true); }
  };

  /* ---- sincronización con MyAnimeList ---- */
  $('#sincMal').onclick = async () => {
    const d = document.createElement('dialog');
    d.className = 'modal';
    document.body.appendChild(d);
    d.addEventListener('close', () => { parar = true; d.remove(); });
    let parar = false;
    const cuerpo = (html, botones) => {
      d.innerHTML = `<form method="dialog"><h2>Sincronizar con MyAnimeList</h2>${html}<div class="acciones fin">${botones}</div></form>`;
    };
    const cerrar = '<button class="btn ghost" value="no" formnovalidate>Cerrar</button>';
    const pie = '<p class="suave">Solo se comparten el estado y el progreso. Tus puntuaciones, notas, porcentajes y personajes favoritos no salen de AniMag.</p>';
    const resumen = (r) => {
      cuerpo(`<div class="mal-resumen">
        <div><span>Actualizados en MAL</span><b>${r.actualizados_mal}</b></div>
        <div><span>Actualizados en AniMag</span><b>${r.actualizados_animag}</b></div>
        <div><span>Nuevos importados</span><b>${r.nuevos}</b></div></div>
        ${r.errores ? `<p class="suave">${r.errores} entrada(s) dieron error (ver la consola del servidor).</p>` : ''}
        ${(r.no_encontrados || []).length ? `<p class="suave">Sin ficha en MAL (no se reintentarán durante 30 días): ${esc(r.no_encontrados.slice(0, 6).join(', '))}${r.no_encontrados.length > 6 ? ` y ${r.no_encontrados.length - 6} más` : ''}. Corrige su MAL ID en la ficha o bórralo.</p>` : ''}
        ${r.completando ? `<p class="suave">Completando en segundo plano la ficha, la portada y los OPs/EDs de ${r.completando} entrada(s) nueva(s): aparecerán en unos minutos.</p>` : ''}
        ${(r.finalizados || []).length ? `<p class="suave">Pasaron a finalizado: ${esc(r.finalizados.join(', '))}.</p>` : ''}`, cerrar);
      recargar().catch(() => {});
    };
    const esperar = async () => {
      // el sondeo para cuando se cierra la ventana o se sale de la página (aunque el <dialog> se quite sin evento «close») y se pausa con la pestaña oculta
      while (!parar && d.isConnected) {
        if (document.hidden) { await UI.esperarVisible(); continue; }
        let e;
        try { e = await API.estadoSincronizacionMal(); } catch { await new Promise((r) => setTimeout(r, 2500)); continue; }
        if (e.estado === 'terminado') return resumen(e.resultado);
        if (e.estado === 'error') return pantallaInicial(e.error);
        const m = d.querySelector('.mal-estado');
        if (m) m.textContent = e.mensaje || 'Trabajando…';
        await new Promise((r) => setTimeout(r, 1200));
      }
    };
    const lanzar = async (tipo) => {
      cuerpo('<p class="mal-estado" role="status">Empezando…</p><p class="suave">Puede tardar unos minutos con muchas entradas. Puedes cerrar esto: sigue en segundo plano.</p>', cerrar);
      try { await API.sincronizarMal(tipo); } catch (err) { return pantallaInicial(err.message); }
      esperar();
    };
    async function pantallaInicial(error = '') {
      let m;
      try { m = await API.estadoMal(); } catch (err) { m = { error: err.message }; }
      const err = error || m.error;
      const avisoError = err ? `<p class="suave" style="color:#f87171">${esc(err)}</p>` : '';
      if (!m.configurado) {
        cuerpo(`${avisoError}<p>Falta configurar MyAnimeList: crea una app en myanimelist.net/apiconfig y pon <code>MAL_CLIENT_ID</code> (y <code>MAL_REDIRECT_URI</code>: <code>${esc(m.redirect_uri || '')}</code>) en <code>backend/.env</code>. Después reinicia el servidor.</p>`, cerrar);
        return;
      }
      if (!m.conectado) {
        cuerpo(`${avisoError}<p>Aún no has vinculado tu cuenta de MyAnimeList.</p>
          <div class="field"><label for="codigoMal">Si MAL no te devuelve aquí, pega el código (<code>code=…</code> de la URL)</label>
            <input class="input" id="codigoMal" autocomplete="off" placeholder="Código de autorización"></div>${pie}`,
          `${cerrar}<button class="btn ghost" type="button" id="usarCodigo">Usar código</button><button class="btn azul" type="button" id="conectarMal">Conectar cuenta MAL</button>`);
        d.querySelector('#conectarMal').onclick = async () => {
          try { location.href = (await API.urlAutorizacionMal()).url; } catch (er) { aviso(er.message, true); }
        };
        d.querySelector('#usarCodigo').onclick = async () => {
          const code = d.querySelector('#codigoMal').value.trim();
          if (!code) return;
          try { await API.enviarCodigoMal(code); aviso('Cuenta de MAL conectada.'); pantallaInicial(); } catch (er) { pantallaInicial(er.message); }
        };
        return;
      }
      const ult = m.ultima_sync?.fecha ? `<p class="suave">Última sincronización: ${esc(new Date(m.ultima_sync.fecha + 'Z').toLocaleString('es-ES'))}</p>` : '';
      cuerpo(`${avisoError}<p>Cuenta conectada${m.usuario ? `: <b>${esc(m.usuario)}</b>` : ''}. ¿Qué quieres sincronizar?</p>
        <div class="mal-opciones">${[['anime', 'Anime'], ['manga', 'Manga'], ['ambos', 'Ambos']].map(([v, t]) =>
          `<label><input type="radio" name="tipoMal" value="${v}" ${v === estado.tipo ? 'checked' : ''}><span>${t}</span></label>`).join('')}</div>${ult}${pie}`,
        `${cerrar}<button class="btn ghost" type="button" id="desconectarMal">Desconectar</button><button class="btn azul" type="button" id="empezarMal">Sincronizar</button>`);
      d.querySelector('#empezarMal').onclick = () => lanzar(d.querySelector('input[name="tipoMal"]:checked').value);
      d.querySelector('#desconectarMal').onclick = async () => { await API.desconectarMal().catch(() => {}); pantallaInicial(); };
    }
    d.showModal();
    try { // si ya hay una sincronización en marcha, se engancha a ella
      const e = await API.estadoSincronizacionMal();
      if (e.estado === 'ejecutando') { cuerpo('<p class="mal-estado" role="status">Sincronizando…</p>', cerrar); return esperar(); }
    } catch {}
    pantallaInicial();
  };

  // al volver de MyAnimeList tras vincular la cuenta
  const resultadoMal = params.get('mal');
  if (resultadoMal) {
    aviso(resultadoMal === 'conectado' ? 'Cuenta de MyAnimeList conectada. Ya puedes sincronizar.' : 'No se pudo conectar con MyAnimeList.', resultadoMal !== 'conectado');
    actualizarUrl();
  }

  pintarEstados();
  await recargar();

  // animes «En emisión» que ya han terminado (el servidor lo comprueba como mucho cada 12 h)
  API.comprobarEmision().then(async ({ cambios }) => {
    if (!cambios?.length) return;
    await recargar();
    const nombres = cambios.map((c) => c.nombre + (c.completado ? ' (completado)' : ''));
    setTimeout(() => aviso(`Han terminado de emitirse: ${nombres.slice(0, 5).join(', ')}${nombres.length > 5 ? ` y ${nombres.length - 5} más` : ''}.`), resultadoMal ? 4800 : 0);
  }).catch(() => {});
})();
