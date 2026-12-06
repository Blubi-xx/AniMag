/* Desplegable «Etiqueta: valor» con lista propia (el <select> nativo no deja darle este estilo). */
(function () {
  'use strict';
  const abiertos = new Set();

  window.crearDesplegable = function (caja, { etiqueta, alCambiar }) {
    const { esc } = UI;
    caja.classList.add('filtro');
    caja.innerHTML = `
      <button type="button" class="filtro-boton" aria-haspopup="listbox" aria-expanded="false">
        <span>${esc(etiqueta)}:</span> <strong></strong></button>
      <div class="filtro-lista" role="listbox" aria-label="${esc(etiqueta)}" hidden></div>`;
    const boton = caja.querySelector('.filtro-boton');
    const lista = caja.querySelector('.filtro-lista');
    let opciones = [];
    let valor = '';

    const marcar = () => {
      caja.querySelector('strong').textContent = opciones.find((o) => o.valor === valor)?.texto || 'Seleccionar';
      lista.querySelectorAll('button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.valor === valor)));
    };
    const cerrar = () => { lista.hidden = true; boton.setAttribute('aria-expanded', 'false'); abiertos.delete(cerrar); };
    const abrir = () => {
      abiertos.forEach((c) => c());
      lista.hidden = false;
      boton.setAttribute('aria-expanded', 'true');
      abiertos.add(cerrar);
      const actual = lista.querySelector('[aria-selected="true"]');
      actual?.focus({ preventScroll: true });
      lista.scrollTop = actual ? Math.max(0, actual.offsetTop - 80) : 0;
    };

    boton.addEventListener('click', () => (lista.hidden ? abrir() : cerrar()));
    lista.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      valor = b.dataset.valor;
      marcar();
      cerrar();
      boton.focus();
      alCambiar(valor);
    });
    caja.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { cerrar(); boton.focus(); return; }
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
      e.preventDefault();
      if (lista.hidden) return abrir();
      const items = [...lista.querySelectorAll('button')];
      const i = items.indexOf(document.activeElement);
      const destino = { Home: 0, End: items.length - 1, ArrowDown: Math.min(i + 1, items.length - 1), ArrowUp: Math.max(i - 1, 0) }[e.key];
      items[destino].focus();
    });
    document.addEventListener('click', (e) => { if (!caja.contains(e.target)) cerrar(); });
    caja.addEventListener('focusout', (e) => { if (e.relatedTarget && !caja.contains(e.relatedTarget)) cerrar(); });

    return {
      /* opciones: [{ valor, texto }]; devuelve el valor que queda elegido */
      poner(nuevas, elegido = valor) {
        opciones = [{ valor: '', texto: 'Seleccionar' }, ...nuevas];
        valor = opciones.some((o) => o.valor === elegido) ? elegido : '';
        lista.innerHTML = opciones.map((o) => `<button type="button" role="option" data-valor="${esc(o.valor)}">${esc(o.texto)}</button>`).join('');
        marcar();
        return valor;
      },
    };
  };
})();
