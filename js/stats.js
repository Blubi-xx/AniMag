(async function () {
  const { $, esc } = UI;
  const { PROGRESOS, ATRIBUTOS } = API.CONSTANTES;
  const COLORES = { Viendo: '#4ade80', Completado: '#60a5fa', Pendiente: '#cbd5e1', 'En pausa': '#facc15', Dropeado: '#f87171' };
  const s = await API.obtenerEstadisticas();

  $('#cifras').innerHTML = PROGRESOS.map((p) => `
    <div class="cifra" style="color:${COLORES[p]}">${p}<strong>${s.anime[p] + s.manga[p]}</strong>
    <span class="suave">${s.anime[p]} anime · ${s.manga[p]} manga</span></div>`).join('');

  /* Si el CDN de Chart.js no carga (sin internet), se dibujan barras con CSS */
  const barras = (el, etiquetas, valores, max, sufijo = '') => {
    el.innerHTML = etiquetas.map((e, i) => `<div class="atributo"><span>${esc(e)}</span>
      <div class="medidor"><span style="width:${max ? (valores[i] / max) * 100 : 0}%"></span></div><span>${valores[i]}${sufijo}</span></div>`).join('');
  };

  function grafica(el, config, alternativa) {
    if (!window.Chart) return alternativa();
    const lienzo = document.createElement('canvas');
    lienzo.setAttribute('role', 'img');
    lienzo.setAttribute('aria-label', config.data.labels.map((l, i) => `${l}: ${config.data.datasets[0].data[i]}`).join(', '));
    el.appendChild(lienzo);
    new Chart(lienzo, config);
  }

  if (window.Chart) { Chart.defaults.color = '#a3a9b7'; Chart.defaults.borderColor = '#3a3e49'; }

  ['anime', 'manga'].forEach((tipo) => {
    const el = $(`#g-${tipo}`);
    const valores = PROGRESOS.map((p) => s[tipo][p]);
    const total = valores.reduce((a, b) => a + b, 0);
    if (!total) { el.innerHTML = '<div class="vacio">Sin datos todavía.</div>'; return; }
    grafica(el, {
      type: 'doughnut',
      data: { labels: PROGRESOS, datasets: [{ data: valores, backgroundColor: PROGRESOS.map((p) => COLORES[p]), borderWidth: 0 }] },
      options: { maintainAspectRatio: false, plugins: { legend: { position: 'right' } } },
    }, () => barras(el, PROGRESOS, valores, total));
  });

  const el = $('#g-atributos');
  const medias = ATRIBUTOS.map((a) => s.atributos[a]);
  if (!s.fichas_valoradas) el.innerHTML = '<div class="vacio">Puntúa atributos en algún formulario para ver tu media.</div>';
  else grafica(el, {
    type: 'radar',
    data: { labels: ATRIBUTOS, datasets: [{ label: 'Media %', data: medias, backgroundColor: 'rgba(139,92,246,.3)', borderColor: '#8b5cf6' }] },
    options: { maintainAspectRatio: false, scales: { r: { min: 0, max: 100, grid: { color: '#3a3e49' }, angleLines: { color: '#3a3e49' }, ticks: { backdropColor: 'transparent' } } } },
  }, () => barras(el, ATRIBUTOS, medias, 100, '%'));

  $('#nota').textContent = `Cada formulario cuenta como una entrada (como en MAL). Hay ${s.obras.anime} animes y ${s.obras.manga} mangas en la biblioteca; `
    + `${s.sin_formulario} aún sin formulario cuentan con su progreso general. Media de atributos sobre ${s.fichas_valoradas} formulario(s) valorado(s).`;
})();
