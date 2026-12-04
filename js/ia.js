(async function () {
  const { $, esc, portada, aviso } = UI;
  const mensajes = $('#mensajes');
  const estado = { buscar_en: 'pendientes', formato: 'ambos' };

  const SUGERENCIAS = [
    'Recomiéndame algo romántico',
    'Quiero reírme un rato',
    'Algo para llorar',
    'Acción y aventura',
    'Sorpréndeme',
  ];

  // todas a la vez; si una falla, las demás siguen
  async function completarPortadas(tarjetas) {
    await Promise.all(tarjetas.filter((t) => !t.portada).map(async (t) => {
      try {
        const ficha = await API.buscarFicha(t.titulo, t.tipo_obra);
        if (!ficha) return;
        t.portada = ficha.portada;
        t.genero = ficha.genero;
        t.episodios = ficha.episodios;
        t.sinopsis = ficha.sinopsis.slice(0, 300);
        if (ficha.genero) t.detalle = [ficha.genero, t.detalle].filter(Boolean).join(' · ');
      } catch (err) {
        console.warn(`[AniList] ${t.titulo}: ${err.message}`);
      }
    }));
  }

  function activarSegmentos(id, clave) {
    const caja = $(id);
    caja.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-valor]');
      if (!b) return;
      estado[clave] = b.dataset.valor;
      caja.querySelectorAll('button').forEach((x) => x.classList.toggle('activo', x === b));
    });
  }
  activarSegmentos('#buscarEn', 'buscar_en');
  activarSegmentos('#formato', 'formato');

  $('#sugerencias').innerHTML = SUGERENCIAS.map((s) => `<button type="button">${esc(s)}</button>`).join('');
  $('#sugerencias').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (b) enviar(b.textContent);
  });

  function burbuja(quien, texto, tarjetas = []) {
    const d = document.createElement('div');
    d.className = 'msg ' + quien;
    d.innerHTML = `<p>${esc(texto)}</p>` + tarjetas.map((t, idx) => `
      <div class="tarjeta-ia">
        ${portada(t.portada, t.titulo)}
        <div class="tarjeta-ia-info">
          <strong>${esc(t.titulo)}</strong>
          <span>${esc(t.tipo_obra === 'manga' ? 'Manga' : 'Anime')} · ${esc(t.detalle)}</span>
          ${t.es_nuevo ? `<button type="button" class="btn ghost btn-add-ia" data-idx="${idx}">+ Añadir a Pendientes</button>` : ''}
        </div>
      </div>`).join('');

    d.querySelectorAll('.btn-add-ia').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const item = tarjetas[Number(btn.dataset.idx)];
        if (!item) return;
        btn.disabled = true;
        btn.textContent = 'Guardando...';
        try {
          const obra = await API.guardarObra({
            nombre: item.titulo,
            tipo_obra: item.tipo_obra === 'manga' ? 'manga' : 'anime',
            progreso_base: 'Pendiente',
          });
          await API.guardarTemporada(obra.id, {
            nombre: item.titulo,
            genero: item.genero || '',
            episodios: item.episodios || '',
            sinopsis: item.sinopsis || '',
            portada: item.portada || '',
            progreso: 'Pendiente',
          });
          btn.textContent = '✓ Añadido';
          aviso(`«${item.titulo}» añadido a Pendientes.`);
        } catch (err) {
          btn.disabled = false;
          btn.textContent = '+ Añadir a Pendientes';
          aviso(err.message || 'No se pudo añadir.', true);
        }
      });
    });

    mensajes.appendChild(d);
    mensajes.scrollTop = mensajes.scrollHeight;
    return d;
  }

  burbuja('bot', '¡Hola! ¿Qué te apetece ver o leer hoy?');

  async function enviar(texto) {
    texto = texto.trim();
    if (!texto) return;
    burbuja('yo', texto);
    const pensando = burbuja('bot', 'Pensando…');
    try {
      const r = await API.consultarIA({ mensaje: texto, ...estado });
      await completarPortadas(r.tarjetas || []);
      pensando.remove();
      burbuja('bot', r.texto, r.tarjetas || []);
    } catch (err) {
      pensando.remove();
      aviso(err.message, true);
    }
  }

  $('#formChat').addEventListener('submit', (e) => {
    e.preventDefault();
    const inp = $('#texto');
    const v = inp.value;
    inp.value = '';
    enviar(v);
  });
})();