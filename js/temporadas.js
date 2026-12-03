(async function () {
  const { $, esc, insignia, portada } = UI;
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
  $('#progreso').innerHTML = '<option value="">Todos</option>' + API.CONSTANTES.PROGRESOS.map((p) => `<option>${p}</option>`).join('');

  function pintar() {
    const q = $('#buscar').value.toLowerCase();
    const p = $('#progreso').value;
    const lista = obra.temporadas.filter((t) => `${t.nombre} ${t.tipo} ${t.temporada}`.toLowerCase().includes(q) && (!p || t.progreso === p));
    $('#temporadas').innerHTML = lista.length ? lista.map((t) => `
      <li><a class="fila" href="formulario.html?obra=${encodeURIComponent(obra.id)}&temporada=${encodeURIComponent(t.id)}">
        ${portada(t.portada, t.nombre || obra.nombre, 'cover mini')}
        <span class="titulo">${esc(t.nombre || obra.nombre)}<small>${esc([t.tipo, t.temporada].filter(Boolean).join(' · ') || 'Sin tipo')}</small></span>
        ${insignia(t.progreso)}
      </a></li>`).join('')
      : `<li><span class="vacio">${obra.temporadas.length ? 'Nada coincide con el filtro.' : 'Todavía no hay formularios. Crea el primero.'}</span></li>`;
  }
  $('#buscar').oninput = pintar;
  $('#progreso').onchange = pintar;
  pintar();
})();
