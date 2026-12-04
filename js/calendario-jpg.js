/* Genera con <canvas> la imagen «TEMPORADA …» del calendario (no toca datos) */
(function () {
  'use strict';

  const TINTA = '#222e3e', ROJO = '#c62f4b', ROJO_FECHA = '#d11f1f', FONDO = '#f3f5f9';
  const TITULAR = "Anton, 'Bebas Neue', Oswald, Impact, 'Arial Narrow', sans-serif";
  const TEXTO = "Barlow, Inter, Arial, sans-serif";
  const ANCHO_COL = 244, ANCHO = 148, ALTO = 220, MARGEN = 28, Y_DIAS = 156, ALTO_DIAS = 100, POR_COLUMNA = 4;
  const FECHA = /(\d{1,2} (?:Ene|Feb|Mar|Abr|May|Jun|Jul|Ago|Sept?|Oct|Nov|Dic)[a-z]*)/i;

  /* null si no se puede usar la imagen sin «contaminar» el canvas */
  const cargar = (src) => new Promise((ok) => {
    if (!src) return ok(null);
    const img = new Image();
    if (!src.startsWith('data:')) img.crossOrigin = 'anonymous';
    img.onload = () => ok(img);
    img.onerror = () => ok(null);
    img.src = src;
  });

  function partir(ctx, texto, ancho) {
    const lineas = [];
    let linea = '';
    // una fecha como «20 Nov» no se separa en dos líneas
    texto.split(FECHA).flatMap((trozo, i) => (i % 2 ? [trozo] : trozo.split(' '))).filter(Boolean).forEach((palabra) => {
      const pegado = linea && /^[)\].,:]/.test(palabra);
      const prueba = linea ? linea + (pegado || linea.endsWith('(') ? '' : ' ') + palabra : palabra;
      if (ctx.measureText(prueba).width <= ancho) { linea = prueba; return; }
      if (linea) lineas.push(linea);
      linea = palabra;
      while (ctx.measureText(linea).width > ancho) { // palabra más ancha que la columna
        let n = linea.length - 1;
        while (n > 1 && ctx.measureText(linea.slice(0, n)).width > ancho) n--;
        lineas.push(linea.slice(0, n));
        linea = linea.slice(n);
      }
    });
    if (linea) lineas.push(linea);
    return lineas;
  }

  /* línea centrada, con las fechas en rojo */
  function escribir(ctx, linea, centro, y) {
    const trozos = linea.split(FECHA);
    let x = centro - ctx.measureText(linea).width / 2;
    ctx.textAlign = 'left';
    trozos.forEach((trozo, i) => {
      ctx.fillStyle = i % 2 ? ROJO_FECHA : '#000';
      ctx.fillText(trozo, x, y);
      x += ctx.measureText(trozo).width;
    });
  }

  function dibujarPortada(ctx, img, titulo, x, y) {
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(x + 10, y);
    ctx.arcTo(x + ANCHO, y, x + ANCHO, y + ALTO, 10);
    ctx.arcTo(x + ANCHO, y + ALTO, x, y + ALTO, 10);
    ctx.arcTo(x, y + ALTO, x, y, 10);
    ctx.arcTo(x, y, x + ANCHO, y, 10);
    ctx.closePath();
    ctx.clip();
    if (img) { // recorte centrado, como object-fit: cover
      const escala = Math.max(ANCHO / img.width, ALTO / img.height);
      const w = ANCHO / escala, h = ALTO / escala;
      ctx.drawImage(img, (img.width - w) / 2, (img.height - h) / 2, w, h, x, y, ANCHO, ALTO);
    } else {
      ctx.fillStyle = '#c9d0dc';
      ctx.fillRect(x, y, ANCHO, ALTO);
      ctx.fillStyle = '#fff';
      ctx.textAlign = 'center';
      ctx.font = `bold 72px ${TEXTO}`;
      ctx.fillText((titulo[0] || '?').toUpperCase(), x + ANCHO / 2, y + ALTO / 2 + 26);
    }
    ctx.restore();
  }

  async function dibujar(temporada, dias, items) {
    if (document.fonts) await document.fonts.ready;
    const imagenes = await Promise.all(items.map((i) => cargar(i.portada)));
    const fallidas = items.filter((it, i) => it.portada && !imagenes[i]).length;
    const lienzo = document.createElement('canvas');
    let ctx = lienzo.getContext('2d');
    ctx.font = `bold 18px ${TEXTO}`;

    // cada día ocupa una subcolumna por cada POR_COLUMNA animes
    const columnas = dias.map((dia) => {
      const lista = items.map((it, i) => ({ ...it, img: imagenes[i], lineas: partir(ctx, it.titulo, ANCHO_COL - 22) }))
        .filter((it) => it.dia === dia);
      const n = Math.max(1, Math.ceil(lista.length / POR_COLUMNA));
      const porSub = Math.ceil(lista.length / n);
      const subs = Array.from({ length: n }, (_, k) => lista.slice(k * porSub, (k + 1) * porSub));
      return { dia, subs, ancho: n * ANCHO_COL };
    });
    const altoDe = (it) => ALTO + it.lineas.length * 21 + 24;
    const alturaMax = Math.max(660, ...columnas.flatMap((c) => c.subs.map((s) => s.reduce((h, it) => h + altoDe(it), 0))));
    const anchoTotal = MARGEN * 2 + columnas.reduce((w, c) => w + c.ancho, 0);
    const yTarjetas = Y_DIAS + ALTO_DIAS + 35;
    const altoTotal = yTarjetas + alturaMax + 30;

    lienzo.width = anchoTotal;
    lienzo.height = altoTotal;
    ctx = lienzo.getContext('2d');
    ctx.fillStyle = FONDO;
    ctx.fillRect(0, 0, anchoTotal, altoTotal);

    const [estacion, anio] = temporada.toUpperCase().split(' ');
    const titulo = `TEMPORADA ${estacion} `;
    ctx.font = `bold 108px ${TITULAR}`;
    ctx.textBaseline = 'alphabetic';
    ctx.textAlign = 'left';
    ctx.fillStyle = TINTA;
    ctx.fillText(titulo, MARGEN, 132);
    ctx.fillStyle = ROJO;
    ctx.fillText(anio, MARGEN + ctx.measureText(titulo).width, 132);

    let x = MARGEN;
    columnas.forEach((c, i) => {
      ctx.fillStyle = TINTA;
      ctx.fillRect(x + 8, Y_DIAS, c.ancho - 16, ALTO_DIAS);
      ctx.fillStyle = '#fff';
      ctx.textAlign = 'center';
      ctx.font = `38px ${TEXTO}`;
      ctx.fillText(c.dia, x + c.ancho / 2, Y_DIAS + 64);
      if (i) {
        ctx.fillStyle = TINTA;
        ctx.fillRect(x - 1, Y_DIAS, 2, altoTotal - Y_DIAS - 20);
      }
      c.subs.forEach((sub, k) => {
        const centro = x + k * ANCHO_COL + ANCHO_COL / 2;
        let y = yTarjetas;
        sub.forEach((it) => {
          dibujarPortada(ctx, it.img, it.titulo, centro - ANCHO / 2, y);
          ctx.font = `bold 18px ${TEXTO}`;
          it.lineas.forEach((l, n) => escribir(ctx, l, centro, y + ALTO + 21 + n * 21));
          y += altoDe(it);
        });
      });
      x += c.ancho;
    });
    return { lienzo, fallidas };
  }

  async function descargar(temporada, dias, items) {
    const { lienzo, fallidas } = await dibujar(temporada, dias, items);
    const blob = await new Promise((ok) => lienzo.toBlob(ok, 'image/jpeg', 0.93));
    if (!blob) throw new Error('El navegador no pudo generar la imagen.');
    const url = URL.createObjectURL(blob);
    const a = Object.assign(document.createElement('a'), { href: url, download: `temporada_${temporada.replace(' ', '_')}.jpg` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return fallidas;
  }

  window.CalendarioJPG = { descargar };
})();
