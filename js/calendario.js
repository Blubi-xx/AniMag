(async function () {
  const { $, esc, portada, temporadaActual, indiceTemporada, temporadaDesdeIndice, diaDeHoy, aviso, dialogo } = UI;
  const { DIAS } = API.CONSTANTES;

  /* Según tu boceto, lo que pasa de «Viendo» a «Completado» se queda en el calendario.
     Pon false si en la temporada actual quieres ver solo «Viendo». */
  const COMPLETADOS_EN_TEMPORADA_ACTUAL = true;

  const actual = indiceTemporada(temporadaActual());
  let indice = actual;
  let obras = [];

  const visible = (t) => {
    if (indice < actual) return t.progreso === 'Completado';
    return t.progreso === 'Viendo' || (COMPLETADOS_EN_TEMPORADA_ACTUAL && indice === actual && t.progreso === 'Completado');
  };

  function pintar() {
    const nombre = temporadaDesdeIndice(indice);
    $('#temporada').textContent = nombre;
    const todas = obras.flatMap((o) => o.temporadas.filter((t) => t.temporada_emision === nombre).map((t) => ({ o, t })));
    const mostradas = todas.filter(({ t }) => visible(t));
    const tarjeta = ({ o, t }) => `
      <a class="tarjeta" href="formulario.html?obra=${encodeURIComponent(o.id)}&temporada=${encodeURIComponent(t.id)}">
        ${portada(t.portada, t.nombre || o.nombre)}${t.progreso === 'Completado' ? '<span class="visto" title="Completado">✓</span>' : ''}
        <p>${esc(t.nombre || o.nombre)}</p></a>`;
    $('#semana').innerHTML = DIAS.map((dia) => `
      <section class="dia ${indice === actual && dia === diaDeHoy() ? 'hoy' : ''}">
        <h2>${dia}</h2>${mostradas.filter(({ t }) => t.dia_emision === dia).map(tarjeta).join('')}
      </section>`).join('');

    const notas = [];
    const sinDia = mostradas.filter(({ t }) => !DIAS.includes(t.dia_emision));
    if (sinDia.length) notas.push(`Sin día de emisión: ${sinDia.map(({ o, t }) => t.nombre || o.nombre).join(', ')}.`);
    const ocultas = todas.length - mostradas.length;
    if (ocultas) notas.push(`${ocultas} anime(s) de esta temporada no se muestran por su progreso.`);
    $('#nota').textContent = notas.join(' ');
  }

  async function recargar() { obras = await API.obtenerObras({ tipo_obra: 'anime' }); pintar(); }

  $('#anterior').onclick = () => { indice--; pintar(); };
  $('#siguiente').onclick = () => { indice++; pintar(); };

  $('#anadir').onclick = async () => {
    const nombre = temporadaDesdeIndice(indice);
    const porDefecto = indice < actual ? 'Completado' : 'Viendo';
    const ordenadas = [...obras].sort((a, b) => a.nombre.localeCompare(b.nombre, 'es'));
    const f = await dialogo(`
      <h2>Añadir a ${esc(nombre)}</h2>
      <div class="field"><label for="n">Anime (elige uno o escribe uno nuevo)</label>
        <input class="input" id="n" name="nombre" list="lista-animes" required autocomplete="off" autofocus>
        <datalist id="lista-animes">${ordenadas.map((o) => `<option value="${esc(o.nombre)}"></option>`).join('')}</datalist></div>
      <div class="field"><label for="t">Temporada, película u OVA (opcional)</label>
        <input class="input" id="t" name="entrada" placeholder="Ej.: Temporada 2"></div>
      <div class="field"><label for="d">Día de emisión</label><select class="select" id="d" name="dia" required>
        ${DIAS.map((d) => `<option ${d === diaDeHoy() ? 'selected' : ''}>${d}</option>`).join('')}</select></div>
      <div class="field"><label for="p">Progreso</label><select class="select" id="p" name="progreso">
        ${API.CONSTANTES.PROGRESOS.map((p) => `<option ${p === porDefecto ? 'selected' : ''}>${p}</option>`).join('')}</select></div>`, 'Añadir');
    if (!f) return;
    const { nombre: n, entrada, dia, progreso } = f.elements;
    const titulo = n.value.trim();
    if (!titulo) return;
    try {
      const obra = obras.find((o) => o.nombre.toLowerCase() === titulo.toLowerCase())
        || await API.guardarObra({ tipo_obra: 'anime', nombre: titulo, progreso_base: progreso.value });
      const nombreEntrada = entrada.value.trim() ? `${obra.nombre} - ${entrada.value.trim()}` : obra.nombre;
      const existente = obra.temporadas.find((t) => (t.nombre || obra.nombre).toLowerCase() === nombreEntrada.toLowerCase());
      if (existente?.temporada_emision && existente.temporada_emision !== nombre) {
        return aviso(`«${nombreEntrada}» ya está en ${existente.temporada_emision}. Escribe otra temporada en el campo opcional.`, true);
      }
      await API.guardarTemporada(obra.id, {
        id: existente?.id, nombre: nombreEntrada, tipo: existente?.tipo || 'Anime',
        temporada_emision: nombre, dia_emision: dia.value, progreso: progreso.value,
      });
      await recargar();
      aviso('Añadido a la temporada.');
    } catch (err) { aviso(err.message, true); }
  };

  await recargar();
})();
