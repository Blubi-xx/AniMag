(async function () {
  const { $, esc, portada, temporadaActual, diaDeHoy, aviso } = UI;

  const pista = $('#noticias');
  const noticias = await API.obtenerNoticias();
  pista.innerHTML = noticias.map((n) => `
    <article class="noticia"><span class="etiqueta">${esc(n.etiqueta)}</span><h3>${esc(n.titulo)}</h3><p>${esc(n.resumen)}</p></article>`).join('');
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
      caja.innerHTML = `<div class="vacio">Hoy no se estrena nada de lo que estás viendo.<br>
        Aparecerá aquí cuando una ficha tenga progreso «Viendo» y día de emisión «${esc(dia)}».
        <div class="acciones" style="justify-content:center"><button class="btn ghost" id="ejemplos">Cargar datos de ejemplo</button></div></div>`;
      $('#ejemplos').onclick = async () => {
        await API.cargarEjemplos({ dia, temporada_emision: temporadaActual() });
        aviso('Ejemplos cargados. Puedes borrarlos desde la Biblioteca.');
        pintarEstrenos();
      };
      return;
    }
    caja.innerHTML = `<div class="rejilla">${hoy.map(({ o, t }) => `
      <a class="tarjeta" href="formulario.html?obra=${encodeURIComponent(o.id)}&temporada=${encodeURIComponent(t.id)}">
        ${portada(t.portada, t.nombre || o.nombre)}<p>${esc(t.nombre || o.nombre)}</p></a>`).join('')}</div>`;
  }
  await pintarEstrenos();
})();
