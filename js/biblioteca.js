(async function () {
  const { $, esc, etiquetaProgreso, insignia, portada, miniatura, aviso, dialogo, confirmar } = UI;
  const { PROGRESOS } = API.CONSTANTES;
  const params = new URLSearchParams(location.search);
  const estado = {
    tipo: params.get('tipo') === 'manga' ? 'manga' : 'anime',
    texto: '', progreso: PROGRESOS.includes(params.get('progreso')) ? params.get('progreso') : '', orden: 'cronologico', plataforma: '', eliminando: false,
  };
  let obras = [];

  const actualizarUrl = () => history.replaceState(null, '',
    `?tipo=${estado.tipo}${estado.progreso ? `&progreso=${encodeURIComponent(estado.progreso)}` : ''}`);

  const ETIQUETAS = { Pendiente: 'Pendientes', Completado: 'Completados', Dropeado: 'Dropeados' };
  function pintarFiltro() {
    $('#progreso').innerHTML = '<option value="">Todos</option>' + PROGRESOS
      .map((p) => `<option value="${p}">${ETIQUETAS[p] || etiquetaProgreso(p, estado.tipo)}</option>`).join('');
    $('#progreso').value = estado.progreso;
  }

  function pintarPlataformas() {
    const base = estado.tipo === 'anime' ? API.CONSTANTES.PLATAFORMAS : API.CONSTANTES.PLATAFORMAS_MANGA;
    const propias = obras.filter((o) => o.tipo_obra === estado.tipo)
      .flatMap((o) => o.temporadas.flatMap((t) => t.plataformas || []));
    const unicas = new Map(); // sin repetir por mayúsculas
    [...base, ...propias.sort((a, b) => a.localeCompare(b, 'es'))].forEach((p) => {
      if (p && p !== 'Otra' && !unicas.has(p.toLowerCase())) unicas.set(p.toLowerCase(), p);
    });
    if (!unicas.has(estado.plataforma)) estado.plataforma = '';
    $('#plataforma').innerHTML = '<option value="">Todas las plataformas</option>' +
      [...unicas].map(([valor, nombre]) => `<option value="${esc(valor)}">${esc(nombre)}</option>`).join('');
    $('#plataforma').value = estado.plataforma;
  }
  const enPlataforma = (o) => !estado.plataforma
    || o.temporadas.some((t) => (t.plataformas || []).some((p) => p.toLowerCase() === estado.plataforma));

  const progresosDe = (o) => o.temporadas.length ? [...new Set(o.temporadas.map((t) => t.progreso))] : [o.progreso_base];

  function pintar() {
    document.querySelectorAll('#tipos button').forEach((b) => b.classList.toggle('activo', b.dataset.tipo === estado.tipo));
    const q = estado.texto.toLowerCase();
    const delTipo = obras.filter((o) => o.tipo_obra === estado.tipo);
    // el número refleja el orden cronológico y no cambia al filtrar
    const numeros = new Map(delTipo.map((o, i) => [o.id, i + 1]));
    const lista = delTipo.filter((o) => o.nombre.toLowerCase().includes(q) && (!estado.progreso || progresosDe(o).includes(estado.progreso)) && enPlataforma(o));
    if (estado.orden !== 'cronologico') lista.sort((a, b) => a.nombre.localeCompare(b.nombre, 'es') * (estado.orden === 'za' ? -1 : 1));

    $('#contador').textContent = `${lista.length} de ${delTipo.length} ${estado.tipo === 'anime' ? 'animes' : 'mangas'}`;
    $('#obras').innerHTML = lista.length ? lista.map((o) => `
      <li>
        <a class="fila" href="temporadas.html?obra=${encodeURIComponent(o.id)}">
          <span class="num">${numeros.get(o.id)}</span>
          ${portada(miniatura(o), o.nombre, 'cover mini')}
          <span class="titulo">${esc(o.nombre)}<small>${o.temporadas.length ? `${o.temporadas.length} formulario(s)` : 'Sin formulario'}</small></span>
          <span>${progresosDe(o).map((p) => insignia(p, o.tipo_obra)).join(' ')}</span>
        </a>
        ${estado.eliminando ? `<button class="quitar" data-id="${esc(o.id)}" aria-label="Eliminar ${esc(o.nombre)}">✖</button>` : ''}
      </li>`).join('') : '<li><span class="vacio">No hay obras que coincidan.</span></li>';
  }

  async function recargar() { obras = await API.obtenerObras(); pintarPlataformas(); pintar(); }

  $('#tipos').onclick = (e) => {
    if (!e.target.dataset.tipo) return;
    estado.tipo = e.target.dataset.tipo;
    actualizarUrl();
    pintarFiltro();
    estado.plataforma = '';
    pintarPlataformas();
    pintar();
  };
  $('#plataforma').onchange = (e) => { estado.plataforma = e.target.value; pintar(); };
  $('#buscar').oninput = (e) => { estado.texto = e.target.value; pintar(); };
  $('#progreso').onchange = (e) => { estado.progreso = e.target.value; actualizarUrl(); pintar(); };
  $('#orden').onchange = (e) => { estado.orden = e.target.value; pintar(); };

  $('#modoEliminar').onclick = (e) => {
    estado.eliminando = !estado.eliminando;
    e.target.textContent = estado.eliminando ? 'Terminar' : 'Eliminar';
    pintar();
  };
  $('#obras').onclick = async (e) => {
    const id = e.target.closest('.quitar')?.dataset.id;
    if (!id) return;
    const o = obras.find((x) => x.id === id);
    if (!await confirmar(`¿Eliminar «${o.nombre}» y sus ${o.temporadas.length} formulario(s)?`)) return;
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

  $('#exportar').onclick = async () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(await API.exportarDatos(), null, 2)], { type: 'application/json' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: 'animag_copia.json' });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  $('#importar').onclick = () => $('#archivo').click();
  $('#archivo').onchange = async (e) => {
    const archivo = e.target.files[0];
    e.target.value = '';
    if (!archivo || !await confirmar('Importar sustituirá tus datos actuales. ¿Continuar?', 'Importar')) return;
    try {
      await API.importarDatos(JSON.parse(await archivo.text()));
      await recargar();
      aviso('Importación completada.');
    } catch (err) { aviso('No se pudo importar: ' + err.message, true); }
  };

  pintarFiltro();
  await recargar();
})();
