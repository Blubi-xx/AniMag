(async function () {
  const { $, esc, etiquetaProgreso, insignia, portada } = UI;
  const id = new URLSearchParams(location.search).get('obra');
  const obra = id && await API.obtenerObra(id);
  if (!obra) {
    $('#titulo').textContent = 'Obra no encontrada';
    ['#controles', '#temporadas', '#crear'].forEach((s) => { $(s).hidden = true; });
    return;
  }
  $('#titulo').textContent = obra.nombre;
  document.title = `Animag - ${obra.nombre}`;
  $('#volver').href = `biblioteca.html?tipo=${obra.tipo_obra}`;
  $('#crear').href = `formulario.html?obra=${encodeURIComponent(obra.id)}`;
  $('#progreso').innerHTML = '<option value="">Todos</option>' + API.CONSTANTES.PROGRESOS.map((p) => `<option value="${p}">${etiquetaProgreso(p, obra.tipo_obra)}</option>`).join('');

  const fecha = (t) => (obra.tipo_obra === 'anime' ? t.temporada_emision : t.anio_publicacion) || '';

  function pintar() {
    const q = $('#buscar').value.toLowerCase();
    const p = $('#progreso').value;
    const lista = obra.temporadas.filter((t) => `${t.nombre} ${t.tipo} ${fecha(t)}`.toLowerCase().includes(q) && (!p || t.progreso === p));
    $('#temporadas').innerHTML = lista.length ? lista.map((t) => `
      <li><a class="fila" href="formulario.html?obra=${encodeURIComponent(obra.id)}&temporada=${encodeURIComponent(t.id)}">
        ${portada(t.portada, t.nombre || obra.nombre, 'cover mini')}
        <span class="titulo">${esc(t.nombre || obra.nombre)}<small>${esc([t.tipo, fecha(t)].filter(Boolean).join(' · ') || 'Sin tipo')}</small></span>
        ${insignia(t.progreso, obra.tipo_obra)}
      </a></li>`).join('')
      : `<li><span class="vacio">${obra.temporadas.length ? 'Nada coincide con el filtro.' : 'Todavía no hay formularios. Crea el primero.'}</span></li>`;
  }
  $('#buscar').oninput = pintar;
  $('#progreso').onchange = pintar;
  pintar();
})();
