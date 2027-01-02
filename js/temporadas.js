(async function () {
  const { $, esc, etiquetaProgreso, insignia, portada } = UI;
  const id = new URLSearchParams(location.search).get('obra');
  const obra = id && await API.obtenerObra(id);
  if (!obra) {
    $('#titulo').textContent = 'Obra no encontrada';
    ['#controles', '#filtros', '#temporadas', '#crear'].forEach((s) => { $(s).hidden = true; });
    return;
  }
  $('#titulo').textContent = obra.nombre;
  document.title = `Animag - ${obra.nombre}`;
  $('#volver').href = `biblioteca.html?tipo=${obra.tipo_obra}`;
  $('#crear').href = `formulario.html?obra=${encodeURIComponent(obra.id)}`;
  const elegido = { tipo: '', estado: '' };
  const filtro = (id, etiqueta, clave, opciones) => crearDesplegable($(id), {
    etiqueta, alCambiar: (v) => { elegido[clave] = v; pintar(); },
  }).poner(opciones);
  filtro('#tipo', 'Tipo', 'tipo', API.CONSTANTES.TIPOS[obra.tipo_obra].map((x) => ({ valor: x, texto: x })));
  // «Rewatch» (anime) / «Reread» (manga): entradas con la casilla activa y en «Viendo» (las pausadas no cuentan)
  filtro('#estado', 'Estado', 'estado', ['Viendo', 'Rewatch', 'Completado', 'Pendiente', 'En pausa', 'Dropeado']
    .map((p) => ({ valor: p, texto: p === 'Rewatch' ? (obra.tipo_obra === 'manga' ? 'Reread' : 'Rewatch') : etiquetaProgreso(p, obra.tipo_obra) })));

  const fecha = (t) => (obra.tipo_obra === 'anime' ? t.temporada_emision : t.anio_publicacion) || '';

  function pintar() {
    const q = $('#buscar').value.toLowerCase();
    const lista = obra.temporadas.filter((t) => `${t.nombre} ${t.tipo} ${fecha(t)}`.toLowerCase().includes(q)
      && (!elegido.tipo || t.tipo === elegido.tipo) && (!elegido.estado || (elegido.estado === 'Rewatch' ? t.reviendo && t.progreso === 'Viendo' : t.progreso === elegido.estado)));
    $('#temporadas').innerHTML = lista.length ? lista.map((t) => `
      <li><a class="fila" href="formulario.html?obra=${encodeURIComponent(obra.id)}&temporada=${encodeURIComponent(t.id)}">
        ${portada(t.portada, t.nombre || obra.nombre, 'cover mini')}
        <span class="titulo">${esc(t.nombre || obra.nombre)}<small>${esc([t.tipo, fecha(t)].filter(Boolean).join(' · ') || 'Sin tipo')}</small></span>
        ${t.reviendo && t.progreso === 'Viendo' ? `<span class="badge p-${obra.tipo_obra === 'manga' ? 'reread' : 'rewatch'}">${obra.tipo_obra === 'manga' ? 'Reread' : 'Rewatch'}</span>` : insignia(t.progreso, obra.tipo_obra)}
      </a></li>`).join('')
      : `<li><span class="vacio">${obra.temporadas.length ? 'Nada coincide con el filtro.' : 'Sin formularios.'}</span></li>`;
  }
  $('#buscar').oninput = pintar;
  pintar();
})();
