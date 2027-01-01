(async function () {
  const { $, esc, etiquetaProgreso, portada } = UI;
  const { PROGRESOS } = API.CONSTANTES;
  const COLORES = { Viendo: '#4ade80', Completado: '#60a5fa', Pendiente: '#cbd5e1', 'En pausa': '#facc15', Dropeado: '#f87171' };
  const [s, completados] = await Promise.all([API.obtenerEstadisticas(), API.obtenerTitulosCompletados()]);

  const suma = (tipo) => PROGRESOS.reduce((n, p) => n + s[tipo][p], 0);
  $('#cifras').innerHTML = [['anime', 'Animes'], ['manga', 'Mangas']].map(([tipo, titulo]) => `
    <section aria-label="${titulo}">
      <h2>${titulo} <span class="suave">· ${suma(tipo)} entradas</span></h2>
      <div class="cifras">${PROGRESOS.map((p) => `
        <a class="cifra" style="color:${COLORES[p]}" href="biblioteca.html?tipo=${tipo}&progreso=${encodeURIComponent(p)}">${etiquetaProgreso(p, tipo)}<strong>${s[tipo][p]}</strong></a>`).join('')}
      </div>
      <p class="completados">Títulos completados: <strong>${completados[tipo]}</strong></p>
      <p class="completados revisto">${tipo === 'anime' ? 'Rewatched' : 'Reread'}: <strong>${s.veces_revisto?.[tipo] ?? 0}</strong></p>
    </section>`).join('');

  /* Si el CDN de Chart.js no carga (sin internet), se dibujan barras con CSS */
  const barras = (el, etiquetas, valores, max) => {
    el.innerHTML = etiquetas.map((e, i) => `<div class="atributo"><span>${esc(e)}</span>
      <div class="medidor"><span style="width:${max ? (valores[i] / max) * 100 : 0}%"></span></div><span>${valores[i]}</span></div>`).join('');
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
    const etiquetas = PROGRESOS.map((p) => etiquetaProgreso(p, tipo));
    grafica(el, {
      type: 'doughnut',
      data: { labels: etiquetas, datasets: [{ data: valores, backgroundColor: PROGRESOS.map((p) => COLORES[p]), borderWidth: 0 }] },
      options: { maintainAspectRatio: false, plugins: { legend: { position: 'right' } } },
    }, () => barras(el, etiquetas, valores, total));
  });

  const v = await API.obtenerVitrinas();
  $('#vitrinas').innerHTML = [
    ['Viendo esta temporada', v.anime_viendo], ['Últimos animes completados', v.anime_completados],
    ['Leyendo actualmente', v.manga_viendo], ['Últimos mangas completados', v.manga_completados],
  ].map(([titulo, lista]) => `
    <section class="panel vitrina">
      <h2>${titulo}</h2>
      ${lista.length ? `<div class="vitrina-filas">${lista.map((x) => `
        <a class="tarjeta" href="formulario.html?obra=${encodeURIComponent(x.obra_id)}&temporada=${encodeURIComponent(x.temporada_id)}" title="${esc(x.titulo)}">
          ${portada(x.portada, x.titulo)}<p>${esc(x.titulo)}</p></a>`).join('')}</div>` : '<div class="vacio">Sin datos todavía.</div>'}
    </section>`).join('');
})();
