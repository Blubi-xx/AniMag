(function () {
  const { $, esc, portada, aviso } = UI;
  const filtros = { buscarEn: 'pendientes', formato: 'ambos' };
  const mensajes = $('#mensajes');
  let ocupado = false;

  ['buscarEn', 'formato'].forEach((id) => {
    $(`#${id}`).onclick = (e) => {
      if (!e.target.dataset.valor) return;
      filtros[id] = e.target.dataset.valor;
      $(`#${id}`).querySelectorAll('button').forEach((b) => b.classList.toggle('activo', b === e.target));
    };
  });

  function burbuja(html, mia = false) {
    const d = document.createElement('div');
    d.className = 'msg' + (mia ? ' yo' : '');
    d.innerHTML = html;
    mensajes.appendChild(d);
    mensajes.scrollTop = mensajes.scrollHeight;
    return d;
  }

  const tarjeta = (c) => {
    const etiqueta = c.obra_id ? 'a' : 'div';
    const href = c.obra_id ? `href="temporadas.html?obra=${encodeURIComponent(c.obra_id)}"` : '';
    return `<${etiqueta} class="recomendacion" ${href}>${portada(c.portada, c.titulo)}
      <span><strong>${esc(c.titulo)}</strong><small>${c.tipo_obra === 'anime' ? 'Anime' : 'Manga'} · ${esc(c.detalle)}</small></span></${etiqueta}>`;
  };

  async function enviar(mensaje) {
    if (ocupado || !mensaje.trim()) return;
    ocupado = true;
    $('#enviar').disabled = true;
    burbuja(esc(mensaje), true);
    const espera = burbuja('<span class="suave">Pensando…</span>');
    try {
      const r = await API.consultarIA({ mensaje, buscar_en: filtros.buscarEn, formato: filtros.formato });
      espera.innerHTML = `${esc(r.texto)}${(r.tarjetas || []).map(tarjeta).join('')}`;
      mensajes.scrollTop = mensajes.scrollHeight;
    } catch (err) {
      espera.remove();
      aviso(err.message, true);
    } finally {
      ocupado = false;
      $('#enviar').disabled = false;
    }
  }

  $('#sugerencias').innerHTML = ['Recomiéndame algo romántico', 'Quiero reírme un rato', 'Algo para llorar', 'Acción y aventura', 'Sorpréndeme']
    .map((s) => `<button class="btn ghost">${s}</button>`).join('');
  $('#sugerencias').onclick = (e) => { if (e.target.tagName === 'BUTTON') enviar(e.target.textContent); };
  $('#formChat').onsubmit = (e) => {
    e.preventDefault();
    if (ocupado) return;
    const texto = $('#texto').value;
    $('#texto').value = '';
    enviar(texto);
  };

  burbuja('¡Hola! Soy Animag IA (por ahora en modo de prueba). ¿Qué te apetece ver o leer?');
})();
