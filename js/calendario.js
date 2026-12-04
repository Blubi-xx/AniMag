(async function () {
  const { $, esc, portada, temporadaActual, indiceTemporada, temporadaDesdeIndice, diaDeHoy, aviso, dialogo } = UI;
  const { DIAS } = API.CONSTANTES;

  /* Según tu boceto, lo que pasa de «Viendo» a «Completado» se queda en el calendario.
     Pon false si en la temporada actual quieres ver solo «Viendo». */
  const COMPLETADOS_EN_TEMPORADA_ACTUAL = true;

  const actual = indiceTemporada(temporadaActual());
  let indice = actual;
  let obras = [];
  let mostradas = [];

  const visible = (t) => {
    if (indice < actual) return t.progreso === 'Completado';
    return t.progreso === 'Viendo' || (COMPLETADOS_EN_TEMPORADA_ACTUAL && indice === actual && t.progreso === 'Completado');
  };

  function pintar() {
    const nombre = temporadaDesdeIndice(indice);
    $('#temporada').textContent = nombre;
    const todas = obras.flatMap((o) => o.temporadas.filter((t) => t.temporada_emision === nombre).map((t) => ({ o, t })));
    mostradas = todas.filter(({ t }) => visible(t));
    const tarjeta = ({ o, t }) => `
      <a class="tarjeta" draggable="true" data-obra="${esc(o.id)}" data-temporada="${esc(t.id)}" href="formulario.html?obra=${encodeURIComponent(o.id)}&temporada=${encodeURIComponent(t.id)}">
        ${portada(t.portada, t.nombre || o.nombre)}${t.progreso === 'Completado' ? '<span class="visto" title="Completado">✓</span>' : ''}
        <p>${esc(t.nombre || o.nombre)}</p></a>`;
    $('#semana').innerHTML = DIAS.map((dia) => `
      <section class="dia ${indice === actual && dia === diaDeHoy() ? 'hoy' : ''}" data-dia="${dia}">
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

  /* ---- arrastrar y soltar entre días ---- */
  const semana = $('#semana');
  let arrastrada = null;
  const quitarMarcas = () => semana.querySelectorAll('.soltar').forEach((d) => d.classList.remove('soltar'));
  semana.addEventListener('dragstart', (e) => {
    const tarjeta = e.target.closest('.tarjeta');
    if (!tarjeta) return;
    arrastrada = { ...tarjeta.dataset };
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', tarjeta.dataset.temporada); // Firefox lo exige
  });
  semana.addEventListener('dragover', (e) => {
    const columna = e.target.closest('.dia');
    if (!columna || !arrastrada) return;
    e.preventDefault();
    if (!columna.classList.contains('soltar')) { quitarMarcas(); columna.classList.add('soltar'); }
  });
  semana.addEventListener('dragend', () => { arrastrada = null; quitarMarcas(); });
  semana.addEventListener('drop', async (e) => {
    const columna = e.target.closest('.dia');
    if (!columna || !arrastrada) return;
    e.preventDefault();
    const { obra, temporada } = arrastrada;
    const dia = columna.dataset.dia;
    arrastrada = null;
    quitarMarcas();
    if (mostradas.find(({ t }) => t.id === temporada)?.t.dia_emision === dia) return;
    try {
      await API.guardarTemporada(obra, { id: temporada, dia_emision: dia });
      await recargar();
      aviso(`Movido a ${dia}.`);
    } catch (err) { aviso(err.message, true); }
  });

  /* ---- exportar ---- */
  $('#exportarJpg').onclick = async (e) => {
    const boton = e.currentTarget;
    boton.disabled = true;
    try {
      const items = mostradas.filter(({ t }) => DIAS.includes(t.dia_emision))
        .map(({ o, t }) => ({ titulo: t.nombre || o.nombre, dia: t.dia_emision, portada: t.portada }));
      if (!items.length) return aviso('No hay animes con día de emisión en esta temporada.', true);
      const fallidas = await CalendarioJPG.descargar(temporadaDesdeIndice(indice), DIAS, items);
      if (fallidas) aviso(`JPG creado, pero ${fallidas} portada(s) enlazadas por URL no se pudieron incluir. Súbelas como archivo.`, true);
    } catch (err) { aviso('No se pudo exportar: ' + err.message, true); }
    finally { boton.disabled = false; }
  };

  /* ---- añadir ---- */
  const norm = (x) => String(x || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();

  /* Obra «padre»: mismo nombre, una entrada ya guardada con ese título, o la obra
     más larga cuyo nombre sea el comienzo (palabra completa) del título escrito. */
  function buscarObraPadre(titulo) {
    const q = norm(titulo);
    if (!q) return null;
    return obras.find((o) => norm(o.nombre) === q)
      || obras.find((o) => o.temporadas.some((t) => norm(t.nombre) === q))
      || obras.filter((o) => q.startsWith(norm(o.nombre)) && !/[a-z0-9]/.test(q.charAt(norm(o.nombre).length)))
        .sort((a, b) => b.nombre.length - a.nombre.length)[0]
      || null;
  }

  $('#anadir').onclick = async () => {
    const nombre = temporadaDesdeIndice(indice);
    const porDefecto = indice < actual ? 'Completado' : 'Viendo';
    const ordenadas = [...obras].sort((a, b) => a.nombre.localeCompare(b.nombre, 'es'));
    const respuesta = dialogo(`
      <h2>Añadir a ${esc(nombre)}</h2>
      <div class="field"><label for="n">Anime (elige uno o escribe uno nuevo)</label>
        <input class="input" id="n" name="nombre" list="lista-animes" required autocomplete="off" autofocus>
        <datalist id="lista-animes">${ordenadas.map((o) => `<option value="${esc(o.nombre)}"></option>`).join('')}</datalist></div>
      <div class="field"><label for="t">Temporada, película u OVA (opcional)</label>
        <input class="input" id="t" name="entrada" placeholder="Ej.: T-2 o (Película 20 Nov)"></div>
      <div class="field"><label for="o">Guardar dentro de la obra</label><select class="select" id="o" name="obra">
        <option value="">Obra nueva</option>${ordenadas.map((o) => `<option value="${esc(o.id)}">${esc(o.nombre)}</option>`).join('')}</select></div>
      <div class="field"><label for="img">Portada (opcional)</label><input class="input" id="img" name="portada" type="file" accept="image/*"></div>
      <div class="field"><label for="d">Día de emisión</label><select class="select" id="d" name="dia" required>
        ${DIAS.map((d) => `<option ${d === diaDeHoy() ? 'selected' : ''}>${d}</option>`).join('')}</select></div>
      <div class="field"><label for="p">Progreso</label><select class="select" id="p" name="progreso">
        ${API.CONSTANTES.PROGRESOS.map((p) => `<option ${p === porDefecto ? 'selected' : ''}>${p}</option>`).join('')}</select></div>`, 'Añadir');

    // la obra se detecta sola mientras escribes, salvo que la elijas a mano
    let elegidaAMano = false;
    $('#o').onchange = () => { elegidaAMano = true; };
    $('#n').oninput = () => { if (!elegidaAMano) $('#o').value = buscarObraPadre($('#n').value)?.id || ''; };

    const f = await respuesta;
    if (!f) return;
    const { nombre: n, entrada, obra: destino, portada: fichero, dia, progreso } = f.elements;
    const titulo = n.value.trim().replace(/\s+/g, ' ');
    if (!titulo) return;
    let creada = null;
    try {
      const imagen = fichero.files[0] ? await API.subirPortada(fichero.files[0]) : '';
      let obra = obras.find((o) => o.id === destino.value);
      if (!obra) obra = creada = await API.guardarObra({ tipo_obra: 'anime', nombre: titulo, progreso_base: progreso.value });
      const base = norm(obra.nombre) === norm(titulo) ? obra.nombre : titulo;
      const nombreEntrada = [base, entrada.value.trim()].filter(Boolean).join(' ');
      const existente = obra.temporadas.find((t) => norm(t.nombre || obra.nombre) === norm(nombreEntrada));
      if (existente?.temporada_emision && existente.temporada_emision !== nombre) {
        return aviso(`«${nombreEntrada}» ya está en ${existente.temporada_emision}. Escribe otra temporada en el campo opcional.`, true);
      }
      await API.guardarTemporada(obra.id, {
        id: existente?.id, nombre: nombreEntrada, tipo: existente?.tipo || 'Anime',
        temporada_emision: nombre, dia_emision: dia.value, progreso: progreso.value,
        ...(imagen ? { portada: imagen } : {}),
      });
      await recargar();
      aviso(`Añadido a la obra «${obra.nombre}».`);
    } catch (err) {
      if (creada) await API.eliminarObra(creada.id); // no dejar una obra vacía a medias
      aviso(err.message, true);
    }
  };

  await recargar();
})();
