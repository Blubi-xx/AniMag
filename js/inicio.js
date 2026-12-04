(async function () {
  const { $, esc, portada, temporadaActual, diaDeHoy, aviso } = UI;

  const pista = $('#noticias');
  const noticias = await API.obtenerNoticias();
  const web = (u) => /^https?:\/\//i.test(u || ''); // nada de enlaces «javascript:»
  pista.innerHTML = noticias.map((n) => {
    const etiqueta = web(n.url) ? 'a' : 'article';
    const enlace = web(n.url) ? `href="${esc(n.url)}" target="_blank" rel="noopener noreferrer"` : '';
    return `<${etiqueta} class="noticia" ${enlace}>
      ${n.imagen ? `<img class="noticia-img" src="${esc(n.imagen)}" alt="" loading="lazy">` : ''}
      <div class="noticia-cuerpo"><span class="etiqueta">${esc(n.etiqueta)}</span><h3>${esc(n.titulo)}</h3>${n.resumen ? `<p>${esc(n.resumen)}</p>` : ''}</div>
    </${etiqueta}>`;
  }).join('');
  pista.querySelectorAll('.noticia-img').forEach((img) => img.addEventListener('error', () => img.remove()));
  const mover = (sentido) => {
    const alFinal = pista.scrollLeft + pista.clientWidth >= pista.scrollWidth - 5;
    const alInicio = pista.scrollLeft <= 5;
    if (sentido > 0 && alFinal) pista.scrollTo({ left: 0 });
    else if (sentido < 0 && alInicio) pista.scrollTo({ left: pista.scrollWidth });
    else pista.scrollBy({ left: sentido * pista.clientWidth * 0.8 });
  };
  $('#anterior').onclick = () => mover(-1);
  $('#siguiente').onclick = () => mover(1);

  async function pintarEstrenos() {
    const dia = diaDeHoy();
    $('#hoy').textContent = `· ${dia}`;
    const obras = await API.obtenerObras({ tipo_obra: 'anime' });
    const hoy = obras.flatMap((o) => o.temporadas
      .filter((t) => t.progreso === 'Viendo' && t.dia_emision === dia)
      .map((t) => ({ o, t })));

    const caja = $('#estrenos');
    if (!hoy.length) {
      caja.innerHTML = `<div class="vacio">Sin estrenos hoy.
        <div class="acciones" style="justify-content:center"><button class="btn ghost" id="ejemplos">Cargar datos de ejemplo</button></div></div>`;
      $('#ejemplos').onclick = async () => {
        await API.cargarEjemplos({ dia, temporada_emision: temporadaActual() });
        aviso('Ejemplos cargados.');
        pintarEstrenos();
      };
      return;
    }
    const capitulo = (t) => {
      const n = API.capituloOficial(t); // el que se emite esta semana, no los que llevas vistos
      return n ? ` <span class="suave cap">cap ${n}</span>` : '';
    };
    caja.innerHTML = `<div class="rejilla">${hoy.map(({ o, t }) => `
      <a class="tarjeta" href="formulario.html?obra=${encodeURIComponent(o.id)}&temporada=${encodeURIComponent(t.id)}">
        ${portada(t.portada, t.nombre || o.nombre)}<p>${esc(t.nombre || o.nombre)}${capitulo(t)}</p></a>`).join('')}</div>`;
  }
  await pintarEstrenos();
})();
