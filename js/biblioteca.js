(async function () {
  const { $, esc, etiquetaProgreso, insignia, portada, miniatura, aviso, dialogo, confirmar } = UI;
  const { PROGRESOS, GENEROS } = API.CONSTANTES;
  const ESTADOS = ['Viendo', 'Completado', 'Pendiente', 'En pausa', 'Dropeado'];
  const params = new URLSearchParams(location.search);
  const estado = {
    tipo: params.get('tipo') === 'manga' ? 'manga' : 'anime',
    texto: '', progreso: PROGRESOS.includes(params.get('progreso')) ? params.get('progreso') : '', orden: 'cronologico', genero: '', anio: '', eliminando: false,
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
    filtroEstado.poner(ESTADOS.map((p) => ({ valor: p, texto: etiquetaProgreso(p, estado.tipo) })), estado.progreso);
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
    return o.temporadas.some((t) => (!estado.progreso || t.progreso === estado.progreso)
      && (!estado.anio || String(API.anioDe(t)) === estado.anio)
      && (!estado.genero || API.generosDe(t).includes(API.claveGenero(estado.genero))));
  }

  const progresosDe = (o) => o.temporadas.length ? [...new Set(o.temporadas.map((t) => t.progreso))] : [o.progreso_base];

  // un estado se ve siempre; el resto cuelga de un «N+» que los muestra u oculta
  function estadosHtml(o) {
    const todos = progresosDe(o);
    // sin estados extra, un hueco invisible reserva el sitio del «N+» para que todos los badges queden en columna
    if (todos.length === 1) return `<span class="estados" style="display:inline-flex;align-items:center;justify-content:flex-end;gap:6px;flex-wrap:wrap">${insignia(todos[0], o.tipo_obra)}<span class="mas-estados" style="display:inline-block;flex:none;width:34px;text-align:center" aria-hidden="true"></span></span>`;
    const abierta = desplegadas.has(o.id);
    const visibles = abierta ? todos : todos.slice(0, 1);
    return `<span class="estados" style="display:inline-flex;align-items:center;justify-content:flex-end;gap:6px;flex-wrap:wrap">${visibles.map((p) => insignia(p, o.tipo_obra)).join('')}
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

    $('#contador').textContent = `${lista.length} de ${delTipo.length} ${estado.tipo === 'anime' ? 'animes' : 'mangas'}`;
    $('#obras').innerHTML = lista.length ? lista.map((o) => `
      <li>
        <a class="fila" href="temporadas.html?obra=${encodeURIComponent(o.id)}">
          <span class="num">${numeros.get(o.id)}</span>
          ${portada(miniatura(o), o.nombre, 'cover mini')}
          <span class="titulo">${esc(o.nombre)}<small>${o.temporadas.length ? `${o.temporadas.length} entrada(s)` : 'Sin entradas'}</small></span>
          ${estadosHtml(o)}
        </a>
        ${estado.eliminando ? `<button class="quitar" data-id="${esc(o.id)}" aria-label="Eliminar ${esc(o.nombre)}">✖</button>` : ''}
      </li>`).join('') : '<li><span class="vacio">No hay obras que coincidan.</span></li>';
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

  $('#modoEliminar').onclick = (e) => {
    estado.eliminando = !estado.eliminando;
    e.target.textContent = estado.eliminando ? 'Terminar' : 'Eliminar';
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
    const id = e.target.closest('.quitar')?.dataset.id;
    if (!id) return;
    const o = obras.find((x) => x.id === id);
    if (!await confirmar(`¿Eliminar «${o.nombre}» y sus ${o.temporadas.length} entrada(s)?`)) return;
    await API.eliminarObra(id);
    await recargar();
  };

  $('#anadir').onclick = async () => {
    const f = await dialogo(`
      <h2>Añadir ${estado.tipo === 'anime' ? 'anime' : 'manga'}</h2>
      <div class="field"><label for="n">Nombre</label><input class="input" id="n" name="nombre" required autofocus></div>
      <div class="field"><label for="p">Progreso</label><select class="select" id="p" name="progreso">
        ${PROGRESOS.map((p) => `<option value="${p}" ${p === 'Pendiente' ? 'selected' : ''}>${etiquetaProgreso(p, estado.tipo)}</option>`).join('')}</select></div>`, 'Añadir');
    if (!f) return;
    try {
      await API.guardarObra({ tipo_obra: estado.tipo, nombre: f.elements.nombre.value, progreso_base: f.elements.progreso.value });
      await recargar();
      aviso('Obra añadida.');
    } catch (err) { aviso(err.message, true); }
  };

  $('#exportar').onclick = async (e) => {
    const boton = e.currentTarget;
    boton.disabled = true;
    aviso('Preparando la copia con las portadas…');
    try {
      // el servidor incluye cada portada local en base64 dentro de su entrada
      const url = URL.createObjectURL(new Blob([JSON.stringify(await API.exportarDatos())], { type: 'application/json' }));
      const a = Object.assign(document.createElement('a'), { href: url, download: 'animag_copia.json' });
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      aviso('Copia exportada con las portadas incluidas.');
    } catch (err) { aviso('No se pudo exportar: ' + err.message, true); }
    finally { boton.disabled = false; }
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
      await API.importarDatos(JSON.parse(await archivo.text()));
      await recargar();
      aviso('Importación completada (portadas restauradas).');
    } catch (err) { aviso('No se pudo importar: ' + err.message, true); }
  };

  pintarEstados();
  await recargar();
})();
