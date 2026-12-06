(async function () {
  const { $, esc, portada, temporadaActual, indiceTemporada, temporadaDesdeIndice, diaDeHoy, aviso, dialogo } = UI;
  const { DIAS } = API.CONSTANTES;

  const actual = indiceTemporada(temporadaActual());
  let indice = actual;
  let obras = [];
  let mostradas = [];

  function pintar() {
    const nombre = temporadaDesdeIndice(indice);
    $('#temporada').textContent = nombre;
    const todas = obras.flatMap((o) => o.temporadas.filter((t) => t.temporada_emision === nombre).map((t) => ({ o, t })));
    mostradas = todas.filter(({ t }) => API.enCalendario(t));
    // el selector queda fuera del enlace: así las flechas no abren el formulario ni arrastran la tarjeta
    const tarjeta = ({ o, t }) => {
      const titulo = t.nombre || o.nombre;
      const total = API.totalEpisodios(t);
      const ids = `data-obra="${esc(o.id)}" data-temporada="${esc(t.id)}"`;
      // el contador solo tiene sentido mientras lo estás viendo
      const contador = t.progreso !== 'Viendo' ? '' : `
        <div class="capitulos">
          <input class="input vistos" type="number" min="0" step="1" ${total ? `max="${total}"` : ''} ${ids}
            value="${Number(t.episodios_vistos) || 0}" aria-label="Capítulos vistos de ${esc(titulo)}">
          <span>/ ${total || '?'}</span>
        </div>`;
      return `<div class="tarjeta">
        <a class="tarjeta-enlace" draggable="true" ${ids} href="formulario.html?obra=${encodeURIComponent(o.id)}&temporada=${encodeURIComponent(t.id)}">
          ${portada(t.portada, titulo)}${t.progreso === 'Completado' ? '<span class="visto" title="Completado">✓</span>' : ''}
          <p>${esc(titulo)}</p></a>${contador}</div>`;
    };
    $('#semana').innerHTML = DIAS.map((dia) => `
      <section class="dia ${indice === actual && dia === diaDeHoy() ? 'hoy' : ''}" data-dia="${dia}">
        <h2>${dia}</h2>${mostradas.filter(({ t }) => t.dia_emision === dia).map(tarjeta).join('')}
      </section>`).join('');

  }

  async function recargar() { obras = await API.obtenerObras({ tipo_obra: 'anime' }); pintar(); }

  $('#anterior').onclick = () => { indice--; pintar(); };
  $('#siguiente').onclick = () => { indice++; pintar(); };

  /* ---- arrastrar y soltar entre días ---- */
  const semana = $('#semana');
  let arrastrada = null;
  const quitarMarcas = () => semana.querySelectorAll('.soltar').forEach((d) => d.classList.remove('soltar'));
  semana.addEventListener('dragstart', (e) => {
    const tarjeta = e.target.closest('.tarjeta-enlace');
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

  /* ---- capítulos vistos: se guardan al momento; al llegar al total pasa a «Completado» ---- */
  let cola = Promise.resolve(); // los guardados van en orden aunque pulses muy rápido
  function guardarVistos(campo, corregir) {
    if (campo.value === '' && !corregir) return; // mientras se está escribiendo
    const { obra, temporada } = campo.dataset;
    const t = mostradas.find((x) => x.t.id === temporada)?.t;
    if (!t || t.progreso !== 'Viendo') return;
    const total = API.totalEpisodios(t); // null con «?»: se puede seguir sumando
    const vistos = Math.max(0, Math.min(Math.floor(Number(campo.value) || 0), total || Infinity));
    if (corregir || Number(campo.value) !== vistos) campo.value = vistos;
    const antes = Number(t.episodios_vistos) || 0;
    if (vistos === antes) return;
    t.episodios_vistos = vistos;
    const terminado = Boolean(total) && vistos >= total;
    const cambios = { id: temporada, episodios_vistos: vistos };
    if (terminado) {
      cambios.progreso = t.progreso = 'Completado';
      pintar();
    }
    cola = cola.then(async () => {
      await API.guardarTemporada(obra, cambios);
      if (terminado) aviso(`«${t.nombre || 'Anime'}» completado.`);
    }).catch(async (err) => {
      aviso(err.message, true);
      await recargar(); // vuelve a lo que de verdad hay guardado
    });
  }
  semana.addEventListener('input', (e) => { if (e.target.matches('.vistos')) guardarVistos(e.target, false); });
  semana.addEventListener('change', (e) => { if (e.target.matches('.vistos')) guardarVistos(e.target, true); });
  semana.addEventListener('click', (e) => { if (e.target.matches('.vistos')) { e.preventDefault(); e.stopPropagation(); } });

  // si editas un formulario y vuelves con «atrás» o desde otra pestaña, se refresca
  window.addEventListener('pageshow', (e) => { if (e.persisted) recargar(); });
  window.addEventListener('storage', recargar);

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

  /* ---- autocompletado del campo «Anime» del diálogo ---- */
  const ROMANOS = { II: 2, III: 3, IV: 4, V: 5, VI: 6 };
  // «Koori no Jouheki 2nd Season» → { base: 'Koori no Jouheki', entrada: 'T-2' }
  function separarTemporada(titulo) {
    const m = /[\s:–-]+(?:[Ss]eason\s*(\d+)|(\d+)(?:st|nd|rd|th)\s+[Ss]eason|(II|III|IV|V|VI))\s*$/.exec(titulo);
    if (!m) return { base: titulo, entrada: '' };
    const n = Number(m[1] || m[2]) || ROMANOS[m[3]];
    return { base: titulo.slice(0, m.index), entrada: n > 1 ? `T-${n}` : '' };
  }

  /* Devuelve elegida(): la sugerencia marcada por el usuario (o null) y parar(). */
  function activarSugerencias(alCambiarNombre) {
    const campo = $('#n');
    const panel = $('#sugerenciasAnime');
    const dia = $('#d');
    const diaInicial = dia.value;
    let espera, peticion, resultados = [], marcada = -1, elegida = null, diaTocado = false;
    const auto = { t: '', c: '' }; // lo que ha rellenado la sugerencia, no tú

    const cerrar = () => {
      clearTimeout(espera);
      peticion?.abort();
      panel.hidden = true;
      campo.setAttribute('aria-expanded', 'false');
      marcada = -1;
    };
    const abrir = (html) => { panel.innerHTML = html; panel.hidden = false; campo.setAttribute('aria-expanded', 'true'); };
    // solo escribe en huecos o sobre lo que puso una sugerencia anterior
    const proponer = (id, valor) => {
      const el = $(`#${id}`);
      if (el.value && el.value !== auto[id]) return;
      el.value = auto[id] = valor;
    };

    async function buscar(texto) {
      peticion = new AbortController();
      const { signal } = peticion;
      abrir('<p class="estado">Buscando…</p>');
      try {
        const lista = await API.buscarSugerencias(texto, 'anime', { signal });
        if (signal.aborted) return;
        resultados = lista;
        marcada = -1;
        abrir(lista.length ? lista.map((s, i) => `
          <button type="button" class="sugerencia" role="option" aria-selected="false" data-i="${i}" tabindex="-1">
            ${portada(s.miniatura, s.titulo, 'cover mini')}
            <span><strong>${esc(s.titulo)}</strong><small>${esc([s.tipo, s.estacion && `${s.estacion} ${s.anio}`, s.episodios && `${s.episodios} ep.`].filter(Boolean).join(' · '))}</small></span>
          </button>`).join('') : '<p class="estado">Sin resultados</p>');
      } catch {
        if (!signal.aborted) abrir('<p class="estado">AniList no responde ahora mismo</p>');
      }
    }

    function elegir(s) {
      cerrar();
      elegida = s;
      const { base, entrada } = separarTemporada(s.titulo);
      campo.value = base;
      proponer('t', entrada);
      proponer('c', s.episodios);
      if (!diaTocado) dia.value = s.dia_emision || diaInicial;
      alCambiarNombre(); // una única vez, con el título elegido
    }

    campo.addEventListener('input', () => {
      cerrar();
      // editar el nombre no deshace la sugerencia elegida ni toca el resto del diálogo;
      // la obra solo se deduce del nombre mientras no hayas elegido sugerencia
      if (!elegida) alCambiarNombre();
      const texto = campo.value.trim();
      if (texto.length >= 3) espera = setTimeout(() => buscar(texto), 450);
    });
    campo.addEventListener('keydown', (e) => {
      const opciones = [...panel.querySelectorAll('.sugerencia')];
      if (panel.hidden) return;
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); return cerrar(); } // no cierra el diálogo
      if (!opciones.length) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const paso = e.key === 'ArrowDown' ? 1 : -1;
        marcada = marcada < 0 && paso < 0 ? opciones.length - 1 : (marcada + paso + opciones.length) % opciones.length;
        opciones.forEach((o, i) => o.setAttribute('aria-selected', String(i === marcada)));
        opciones[marcada].scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter' && marcada >= 0) {
        e.preventDefault();
        e.stopPropagation(); // elegir no es lo mismo que «Guardar»
        elegir(resultados[marcada]);
      }
    });
    campo.addEventListener('blur', cerrar);
    panel.addEventListener('mousedown', (e) => e.preventDefault()); // que el campo no pierda el foco
    panel.addEventListener('click', (e) => {
      const boton = e.target.closest('.sugerencia');
      if (boton) elegir(resultados[Number(boton.dataset.i)]);
    });
    dia.addEventListener('change', () => { diaTocado = true; });

    return { elegida: () => elegida, parar: cerrar };
  }

  $('#anadir').onclick = async () => {
    const nombre = temporadaDesdeIndice(indice);
    const porDefecto = indice < actual ? 'Completado' : 'Viendo';
    const ordenadas = [...obras].sort((a, b) => a.nombre.localeCompare(b.nombre, 'es'));
    const respuesta = dialogo(`
      <h2>Añadir a ${esc(nombre)}</h2>
      <div class="field con-sugerencias"><label for="n">Anime</label>
        <input class="input" id="n" name="nombre" required autocomplete="off" autofocus
          role="combobox" aria-expanded="false" aria-controls="sugerenciasAnime" aria-autocomplete="list">
        <div class="desplegable" id="sugerenciasAnime" role="listbox" hidden></div></div>
      <div class="field"><label for="t">Temporada, película u OVA (opcional)</label>
        <input class="input" id="t" name="entrada" placeholder="Ej.: T-2 o (Película 20 Nov)"></div>
      <div class="field"><label for="o">Guardar</label><select class="select" id="o" name="obra">
        <option value="">Obra nueva</option>${ordenadas.map((o) => `<option value="${esc(o.id)}">${esc(o.nombre)}</option>`).join('')}</select></div>
      <div class="field"><label for="d">Día de emisión</label><select class="select" id="d" name="dia" required>
        ${DIAS.map((d) => `<option ${d === diaDeHoy() ? 'selected' : ''}>${d}</option>`).join('')}</select></div>
      <div class="field"><label for="p">Progreso</label><select class="select" id="p" name="progreso">
        ${API.CONSTANTES.PROGRESOS.map((p) => `<option ${p === porDefecto ? 'selected' : ''}>${p}</option>`).join('')}</select></div>
      <div class="field"><label for="c">Capítulos totales</label>
        <input class="input" id="c" name="capitulos" inputmode="numeric" pattern="\\s*(\\d+|\\?)?\\s*" title="Un número o ?" placeholder="?" autocomplete="off"></div>`, 'Guardar');

    // la obra se detecta sola mientras escribes, salvo que la elijas a mano
    let elegidaAMano = false;
    $('#o').onchange = () => { elegidaAMano = true; };
    const sugerencias = activarSugerencias(() => { if (!elegidaAMano) $('#o').value = buscarObraPadre($('#n').value)?.id || ''; });

    const f = await respuesta;
    sugerencias.parar();
    if (!f) return;
    const { nombre: n, entrada, obra: destino, dia, progreso, capitulos } = f.elements;
    const titulo = n.value.trim().replace(/\s+/g, ' ');
    if (!titulo) return;
    const total = capitulos.value.trim();
    if (!/^(\d+|\?)?$/.test(total)) return aviso('Capítulos totales: escribe un número o ?', true);
    const sugerencia = sugerencias.elegida();
    let creada = null;
    const extra = entrada.value.trim();
    const sinExtra = extra && norm(titulo).endsWith(norm(extra)) ? titulo.slice(0, titulo.length - extra.length).trim() || titulo : titulo;
    const boton = $('#anadir');
    boton.disabled = true;
    try {
      let obra = obras.find((o) => o.id === destino.value);
      if (!obra) obra = creada = await API.guardarObra({ tipo_obra: 'anime', nombre: sinExtra, progreso_base: progreso.value });
      // si ya escribiste «… T-2» en el nombre, no se repite
      const base = norm(obra.nombre) === norm(sinExtra) ? obra.nombre : sinExtra;
      const nombreEntrada = [base, extra].filter(Boolean).join(' ');
      const existente = obra.temporadas.find((t) => norm(t.nombre || obra.nombre) === norm(nombreEntrada));
      if (existente?.temporada_emision && existente.temporada_emision !== nombre) {
        return aviso(`«${nombreEntrada}» ya está en ${existente.temporada_emision}. Escribe otra temporada en el campo opcional.`, true);
      }
      aviso('Buscando la ficha en AniList…');
      // la sugerencia que marcaste; si escribiste el nombre a mano, la coincidencia más cercana
      const ficha = sugerencia
        ? { datos: await API.datosDeFicha(sugerencia, 'anime'), parcial: false }
        : await API.fichaCompleta(titulo, 'anime', { entrada: entrada.value.trim() });
      // solo rellena huecos: no pisa lo que la entrada ya tuviera
      const relleno = Object.fromEntries(Object.entries(ficha?.datos || {})
        .filter(([k]) => !existente?.[k] || existente[k] === '?'));
      const totalPrevio = existente?.episodios !== '?' && existente?.episodios;
      await API.guardarTemporada(obra.id, {
        ...relleno,
        id: existente?.id, nombre: nombreEntrada, tipo: existente?.tipo || relleno.tipo || 'Anime',
        // añadirlo desde aquí es planificarlo
        ...(existente?.temporada === API.SIN_PLANIFICAR ? { temporada: '' } : {}),
        // la temporada y el día son los que has elegido en el calendario
        temporada_emision: nombre, dia_emision: dia.value, progreso: progreso.value,
        episodios: (total !== '?' && total) || totalPrevio || relleno.episodios || '?',
        episodios_vistos: Number(existente?.episodios_vistos) || 0,
      });
      await recargar();
      const otra = sugerencia && ficha.datos.temporada_emision !== nombre && ficha.datos.temporada_emision;
      aviso(`Añadido a la obra «${obra.nombre}».${!ficha ? ' Sin ficha de AniList.' : ficha.parcial ? ' Ficha incompleta: revísala.' : ''}${otra ? ` AniList lo sitúa en ${otra}.` : ''}`);
    } catch (err) {
      if (creada) await API.eliminarObra(creada.id); // no dejar una obra vacía a medias
      aviso(err.message, true);
    } finally {
      boton.disabled = false;
    }
  };

  await recargar();
})();
