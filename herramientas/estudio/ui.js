// La interfaz del estudio. Repinta todo desde el servidor: lo único que
// recuerda el navegador es por dónde iba, así que cerrar la pestaña, un corte
// de luz o reiniciar el servicio no pierden nada.
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const PID = document.body.dataset.proyecto;
  const BASE = '/p/' + encodeURIComponent(PID);
  const movil = () => matchMedia('(max-width: 900px)').matches;
  const mensajes = $('#mensajes');

  let estado = null;
  let ultimoN = 0;
  let vista = 'conversacion';
  let focoPendiente = null;
  let contestando = null;
  let sinLeer = 0;
  let firmaMenu = '';
  let firmaRapidas = '';
  const cajas = {};      // turno → la caja «trabajando» de ese turno
  const tarjetas = {};   // n → { ev, el }
  const avisos = [];     // avisos con botones que dependen del estado

  // Los cuatro dibujos del inicio, del prototipo.
  const DIBUJO = {
    web: '<svg viewBox="0 0 64 46" aria-hidden="true"><rect x="4" y="5" width="56" height="34" rx="4" fill="var(--azul-suave)" stroke="var(--azul)" stroke-width="2"/><rect x="4" y="5" width="56" height="7" rx="3" fill="var(--azul)"/><rect x="24" y="39" width="16" height="4" fill="var(--azul)"/></svg>',
    movil: '<svg viewBox="0 0 64 46" aria-hidden="true"><rect x="21" y="2" width="22" height="42" rx="5" fill="var(--lila-suave)" stroke="var(--lila)" stroke-width="2"/><rect x="28" y="5" width="8" height="2.5" rx="1" fill="var(--lila)"/></svg>',
    ambas: '<svg viewBox="0 0 64 46" aria-hidden="true"><rect x="2" y="6" width="44" height="28" rx="4" fill="var(--azul-suave)" stroke="var(--azul)" stroke-width="2"/><rect x="18" y="34" width="12" height="4" fill="var(--azul)"/><rect x="42" y="14" width="18" height="30" rx="4" fill="var(--lila-suave)" stroke="var(--lila)" stroke-width="2"/></svg>',
    interna: '<svg viewBox="0 0 64 46" aria-hidden="true"><rect x="4" y="5" width="56" height="36" rx="4" fill="var(--acento-suave)" stroke="var(--acento)" stroke-width="2"/><rect x="12" y="26" width="7" height="10" fill="var(--acento)"/><rect x="23" y="19" width="7" height="17" fill="var(--acento)"/><rect x="34" y="14" width="7" height="22" fill="var(--acento)"/><rect x="45" y="22" width="7" height="14" fill="var(--acento)"/></svg>',
  };
  const ETAPAS = [['definir', 'Definirlo y dibujarlo'], ['maqueta', 'Maqueta para probar'], ['construir', 'Construido y probado'], ['cierre', 'Tu revisión y cierre']];
  const RAPIDAS = {
    inicio: ['No sé cuál elegir', 'Explícamelo más simple', '¿Qué pasa después?'],
    trabajo: ['Ya lo revisé, se ve bien', 'Explícamelo más simple', '¿Qué me falta por revisar?'],
  };
  const ICONO = { aprueba: '✓', elige: '★', comenta: '💬' };

  function fugaz(t) {
    const f = $('#fugaz'); f.textContent = t; f.classList.add('ver');
    clearTimeout(f._t); f._t = setTimeout(() => f.classList.remove('ver'), 2400);
  }
  const hora = (t) => (t || '').slice(11, 16);
  const minuscula = (t) => (t ? t.charAt(0).toLowerCase() + t.slice(1) : '');
  const iniciales = (n) => (n || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '✦';

  async function api(ruta, datos) {
    const op = datos === undefined ? { cache: 'no-store' }
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) };
    const r = await fetch(BASE + ruta, op);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status);
    return j;
  }

  // ── texto de Claude: un markdown mínimo, sin meter su texto como HTML ──
  function enLinea(el, t) {
    t = t.replace(/^#{1,6}\s+/, '');
    const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    let i = 0, m;
    while ((m = re.exec(t))) {
      if (m.index > i) el.append(t.slice(i, m.index));
      const x = document.createElement(m[0][0] === '`' ? 'code' : 'b');
      x.textContent = m[0][0] === '`' ? m[0].slice(1, -1) : m[0].slice(2, -2);
      el.appendChild(x); i = m.index + m[0].length;
    }
    if (i < t.length) el.append(t.slice(i));
  }
  function textoRico(el, texto) {
    for (const bloque of String(texto).split(/\n{2,}/)) {
      const lineas = bloque.split('\n').filter((l) => l.trim());
      if (!lineas.length) continue;
      if (lineas.every((l) => /^\s*([-*•]|\d+[.)])\s+/.test(l))) {
        const ul = document.createElement('ul');
        for (const l of lineas) { const li = document.createElement('li'); enLinea(li, l.replace(/^\s*([-*•]|\d+[.)])\s+/, '')); ul.appendChild(li); }
        el.appendChild(ul);
      } else {
        const p = document.createElement('p');
        lineas.forEach((l, k) => { if (k) p.appendChild(document.createElement('br')); enLinea(p, l); });
        el.appendChild(p);
      }
    }
  }

  // ── la conversación ──
  function alFinal() { mensajes.scrollTop = mensajes.scrollHeight; }
  function nuevoMsg(clase) { const m = document.createElement('div'); m.className = 'msg ' + clase; mensajes.appendChild(m); return m; }
  // Un estado a la vez: lo que estaba en marcha queda como hecho, y el turno
  // anterior, como respondido.
  function cerrarEstados() {
    $$('.trabajando:not(.acabado)', mensajes).forEach((x) => {
      x.classList.add('acabado');
      const s = x.firstChild; s.textContent = s.textContent.replace(/^⚙️ /, '✓ ');
    });
    $$('.tu-turno:not(.respondido)', mensajes).forEach((x) => x.classList.add('respondido'));
  }

  function pintarTexto(ev) {
    if (ev.quien === 'tu') {
      cerrarEstados();
      const m = nuevoMsg('tu');
      m.innerHTML = '<div class="burbuja"></div><div class="cuando"></div>';
      $('.burbuja', m).textContent = ev.texto;
      if (!ev.texto) $('.burbuja', m).remove();
      $('.cuando', m).textContent = 'Tú · ' + hora(ev.t) + (ev.donde ? ' · en «' + ev.donde + '»' : '');
      if (Array.isArray(ev.adjuntos) && ev.adjuntos.length) pintarFotos(m, ev.adjuntos, ev.transcritos, ev.originales);
      resolverServidor(ev.texto);
    } else if (ev.quien === 'sistema') {
      nuevoMsg('sistema').textContent = ev.texto;
    } else {
      const m = nuevoMsg('claude');
      m.innerHTML = '<div class="burbuja"></div><div class="cuando"></div>';
      textoRico($('.burbuja', m), ev.texto);
      $('.cuando', m).textContent = 'Claude · ' + hora(ev.t);
    }
  }

  function pintarTrabajando(ev) {
    let caja = cajas[ev.turno];
    if (!caja) {
      cerrarEstados();
      const m = nuevoMsg('claude');
      m.innerHTML = '<div class="trabajando"><span></span><div class="progreso"><i></i></div><div class="pasos"></div></div>';
      caja = cajas[ev.turno] = $('.trabajando', m);
      caja.pasos = [];
    } else {
      // No se repite una caja por herramienta: la misma se actualiza y baja.
      mensajes.appendChild(caja.parentNode);
      // Lo que ya hizo, debajo y en tenue: que se vea que avanza (27-nov).
      const previo = caja.firstChild.textContent.replace(/^(⚙️|✓) /, '');
      if (previo && previo !== 'Pensando' && previo !== ev.texto && caja.pasos[caja.pasos.length - 1] !== previo) caja.pasos.push(previo);
      $('.pasos', caja).textContent = caja.pasos.slice(-3).map((x) => '✓ ' + x).join(' · ');
    }
    caja.firstChild.textContent = (caja.classList.contains('acabado') ? '✓ ' : '⚙️ ') + ev.texto;
  }

  function pintarEsperando(ev) {
    cerrarEstados();
    const m = nuevoMsg('claude');
    m.innerHTML = '<div class="tu-turno"><span class="respira"></span><span><b>Te toca:</b> <span></span></span></div>';
    $('.tu-turno > span:last-child > span', m).textContent = ev.texto;
  }

  function pintarTarjeta(ev) {
    const m = nuevoMsg('claude');
    const c = document.createElement('div');
    c.className = 'revisa' + (ev.tipo === 'decide' ? ' decide' : '');
    c.innerHTML = '<span class="que"></span><span class="t"></span><span class="d"></span><div class="fila"></div>';
    $('.que', c).textContent = ev.que || (ev.tipo === 'decide' ? 'Decide' : 'Revisa');
    $('.t', c).textContent = ev.titulo || '';
    $('.d', c).textContent = ev.texto || '';
    const fila = $('.fila', c);
    if (ev.pagina) {
      const b = document.createElement('button'); b.className = 'ir-a';
      b.textContent = ev.boton || (ev.tipo === 'decide' ? 'Decidir →' : 'Revisar →');
      b.onclick = () => llevar(ev.pagina, ev.foco);
      fila.appendChild(b);
    }
    if (ev.opciones && ev.opciones.length) {
      for (const o of ev.opciones) {
        const b = document.createElement('button'); b.className = 'boton opcion-chat'; b.textContent = o.titulo;
        b.onclick = () => elegirEnTarjeta(ev, [o.titulo], c);
        fila.appendChild(b);
      }
    } else if (!ev.pagina) {
      const b = document.createElement('button'); b.className = 'ir-a resolver';
      if (ev.tipo === 'revisa') {
        b.textContent = 'Lo vi ✓';
        b.onclick = () => contestarTarjeta(ev.n, 'aprueba', 'Lo vi, está bien');
      } else {
        b.textContent = 'Contestar ↓';
        b.onclick = () => empezarAContestar(ev);
      }
      fila.appendChild(b);
    }
    if (!fila.children.length) fila.remove();
    m.appendChild(c);
    tarjetas[ev.n] = { ev, el: c };
  }

  function pintarEleccion(ev) {
    const m = nuevoMsg('claude');
    const c = document.createElement('div'); c.className = 'eleccion';
    c.innerHTML = '<span class="que"></span><span class="t"></span>';
    $('.que', c).textContent = ev.que || (ev.varias ? 'Elige · varias' : 'Elige');
    $('.t', c).textContent = ev.titulo || '';
    if (ev.texto) { const d = document.createElement('span'); d.className = 'd'; d.textContent = ev.texto; c.appendChild(d); }
    const conDibujo = (ev.opciones || []).some((o) => o.dibujo && DIBUJO[o.dibujo]);
    const ops = document.createElement('div'); ops.className = conDibujo ? 'ops' : 'chips-ops';
    for (const o of ev.opciones || []) {
      const b = document.createElement('button');
      b.dataset.valor = o.id || o.titulo;
      if (conDibujo) {
        b.innerHTML = (DIBUJO[o.dibujo] || '') + '<b></b><small></small>';
        $('b', b).textContent = o.titulo; $('small', b).textContent = o.texto || '';
      } else b.textContent = o.titulo;
      b.onclick = () => {
        if (ev.varias) { b.classList.toggle('on'); return; }
        elegirEnTarjeta(ev, [b.dataset.valor], c);
      };
      ops.appendChild(b);
    }
    c.appendChild(ops);
    if (ev.varias) {
      const listo = document.createElement('button'); listo.className = 'cta listo'; listo.textContent = 'Listo';
      listo.onclick = () => {
        const sel = $$('.chips-ops .on', c).map((x) => x.dataset.valor);
        if (!sel.length) { fugaz('Marca al menos una'); return; }
        elegirEnTarjeta(ev, sel, c);
      };
      c.appendChild(listo);
    }
    m.appendChild(c);
    tarjetas[ev.n] = { ev, el: c };
  }

  function pintarCorte(ev) {
    const c = document.createElement('div'); c.className = 'corte'; c.textContent = ev.texto || '🗜️ Conversación compactada';
    mensajes.appendChild(c);
    if (ev.resumen) {
      const m = nuevoMsg('claude');
      m.innerHTML = '<div class="burbuja"><details class="recuerdo"><summary>Guardé un resumen de lo decidido. Ver qué recuerdo</summary><div></div></details></div>';
      $('.recuerdo div', m).textContent = ev.resumen;
    }
  }

  function pintarAviso(ev) {
    // El mismo aviso seguido no se repite: se cuenta (×5 se veía como cinco cajas, 29-nov).
    const clave = (ev.texto || '') + '\u0000' + (ev.permiso || '');
    const ultimo = mensajes.lastElementChild;
    const previo = ultimo && ultimo.querySelector(':scope > .aviso-chat');
    if (ev.clase !== 'compactar' && !ev.retomar && previo && previo.dataset.clave === clave) {
      const n = (+previo.dataset.veces || 1) + 1; previo.dataset.veces = n;
      let v = previo.querySelector('.veces');
      if (!v) { v = document.createElement('span'); v.className = 'veces'; previo.appendChild(v); }
      v.textContent = '×' + n + ' (lo pidió ' + n + ' veces)';
      return;
    }
    const m = nuevoMsg('claude');
    if (ev.clase === 'compactar') {
      const c = document.createElement('div'); c.className = 'revisa decide sugiere-compactar';
      c.innerHTML = '<span class="que">Sugerencia · memoria</span><span class="t"></span><span class="d"></span><div class="fila"><button class="ir-a">🗜️ Compactar ahora</button><button class="boton">Más tarde</button></div>';
      $('.t', c).textContent = ev.titulo || ''; $('.d', c).textContent = ev.texto || '';
      $('.ir-a', c).onclick = () => api('/api/compactar', {}).then(() => { fugaz('Compactando la conversación'); sondear(); }).catch((e) => fugaz(e.message));
      $('.boton', c).onclick = () => api('/api/compactar', { mas_tarde: true }).then(() => { fugaz('Te lo vuelvo a sugerir más adelante'); sondear(); });
      m.appendChild(c);
      avisos.push({ ev, fila: $('.fila', c), activo: () => estado && estado.compactar_pendiente === ev.n });
      return;
    }
    const c = document.createElement('div'); c.className = 'aviso-chat'; c.dataset.clave = clave;
    const t = document.createElement('span'); t.textContent = ev.texto; c.appendChild(t);
    if (ev.permiso) {
      // La orden exacta, y un botón que la concede sólo en este proyecto.
      const o = document.createElement('code'); o.className = 'orden-permiso'; o.textContent = ev.permiso; c.appendChild(o);
      const b = document.createElement('button'); b.className = 'ir-a'; b.textContent = 'Permitir';
      b.onclick = () => { b.disabled = true; api('/api/permitir', { orden: ev.permiso }).then(() => { fugaz('Permitido: Claude lo intenta otra vez'); sondear(); }).catch((e) => { b.disabled = false; fugaz(e.message); }); };
      c.appendChild(b);
      // Sin pedir permiso no hace falta: lo que se negó entonces es de lo prohibido siempre.
      avisos.push({ ev, fila: b, activo: () => estado && !estado.sin_permisos && !(estado.permitidos || []).includes(ev.permiso) });
    }
    if (ev.retomar) {
      const b = document.createElement('button'); b.className = 'ir-a'; b.textContent = '↻ Retomar';
      b.onclick = () => { b.disabled = true; api('/api/retomar', {}).then(sondear).catch((e) => { b.disabled = false; fugaz(e.message); }); };
      c.appendChild(b);
      avisos.push({ ev, fila: b, activo: () => estado && estado.interrumpido && ev === ultimoRetomar() });
    }
    m.appendChild(c);
  }
  function ultimoRetomar() { const r = avisos.filter((a) => a.ev.retomar); return r.length ? r[r.length - 1].ev : null; }

  function pintar(ev) {
    ({ texto: pintarTexto, revisa: pintarTarjeta, decide: pintarTarjeta, elige: pintarEleccion, trabajando: pintarTrabajando,
      esperando: pintarEsperando, corte: pintarCorte, aviso: pintarAviso,
      servidor: pintarServidor, valor: pintarValor, publicada: pintarPublicada, copias: pintarCopias,
      confirmar: pintarConfirmar }[ev.tipo] || (() => {}))(ev);
    if (primeraCargaHecha) vozOyeEvento(ev);
    if (ev.quien !== 'tu' && ev.tipo !== 'trabajando' && !document.body.classList.contains('en-conversacion') && !$('#charla').classList.contains('abierta') && primeraCargaHecha) {
      sinLeer++; $('#sin-leer').textContent = sinLeer; $('#sin-leer').hidden = false;
    }
  }

  // ── contestar ──
  function elegirEnTarjeta(ev, valores, el) {
    $$('button', el).forEach((x) => { x.disabled = true; x.classList.toggle('elegida', valores.includes(x.dataset.valor || x.textContent)); });
    contestarTarjeta(ev.n, 'elige', valores.join(', ')).catch(() => $$('button', el).forEach((x) => { x.disabled = false; }));
  }
  function contestarTarjeta(n, accion, texto) {
    return api('/api/respuesta', { tarjeta: n, accion, texto }).then(() => { fugaz('Apuntado para Claude'); sondear(); })
      .catch((e) => { fugaz('No se pudo: ' + e.message); throw e; });
  }
  function empezarAContestar(ev) {
    contestando = ev;
    const c = $('#contestando'); c.hidden = false; $('span', c).textContent = 'Contestando a «' + (ev.titulo || '') + '»';
    if (movil() && !document.body.classList.contains('en-conversacion')) $('#charla').classList.add('abierta');
    $('#caja').focus();
  }
  $('#dejar-contestar').onclick = () => { contestando = null; $('#contestando').hidden = true; };

  // ── lo que adjunta para Claude: pegar, soltar o 📎. Se sube al mandar, y el
  // servidor lo vuelve a mirar por dentro: esto sólo avisa antes. Un audio o
  // un vídeo lo pasa a texto el hub al subirlo (C-0525): Claude no oye ni ve
  // vídeos. Cualquier otro archivo (un .md, un .zip, un PDF) va tal cual y
  // Claude lo abre (C-0528). ──
  const TIPOS_IMG = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'];
  const MAX_POR_MENSAJE = 6;
  // Desde 100 MB se pregunta antes (tarda); más de 2 GB no se sube de una vez.
  const AVISO_ARCHIVO = 100 * 1024 * 1024, TOPE_ARCHIVO = 2 * 1024 * 1024 * 1024;
  const esAudio = (f) => /^audio\//.test(f.type || '') || /\.(opus|ogg|oga|m4a|mp3|wav|aac)$/i.test(f.name || '');
  const esImagen = (f) => TIPOS_IMG.includes(f.type) || (!f.type && /\.(png|jpe?g|webp|gif)$/i.test(f.name || ''));
  const esVideo = (f) => /^video\//.test(f.type || '') || /\.(mp4|mov|m4v)$/i.test(f.name || '');
  const ES_AUDIO_NOMBRE = /\.(ogg|webm|wav|mp3|m4a)$/;
  const ES_IMAGEN_NOMBRE = /\.(png|jpg|webp|gif)$/;
  const ES_VIDEO_NOMBRE = /\.(mp4|mov|m4v)$/;
  const pendientes = [];   // { archivo, url, nombre }: `nombre`, cuando ya subió
  let enviando = false;
  const mb = (b) => (b / 1048576).toFixed(1).replace('.', ',') + ' MB';
  function avisoAdjunto(lineas) {
    const a = $('#aviso-adjunto'); a.classList.remove('subiendo'); a.hidden = !lineas.length; a.textContent = lineas.join(' ');
  }
  function pintarPendientes() {
    const caja = $('#adjuntos'); caja.innerHTML = ''; caja.hidden = !pendientes.length;
    pendientes.forEach((x, i) => {
      const d = document.createElement('div'); d.className = 'adj';
      let img;
      if (x.audio || x.archivo_suelto) {
        d.classList.add('audio');
        const icono = x.audio ? '🎵 ' : (x.video ? '🎬 ' : '📄 ');
        img = document.createElement('span'); img.textContent = icono + (x.archivo.name || 'archivo'); img.title = x.archivo.name || 'archivo';
      } else { img = document.createElement('img'); img.src = x.url; img.alt = x.archivo.name || 'Imagen'; }
      const q = document.createElement('button'); q.type = 'button'; q.className = 'quitar'; q.textContent = '✕';
      q.setAttribute('aria-label', 'Quitar ' + (x.archivo.name || 'la imagen'));
      q.disabled = enviando;
      q.onclick = () => { if (enviando) return; if (x.url) URL.revokeObjectURL(x.url); pendientes.splice(i, 1); avisoAdjunto([]); pintarPendientes(); };
      d.append(img, q); caja.appendChild(d);
    });
  }
  function anadirImagenes(archivos) {
    const malas = [];
    for (const f of archivos) {
      const nombre = '«' + (f.name || 'la imagen pegada') + '»';
      if (pendientes.length >= MAX_POR_MENSAJE) malas.push('Caben ' + MAX_POR_MENSAJE + ' adjuntos por mensaje; ' + nombre + ' se quedó fuera.');
      else if (f.size > TOPE_ARCHIVO) malas.push(nombre + ' pesa ' + mb(f.size) + ': más de 2 GB no se sube de una vez. Pártelo o comprímelo.');
      else if (f.size > AVISO_ARCHIVO) pedirConfirmacion(f);
      else pendientes.push(pendiente(f));
    }
    avisoAdjunto(malas);
    pintarPendientes();
  }
  // Un .md, un .zip, un PDF, un vídeo, un SVG: va tal cual y Claude lo abre.
  // Nunca se pinta aquí: sólo se descarga (C-0528).
  function pendiente(f) {
    if (esAudio(f)) return { archivo: f, url: null, audio: true };
    if (esImagen(f)) return { archivo: f, url: URL.createObjectURL(f) };
    return { archivo: f, url: null, archivo_suelto: true, video: esVideo(f) };
  }
  /* Un archivo de más de 100 MB se adjunta, pero preguntando antes y diciendo
   * lo que cuesta (lo pidió el dueño, C-0528). Sin ventana emergente: una
   * tarjeta encima de la caja, con «Adjuntar igual» y «No». */
  function pedirConfirmacion(f) {
    const caja = $('#confirmar-adjunto');
    const d = document.createElement('div'); d.className = 'grande';
    const p = document.createElement('p');
    p.textContent = '«' + (f.name || 'el archivo') + '» pesa ' + mb(f.size) + '. Subirlo puede tardar varios minutos ' +
      '(no cierres la página mientras sube), ocupa ese espacio en el disco y a Claude le costará más trabajar con él' +
      (esVideo(f) || esAudio(f) ? '; de algo tan grande no se pasa a texto lo que se oye (sólo hasta 25 MB)' : '') + '. ¿Lo adjunto igual?';
    const fila = document.createElement('div'); fila.className = 'fila';
    const si = document.createElement('button'); si.type = 'button'; si.className = 'boton'; si.textContent = 'Adjuntar igual';
    const no = document.createElement('button'); no.type = 'button'; no.className = 'boton'; no.textContent = 'No';
    const cerrar = () => { d.remove(); caja.hidden = !caja.children.length; };
    si.onclick = () => {
      cerrar();
      if (pendientes.length >= MAX_POR_MENSAJE) { avisoAdjunto(['Caben ' + MAX_POR_MENSAJE + ' adjuntos por mensaje; «' + (f.name || 'el archivo') + '» se quedó fuera.']); return; }
      pendientes.push(Object.assign(pendiente(f), { grande: true }));
      pintarPendientes();
    };
    no.onclick = cerrar;
    fila.append(si, no); d.append(p, fila); caja.appendChild(d); caja.hidden = false;
  }
  $('#adjuntar').onclick = () => $('#elegir-imagen').click();
  $('#elegir-imagen').onchange = (e) => { anadirImagenes([...e.target.files]); e.target.value = ''; };
  $('#caja').addEventListener('paste', (e) => {
    const archivos = [...((e.clipboardData && e.clipboardData.files) || [])];
    if (!archivos.length) return;
    // Lo que trae texto (una celda, un trozo de web) se pega como texto, además.
    if (!e.clipboardData.getData('text/plain')) e.preventDefault();
    anadirImagenes(archivos);
  });
  // Soltar en cualquier punto del chat. Fuera de él, el navegador no abre
  // la imagen en lugar del estudio.
  const conArchivos = (e) => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
  const zona = $('#charla-dentro');
  zona.addEventListener('dragover', (e) => { if (conArchivos(e)) { e.preventDefault(); zona.classList.add('soltando'); } });
  zona.addEventListener('dragleave', (e) => { if (!zona.contains(e.relatedTarget)) zona.classList.remove('soltando'); });
  zona.addEventListener('drop', (e) => {
    zona.classList.remove('soltando');
    if (!conArchivos(e)) return;
    e.preventDefault(); e.stopPropagation();
    anadirImagenes([...e.dataTransfer.files]);
  });
  window.addEventListener('dragover', (e) => { if (conArchivos(e)) e.preventDefault(); });
  window.addEventListener('drop', (e) => { if (conArchivos(e)) e.preventDefault(); });

  async function subirImagen(f) {
    // El nombre que traía va aparte: el cuerpo es el archivo en crudo.
    const r = await fetch(BASE + '/api/adjunto?nombre=' + encodeURIComponent(f.name || ''),
                          { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: f });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error('«' + (f.name || 'el archivo') + '»: ' + (j.error || 'HTTP ' + r.status));
    return j;
  }
  function pintarFotos(m, nombres, transcritos, originales) {
    // Lo que no es imagen ni audio: un enlace para bajarlo con el nombre que
    // traía, y de un vídeo, lo que se entendió (C-0528).
    const sueltos = nombres.filter((n) => !ES_AUDIO_NOMBRE.test(n) && !ES_IMAGEN_NOMBRE.test(n));
    if (sueltos.length) {
      const caja = document.createElement('div'); caja.className = 'archivos';
      for (const n of sueltos) {
        const video = ES_VIDEO_NOMBRE.test(n);
        const a = document.createElement('a'); a.href = BASE + '/adjuntos/' + encodeURIComponent(n);
        a.textContent = (video ? '🎬 ' : '📄 ') + ((originales && originales[n]) || n);
        a.setAttribute('download', (originales && originales[n]) || n);
        caja.appendChild(a);
        if (video) {
          const t = transcritos && transcritos[n];
          const d = document.createElement('details'); const s = document.createElement('summary');
          s.textContent = t ? 'Lo que se oye' : 'No se pudo pasar a texto';
          d.appendChild(s);
          if (t) { const p = document.createElement('p'); p.textContent = t; d.appendChild(p); }
          caja.appendChild(d);
        }
      }
      m.insertBefore(caja, $('.cuando', m));
    }
    nombres = nombres.filter((n) => !sueltos.includes(n));
    const audios = nombres.filter((n) => ES_AUDIO_NOMBRE.test(n));
    if (audios.length) {
      const caja = document.createElement('div'); caja.className = 'audios';
      for (const n of audios) {
        const a = document.createElement('audio'); a.controls = true; a.preload = 'none'; a.src = BASE + '/adjuntos/' + encodeURIComponent(n);
        caja.appendChild(a);
        const t = transcritos && transcritos[n];
        const d = document.createElement('details'); const s = document.createElement('summary');
        s.textContent = t ? 'Lo que entendí' : 'No se pudo pasar a texto';
        d.appendChild(s);
        if (t) { const p = document.createElement('p'); p.textContent = t; d.appendChild(p); }
        caja.appendChild(d);
      }
      m.insertBefore(caja, $('.cuando', m));
    }
    nombres = nombres.filter((n) => !ES_AUDIO_NOMBRE.test(n));
    if (!nombres.length) return;
    const fila = document.createElement('div'); fila.className = 'fotos';
    for (const n of nombres) {
      const a = document.createElement('a'); a.href = BASE + '/adjuntos/' + encodeURIComponent(n); a.target = '_blank'; a.rel = 'noopener';
      const img = document.createElement('img'); img.src = a.href; img.alt = 'Imagen que le mandaste'; img.loading = 'lazy';
      img.onload = () => { if (mensajes.scrollHeight - mensajes.scrollTop - mensajes.clientHeight < 260) alFinal(); };
      a.appendChild(img); fila.appendChild(a);
    }
    m.insertBefore(fila, $('.cuando', m));
  }

  async function mandar(texto, extra) {
    extra = extra || {};
    // Enter no mira si el botón está apagado: subir imágenes tarda, y un
    // segundo Enter mandaba el mensaje (y gastaba un turno) dos veces.
    if (enviando) return;
    texto = (texto || '').trim(); if (!texto && !pendientes.length) return;
    const boton = $('#mandar'); boton.disabled = true;
    // Lo que se manda es lo que había al pulsar; lo que pegue mientras, se queda.
    // El modo voz manda sólo lo dicho: lo que haya en la caja (escondida) se queda.
    const lote = extra.voz ? [] : pendientes.slice();
    enviando = true; pintarPendientes();
    try {
      for (const [i, x] of lote.entries()) {
        // Una ya subida no se vuelve a subir al reintentar.
        if (!x.nombre) {
          if (x.grande) avisoEstado('Subiendo «' + (x.archivo.name || 'el archivo') + '» (' + mb(x.archivo.size) + ')… puede tardar varios minutos; no cierres la página.');
          else if (x.audio) avisoEstado('Pasando a texto el audio' + (lote.length > 1 ? ' (' + (i + 1) + ' de ' + lote.length + ')' : '') + '… puede tardar un poco.');
          else if (x.video) avisoEstado('Subiendo el vídeo y pasando a texto lo que se oye… puede tardar un poco.');
          else if (lote.length > 1) avisoEstado('Subiendo adjunto ' + (i + 1) + ' de ' + lote.length + '…');
          const j = await subirImagen(x.archivo);
          x.nombre = j.nombre;
          if (j.audio && j.error) fugaz('El audio va, pero no se pudo pasar a texto (' + j.error + '): Claude te preguntará qué dice.');
          if (j.video && j.error) fugaz('El vídeo va, pero no se pudo pasar a texto lo que se oye (' + j.error + ').');
        }
      }
      const datos = contestando && !extra.voz ? { texto, tarjeta: contestando.n } : { texto };
      if (extra.voz) { datos.voz = true; datos.dictado = true; } else if (dictadoEnCaja) datos.dictado = true;
      if (lote.length) datos.adjuntos = lote.map((x) => x.nombre);
      await api('/api/mensaje', datos);
      if (!extra.voz) { contestando = null; $('#contestando').hidden = true; $('#caja').value = ''; dictadoEnCaja = false; }
      for (const x of lote) { if (x.url) URL.revokeObjectURL(x.url); pendientes.splice(pendientes.indexOf(x), 1); }
      avisoAdjunto([]);
      await sondear();
      alFinal();
      return true;
    } catch (e) { fugaz('No se pudo mandar: ' + e.message); avisoAdjunto(['No se pudo mandar: ' + e.message]); return false; }
    finally { enviando = false; boton.disabled = false; avisoEstado(''); pintarPendientes(); }
  }
  // El «Subiendo 2 de 3…» usa la misma línea que los avisos; al acabar se
  // quita sólo si sigue siendo suyo (un error que lo pisó se queda).
  function avisoEstado(t) {
    const a = $('#aviso-adjunto');
    if (t) { a.hidden = false; a.textContent = t; a.classList.add('subiendo'); }
    else if (a.classList.contains('subiendo')) avisoAdjunto([]);
  }
  $('#mandar').onclick = () => mandar($('#caja').value);
  // Lo que se escribe a mano después de dictar sigue siendo dictado: la marca
  // sólo se quita al vaciar la caja.
  $('#caja').addEventListener('input', () => { if (!$('#caja').value.trim()) dictadoEnCaja = false; });
  $('#caja').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); mandar($('#caja').value); } });

  // ── la voz (C-0525): dictar a la caja y el modo voz, como en el chat del
  // secretario del hub. Graba `HubGrabar` (grabar.js, copiado del hub) y pasa
  // a texto el Whisper del hub, por el servidor del estudio: nada sale de la
  // máquina. Lo que lee en alto, sólo con una voz de este aparato. ──
  let dictadoEnCaja = false;
  let voz = { puede: false, hub: false, motivo: null };
  async function estadoVoz(fresco) {
    try {
      const r = await fetch('/api/voz/estado' + (fresco ? '?fresco=1' : ''), { cache: 'no-store' });
      voz = await r.json();
    } catch (e) { /* sin estudio no hay nada que dictar */ }
    const hay = !!voz.hub && !!window.HubGrabar && HubGrabar.puede();
    $('#dictar').hidden = !hay; $('#modo-voz').hidden = !hay;
    return voz;
  }
  async function vozLista() {
    if (!voz.puede) await estadoVoz(true);
    if (!voz.puede) { fugaz(voz.motivo || 'La voz no está disponible aquí.'); return false; }
    return true;
  }
  const alturaCaja = () => $('#caja').dispatchEvent(new Event('input'));

  let tomaDictado = null, abriendoDictado = false;
  $('#dictar').onclick = async () => {
    const b = $('#dictar');
    if (tomaDictado) {
      const toma = tomaDictado; tomaDictado = null; HubGrabar.marcar(b, null);
      const audio = await toma.parar();
      if (audio) dictarAudio(audio); else fugaz('No se grabó nada.');
      return;
    }
    if (abriendoDictado || b.classList.contains('pensando')) return;
    abriendoDictado = true;
    try {
      if (!(await vozLista())) return;
      HubGrabar.calentar();
      tomaDictado = await HubGrabar.grabar({ restricciones: HubGrabar.RESTRICCIONES.llano });
      HubGrabar.marcar(b, tomaDictado);
    } catch (e) { fugaz('No se pudo usar el micrófono: ' + e.message); }
    finally { abriendoDictado = false; }
  };
  async function dictarAudio(audio) {
    const b = $('#dictar'); b.classList.add('pensando'); avisoEstado('Pasando a texto lo que dijiste…');
    try {
      const j = await HubGrabar.subir(audio, { url: '/api/voz' });
      if (j && j.ok && j.texto) {
        const caja = $('#caja');
        caja.value = (caja.value.trim() ? caja.value.replace(/\s*$/, ' ') : '') + j.texto;
        dictadoEnCaja = true; alturaCaja(); caja.focus();
      } else if (j && j.nada) fugaz('No se oyó nada: prueba otra vez, un poco más cerca del micrófono.');
      else fugaz('No se pudo pasar a texto: ' + ((j && j.error) || 'error desconocido'));
    } finally { b.classList.remove('pensando'); avisoEstado(''); }
  }

  // El modo voz: escucha → se calla → lo pasa a texto → lo manda → lee lo que
  // Claude contesta → vuelve a escuchar. Las tarjetas no se leen: se avisa.
  // `vuelta` cambia con cada escucha, pausa o salida: lo que vuelve de un
  // `await` de una vuelta vieja se tira (y suelta su micrófono) en vez de
  // pisar a la nueva. Es la guarda del secretario contra dos escuchas (C-0427).
  const V = { activo: false, pausa: false, toma: null, cortar: null, cola: [], hablando: false, vuelta: 0,
              esperando: false, vioTrabajar: false, respondio: false, desde: 0, sinVozDicho: false };
  function faseVoz(f, texto) { $('#panel-voz').dataset.fase = f; $('#voz-estado').textContent = texto; }
  const recorta = (t) => (t.length > 70 ? t.slice(0, 68) + '…' : t);

  async function entrarVoz() {
    if (!(await vozLista())) return;
    if (tomaDictado) { const t = tomaDictado; tomaDictado = null; HubGrabar.marcar($('#dictar'), null); t.descartar(); }
    Object.assign(V, { activo: true, pausa: false, cola: [], esperando: false, desde: ultimoN, sinVozDicho: false });
    if ('speechSynthesis' in window) speechSynthesis.getVoices();
    $('#escribir').hidden = true; $('#panel-voz').hidden = false; $('#voz-pausa').textContent = 'Pausar';
    escuchar();
  }
  function callarTodo() {
    V.vuelta++;
    V.cola = []; V.hablando = false;
    if ('speechSynthesis' in window) speechSynthesis.cancel();
    if (V.cortar) V.cortar('fuera');
    else if (V.toma) { V.toma.descartar(); V.toma = null; }
  }
  function salirVoz() {
    V.activo = false; callarTodo();
    $('#panel-voz').hidden = true; $('#escribir').hidden = false; faseVoz('', '');
  }
  function pausarVoz() {
    V.pausa = !V.pausa;
    $('#voz-pausa').textContent = V.pausa ? 'Seguir' : 'Pausar';
    if (V.pausa) { callarTodo(); faseVoz('pausa', 'En pausa. Pulsa «Seguir» cuando quieras.'); }
    else if (!V.esperando) escuchar();
    else faseVoz('pensando', 'Claude está trabajando…');
  }
  $('#modo-voz').onclick = entrarVoz;
  $('#voz-salir').onclick = salirVoz;
  $('#voz-pausa').onclick = pausarVoz;
  $('#orbe-voz').onclick = () => {
    if (!V.activo) return;
    if (V.pausa) return pausarVoz();
    if (V.hablando || V.cola.length) { callarTodo(); V.esperando = false; return escuchar(); }   // interrumpir
    if (V.cortar) V.cortar('hablo');                                                          // mandar ya
  };

  async function escuchar() {
    if (!V.activo || V.pausa) return;
    const mia = ++V.vuelta;
    const vigente = () => mia === V.vuelta && V.activo && !V.pausa;
    if (V.cortar) V.cortar('fuera');
    if (V.toma) { V.toma.descartar(); V.toma = null; }
    faseVoz('escuchando', 'Te escucho…');
    HubGrabar.calentar();
    let toma;
    try { toma = await HubGrabar.grabar({ restricciones: HubGrabar.RESTRICCIONES.conversacion }); }
    catch (e) {
      if (!vigente()) return;
      V.pausa = true; $('#voz-pausa').textContent = 'Seguir'; faseVoz('pausa', 'No se pudo usar el micrófono: ' + e.message); return;
    }
    if (!vigente()) { toma.descartar(); return; }
    V.toma = toma;
    const motivo = await esperarSilencio(toma);
    if (V.toma === toma) V.toma = null;
    if (motivo !== 'hablo' || !vigente()) { toma.descartar(); if (motivo === 'nada' && vigente()) escuchar(); return; }
    const audio = await toma.parar();
    if (!vigente()) return;
    if (!audio) return escuchar();
    faseVoz('transcribiendo', 'Pasando a texto…');
    const j = await HubGrabar.subir(audio, { url: '/api/voz' });
    if (!vigente()) return;   // pausó o salió mientras tanto: no se manda nada
    if (!j || !j.ok) {
      if (j && j.nada) return escuchar();
      V.pausa = true; $('#voz-pausa').textContent = 'Seguir';
      return faseVoz('pausa', 'No se pudo pasar a texto: ' + ((j && j.error) || 'error desconocido'));
    }
    Object.assign(V, { esperando: true, vioTrabajar: false, respondio: false, desde: ultimoN });
    faseVoz('pensando', '«' + recorta(j.texto) + '» · Claude está pensando…');
    // Si se está mandando otra cosa (un audio que se pasa a texto), se espera
    // a que acabe: `mandar` no manda dos a la vez y lo dicho se perdería.
    for (let i = 0; enviando && i < 600; i++) await new Promise((r) => setTimeout(r, 500));
    if (!(await mandar(j.texto, { voz: true }))) { V.esperando = false; V.pausa = true; $('#voz-pausa').textContent = 'Seguir'; faseVoz('pausa', 'No se pudo mandar. Pulsa «Seguir» para intentarlo otra vez.'); }
  }

  // Cuándo se calló: el volumen por encima del ruido de fondo (medido el
  // primer medio segundo) y luego 1,4 s por debajo. Sin hablar en un minuto,
  // se vuelve a empezar para no guardar un audio de silencio.
  function esperarSilencio(toma) {
    return new Promise((listo) => {
      let ctx;
      try { ctx = new (window.AudioContext || window.webkitAudioContext)(); }
      catch (e) { const cortar = (m) => { if (V.cortar === cortar) V.cortar = null; listo(m); }; V.cortar = cortar; faseVoz('escuchando', 'Te escucho… toca el círculo cuando acabes.'); return; }
      const an = ctx.createAnalyser(); an.fftSize = 1024;
      ctx.createMediaStreamSource(toma.flujo).connect(an);
      const buf = new Float32Array(an.fftSize);
      const t0 = Date.now(); let fondo = 0, hablo = false, ultimaVoz = 0;
      const reloj = setInterval(() => {
        an.getFloatTimeDomainData(buf);
        let suma = 0; for (const x of buf) suma += x * x;
        const rms = Math.sqrt(suma / buf.length), ahora = Date.now();
        if (ahora - t0 < 500) { fondo = Math.max(fondo, rms); return; }
        if (rms > Math.max(0.015, fondo * 2.5)) {
          if (!hablo) { hablo = true; faseVoz('escuchando', 'Te escucho… cuando te calles, se lo mando.'); }
          ultimaVoz = ahora;
        }
        if (hablo && ahora - ultimaVoz > 1400) cortar('hablo');
        else if (!hablo && ahora - t0 > 60000) cortar('nada');
        else if (ahora - t0 > 180000) cortar('hablo');
      }, 100);
      const cortar = (m) => { clearInterval(reloj); ctx.close().catch(() => {}); if (V.cortar === cortar) V.cortar = null; listo(m); };
      V.cortar = cortar;
    });
  }

  // Lo que se lee: sin markdown, sin enlaces ni código, y en frases (una
  // frase muy larga el navegador la corta a medias).
  function paraOir(t) {
    return String(t || '')
      .replace(/```[\s\S]*?```/g, ' Te dejo el código escrito en el chat. ')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/https?:\/\/\S+/g, 'un enlace')
      .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
      .replace(/[*_#>|~]+/g, ' ')
      .replace(/\p{Extended_Pictographic}/gu, '')
      .replace(/\s+/g, ' ').trim();
  }
  function vozDeAqui() {
    const vs = speechSynthesis.getVoices().filter((v) => v.localService && /^es/i.test(v.lang));
    return vs.find((v) => v.default) || vs[0] || null;
  }
  function decir(texto) {
    const t = paraOir(texto);
    if (!t || !('speechSynthesis' in window)) return;
    if (!vozDeAqui()) {
      if (!V.sinVozDicho) { V.sinVozDicho = true; fugaz('Este aparato no tiene una voz en español: te lo dejo escrito en el chat.'); }
      return;
    }
    V.cola.push(...(t.match(/[^.!?…]+[.!?…]*\s*/g) || [t]).map((x) => x.trim()).filter(Boolean));
    hablarSiguiente();
  }
  function hablarSiguiente() {
    if (V.hablando || !V.cola.length || !V.activo || V.pausa) return;
    const v = vozDeAqui();
    const u = new SpeechSynthesisUtterance(V.cola.shift());
    if (v) { u.voice = v; u.lang = v.lang; }
    V.hablando = true; faseVoz('hablando', 'Claude te contesta… toca el círculo para interrumpir.');
    u.onend = u.onerror = () => { V.hablando = false; if (V.cola.length) hablarSiguiente(); else revisarFinVoz(); };
    speechSynthesis.speak(u);
  }
  const TARJETAS = ['revisa', 'decide', 'elige', 'servidor', 'valor', 'confirmar', 'copias', 'publicada'];
  function vozOyeEvento(ev) {
    if (!V.activo || ev.n <= V.desde || ev.quien === 'tu') return;
    if (ev.quien === 'claude' && ev.tipo === 'texto') { V.respondio = true; decir(ev.texto); }
    else if (TARJETAS.includes(ev.tipo)) { V.respondio = true; decir('Te dejé algo para revisar en el chat.'); }
    else if (ev.tipo === 'aviso' && ev.permiso) decir('Claude te pide un permiso: míralo en el chat.');
  }
  function revisarFinVoz() {
    if (!V.activo || V.pausa || V.hablando || V.cola.length || !V.esperando || !estado) return;
    if (estado.trabajando) { V.vioTrabajar = true; if (!V.hablando) faseVoz('pensando', estado.rotulo ? estado.rotulo + '…' : 'Claude está trabajando…'); return; }
    if ((V.vioTrabajar || V.respondio) && !estado.en_cola) { V.esperando = false; escuchar(); }
  }
  estadoVoz(false);
  setInterval(() => { if (!V.activo) estadoVoz(false); }, 60000);

  // ── «Revisar →»: a la página, y que lata lo que cambió ──
  function llevar(pagina, foco) {
    if (pagina && pagina !== 'conversacion') {
      ir(pagina, foco);
      if (movil()) $('#charla').classList.remove('abierta');
      return;
    }
    ir('conversacion');
    if (!foco) return;
    setTimeout(() => {
      const els = $$(foco); if (!els.length) return;
      els[0].scrollIntoView({ behavior: 'smooth', block: 'center' });
      els.forEach((el) => { el.classList.remove('resalta'); void el.offsetWidth; el.classList.add('resalta'); });
    }, 250);
  }
  function llevarATarjeta(n) {
    const t = tarjetas[n]; if (!t) return;
    if (t.ev.pagina) return llevar(t.ev.pagina, t.ev.foco);
    ir('conversacion');
    setTimeout(() => { t.el.scrollIntoView({ behavior: 'smooth', block: 'center' }); t.el.classList.remove('resalta'); void t.el.offsetWidth; t.el.classList.add('resalta'); }, 250);
  }

  // ── navegación: el chat se muda a la derecha al salir de «Conversación» ──
  function ir(id, foco) {
    const enConv = id === 'conversacion';
    vista = id;
    document.body.classList.toggle('en-conversacion', enConv);
    document.body.classList.toggle('en-pagina', !enConv);
    (enConv ? $('#hueco-charla') : $('#charla')).appendChild($('#charla-dentro'));
    if (enConv) { $('#charla').classList.remove('abierta'); sinLeer = 0; $('#sin-leer').hidden = true; }
    $('#conversacion').classList.toggle('activa', enConv);
    $('#vista-pagina').classList.toggle('activa', !enConv);
    if (!enConv) {
      focoPendiente = foco || null;
      cargarMarco(id);
    }
    $$('nav.lado button').forEach((b) => { if (b.dataset.ir === id) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
    requestAnimationFrame(alFinal);
    window.scrollTo({ top: 0 });
  }
  $('#menu').addEventListener('click', (e) => { const b = e.target.closest('[data-ir]'); if (b) ir(b.dataset.ir); });
  // La página del marco no ve lo elegido en este aparato (origen opaco, sin
  // `localStorage`): se lo dice su dirección, y al cambiarlo se vuelve a cargar.
  function cargarMarco(id) {
    $('#marco').src = BASE + '/paginas/' + encodeURIComponent(id) + '.html?v=' + Date.now()
      + '&colores=' + encodeURIComponent(document.documentElement.dataset.colores || '');
  }
  window.addEventListener('estudio-colores', () => { if (vista !== 'conversacion') cargarMarco(vista); });

  // La página vive en un origen opaco: no se la toca, se le escribe.
  $('#marco').addEventListener('load', async () => {
    const marco = $('#marco').contentWindow; if (!marco || vista === 'conversacion') return;
    try {
      const todas = await api('/api/respuestas');
      marco.postMessage({ tipo: 'contexto', respuestas: todas.filter((r) => r.pagina === vista) }, '*');
    } catch (e) { /* sin contexto la página se ve igual, sólo sin lo ya contestado */ }
    if (focoPendiente) { marco.postMessage({ tipo: 'foco', selector: focoPendiente }, '*'); focoPendiente = null; }
  });
  window.addEventListener('message', (e) => {
    // Sólo se escucha a la página que está en el marco, y la página que dice
    // ser se ignora: manda la que se abrió.
    if (e.source !== $('#marco').contentWindow || vista === 'conversacion') return;
    const d = e.data || {};
    if (d.tipo !== 'respuesta' || !['elige', 'aprueba', 'comenta'].includes(d.accion)) return;
    const elemento = d.elemento == null ? null : String(d.elemento).slice(0, 200);
    api('/api/respuesta', { pagina: vista, elemento, accion: d.accion, texto: String(d.texto || '').slice(0, 8000) })
      .then(() => { fugaz(/^punto \d+/.test(elemento || '') ? 'Nota apuntada: va con lo próximo que mandes' : 'Apuntado para Claude'); sondear(); })
      .catch((err) => fugaz('No se pudo guardar: ' + err.message));
  });

  // ── lo que depende del estado ──
  function pintarMenu() {
    const indice = estado.indice || [];
    const pendPorPagina = new Set(estado.pendientes.map((p) => p.pagina).filter(Boolean));
    const tp = estado.tipo_info;
    const firma = JSON.stringify([indice, [...pendPorPagina], tp && tp.maqueta, vista]);
    if (firma === firmaMenu) return; firmaMenu = firma;
    const nav = $('#menu'); nav.innerHTML = '';
    const boton = (id, ico, titulo, candado, marca) => {
      const b = document.createElement('button'); b.dataset.ir = id;
      b.innerHTML = '<span class="ico"></span><span></span>';
      b.firstChild.textContent = ico; b.lastChild.textContent = titulo;
      if (candado) { b.classList.add('candado'); b.tabIndex = -1; }
      if (marca) { const s = document.createElement('span'); s.className = 'marca'; b.appendChild(s); }
      if (id === vista) b.setAttribute('aria-current', 'page');
      nav.appendChild(b);
    };
    const rotulo = (t) => { const d = document.createElement('div'); d.className = 'rotulo'; d.textContent = t; nav.appendChild(d); };
    boton('conversacion', '💬', 'Conversación');
    if (!indice.length) {
      // Aún no hay páginas: se enseña lo que vendrá, con candado.
      rotulo('El proyecto');
      boton('_definicion', '🧩', 'Qué vamos a hacer', true);
      boton('_tecnologia', '🧰', 'Con qué se construye', true);
      const mq = tp ? tp.maqueta : ['📱', 'Maqueta para probar'];
      boton('_maqueta', mq[0], mq[1], true);
      boton('_recorrido', '🗺️', 'Recorrido', true);
      return;
    }
    let grupo = null;
    for (const p of indice) {
      if ((p.grupo || '') !== grupo) { grupo = p.grupo || ''; if (grupo) rotulo(grupo); }
      boton(p.id, p.icono || '📄', p.titulo || p.id, false, p.pendiente || pendPorPagina.has(p.id));
    }
  }

  function pintarRapidas() {
    const lista = RAPIDAS[estado.momento === 'inicio' ? 'inicio' : 'trabajo'];
    const firma = lista.join('|'); if (firma === firmaRapidas) return; firmaRapidas = firma;
    const r = $('#rapidas'); r.innerHTML = '';
    for (const t of lista) { const b = document.createElement('button'); b.textContent = t; b.onclick = () => mandar(t); r.appendChild(b); }
  }

  function ponerCtx(ctx) {
    const pct = ctx && typeof ctx.pct === 'number' ? Math.min(100, ctx.pct) : null;
    const color = pct == null ? 'var(--acento)' : pct >= 50 ? 'var(--toca)' : pct >= 40 ? 'var(--ambar)' : 'var(--acento)';
    $('#ctx-barra').style.width = (pct || 0) + '%'; $('#ctx-barra').style.background = color;
    const txt = pct == null ? '—' : pct + ' %';
    $('#ctx-valor').textContent = txt; $('#anillo-ctx-valor').textContent = txt;
    $('#anillo-ctx-arco').setAttribute('stroke-dashoffset', String(62.8 * (1 - (pct || 0) / 100)));
    $('#anillo-ctx-arco').setAttribute('stroke', color);
  }

  function ponerUso() {
    const u = estado.uso;
    if (!u) {
      $('#sem-valor').textContent = '—'; $('#sem-riel').hidden = true;
      $('#sem-nota').textContent = 'No disponible en este equipo';
      $('#ses-valor').textContent = '—'; $('#ses-nota').textContent = 'sin la medida de la semana no se puede calcular';
      return;
    }
    $('#sem-riel').hidden = false;
    $('#sem-valor').textContent = Math.round(u.pct) + ' %';
    $('#sem-barra').style.width = Math.min(100, u.pct) + '%';
    $('#sem-barra').style.background = u.pct >= 80 ? 'var(--toca)' : 'var(--acento)';
    let nota = u.medido ? 'medido a las ' + hora(u.medido) : 'medido sin hora';
    if (u.medido && u.medido.slice(0, 10) !== new Date().toISOString().slice(0, 10)) nota = 'medido el ' + u.medido.slice(8, 10) + '/' + u.medido.slice(5, 7) + ' a las ' + hora(u.medido);
    if (u.reinicia) {
      const d = new Date(u.reinicia * 1000);
      nota += ' · se reinicia el ' + d.toLocaleDateString('es', { weekday: 'long' }) + ' ' + d.toTimeString().slice(0, 5);
    }
    $('#sem-nota').textContent = nota;
    if (estado.uso_sesion == null) {
      $('#ses-valor').textContent = '—';
      $('#ses-nota').textContent = 'se calcula con dos medidas de la misma semana';
    } else {
      $('#ses-valor').textContent = String(estado.uso_sesion).replace('.', ',') + ' %';
      $('#ses-nota').textContent = 'de tu límite semanal, desde que empezó esta conversación';
    }
  }

  function aplicarEstado() {
    const e = estado;
    const inicio = !(e.indice || []).length;
    document.body.classList.toggle('inicio', inicio);
    $('#nombre-proy').textContent = e.nombre; document.title = e.nombre + ' · Estudio';
    $('#logo').textContent = inicio ? '✦' : iniciales(e.nombre);
    $('#sub-proy').textContent = 'Estudio del proyecto · ' + (e.iteracion ? e.iteracion.titulo : e.momento === 'inicio' ? 'aún sin definir' : 'empezando');
    const n = e.pendientes.length;
    $('#pildora-toca').className = 'pildora ' + (n ? 'toca' : 'gris');
    $('#cuenta-toca').textContent = n ? n + (n === 1 ? ' cosa te espera' : ' cosas te esperan') : 'Nada te espera';
    $('#cuenta-resp').textContent = e.n_respuestas;
    pintarMenu(); pintarRapidas();

    // Al empezar
    const tp = e.tipo_info;
    const sabe = (id, v) => { const s = $('#' + id); s.textContent = v || '—'; s.classList.toggle('vacio-dato', !v); };
    sabe('sabe-tipo', tp && tp.nombre); sabe('sabe-quien', e.quien && e.quien.join(', '));
    const tm = $('#tendra-maqueta');
    if (tp) { tm.textContent = tp.maqueta[0] + ' ' + tp.maqueta[1] + ' '; const pr = document.createElement('span'); pr.className = 'pr'; pr.textContent = 'tras elegir con qué'; tm.appendChild(pr); tm.classList.add('ya'); }
    const p1 = $('#paso-1'), p2 = $('#paso-2'), idea = e.momento !== 'inicio';
    p1.className = idea ? 'si' : 'ahora'; $('.o', p1).textContent = idea ? '✓' : '1';
    p2.className = idea ? 'ahora' : '';

    // Iteración en curso
    const it = e.iteracion;
    $('#bloque-iter').hidden = !it;
    if (it) {
      const k = Math.max(0, ETAPAS.findIndex((x) => x[0] === it.etapa));
      $('#iter-titulo').textContent = it.titulo;
      $('#iter-sub').textContent = n ? 'te espera tu revisión' : e.trabajando ? 'Claude está trabajando' : 'al día';
      $('#iter-cifra').textContent = (k + 1) + '/4';
      $('#iter-arco').setAttribute('stroke-dashoffset', String(144.5 * (1 - (k + 1) / 4)));
      const pasos = $('#iter-pasos'); pasos.innerHTML = '';
      ETAPAS.forEach(([, t], i) => {
        const d = document.createElement('div'); d.className = i < k ? 'si' : i === k ? 'ahora' : '';
        d.innerHTML = '<span class="o"></span><span></span>';
        d.firstChild.textContent = i < k ? '✓' : i === k ? '●' : String(i + 1); d.lastChild.textContent = t;
        pasos.appendChild(d);
      });
    }
    // Te espera
    const te = $('#te-espera'); te.innerHTML = '';
    if (!n) te.innerHTML = '<div class="vacio">Nada por ahora</div>';
    for (const p of e.pendientes) {
      const b = document.createElement('button');
      b.innerHTML = '<span class="tipo"></span><span></span>';
      b.firstChild.className = 'tipo ' + (p.tipo === 'decide' ? 'd' : 'r'); b.firstChild.textContent = p.tipo === 'decide' ? 'Decide' : 'Revisa';
      b.lastChild.textContent = p.titulo;
      b.onclick = () => llevarATarjeta(p.n);
      te.appendChild(b);
    }
    // Ya decidido
    const dec = $('#decidido'); dec.innerHTML = '';
    const filas = [];
    if (tp) filas.push(['Qué es', tp.nombre]);
    if (e.quien) filas.push(['Quién la usa', e.quien.join(', ')]);
    for (const d of e.decidido) filas.push([d.que, d.valor]);
    for (const [k2, v] of filas) { const d = document.createElement('div'); d.innerHTML = '<span></span><b></b>'; d.firstChild.textContent = k2; d.lastChild.textContent = v; dec.appendChild(d); }
    $('#bloque-decidido').hidden = !filas.length;
    // A mano
    const am = $('#amano'); am.innerHTML = '';
    if (it && it.enlace && /^https?:\/\//.test(it.enlace)) {
      const a = document.createElement('a'); a.href = it.enlace; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = '↗ Abrir la app de prueba'; am.appendChild(a);
    }
    if ((e.indice || []).some((p) => p.id === 'recorrido')) {
      const a = document.createElement('a'); a.href = '#'; a.textContent = '🗺️ Ver el recorrido completo';
      a.onclick = (ev) => { ev.preventDefault(); ir('recorrido'); }; am.appendChild(a);
    }
    $('#bloque-amano').hidden = !am.children.length;
    pintarPublicar(e);
    pintarRepo(e);
    pintarPermiso(e);
    tarjetasCopias.forEach(pintarCopiasCuerpo);
    $('#placa-permisos').hidden = !e.sin_permisos;
    if (document.activeElement !== $('#sin-permisos')) $('#sin-permisos').checked = !!e.sin_permisos;
    // La lista de servidores se vuelve a pedir cuando cambia lo que la afecta.
    const firmaSrv = JSON.stringify([e.servidor, e.permiso_servidor]);
    if (tarjetasSrv.length && firmaSrv !== aplicarEstado.firmaSrv) { aplicarEstado.firmaSrv = firmaSrv; cargarServidores(); }

    // Sesión de Claude
    const nombre = e.modelo_nombre ? e.modelo_nombre + (e.modelo === 'opus' && /^Opus/.test(e.modelo_nombre) ? ' · el más reciente' : '') : (e.modelo === 'opus' ? 'Opus · el más reciente' : e.modelo);
    $('#modelo-nombre').textContent = nombre;
    $('#modelo-nombre').title = e.version_claude ? 'Claude Code ' + e.version_claude : '';
    ponerCtx(e.ctx);
    if (document.activeElement !== $('#auto-compactar')) $('#auto-compactar').checked = !!e.autocompactar;
    ponerUso();

    // El estado de Claude: uno a la vez.
    let tipo, texto;
    if (e.trabajando) {
      tipo = ''; texto = minuscula(e.rotulo || 'Trabajando');
      // Desde cuándo en este paso: sin eso, un paso largo parecía atascado.
      const min = e.rotulo_desde ? Math.floor((Date.now() - Date.parse(e.rotulo_desde)) / 60000) : 0;
      if (min >= 1) texto += ' · ' + min + ' min';
      if (min >= 5) texto += '. Si crees que se atoró, «Parar»';
    }
    else if (e.interrumpido) { tipo = 'libre'; texto = 'se interrumpió'; cerrarEstados(); }
    else { tipo = 'esperando'; texto = 'esperando tu respuesta'; }
    if (!e.trabajando) $$('.trabajando:not(.acabado)', mensajes).forEach((x) => { x.classList.add('acabado'); x.firstChild.textContent = x.firstChild.textContent.replace(/^⚙️ /, '✓ '); });
    $('#parar').hidden = !e.trabajando;
    $('#latido').className = 'latido' + (tipo ? ' ' + tipo : '');
    $('#estado-texto').textContent = texto;
    document.body.classList.toggle('te-toca', tipo === 'esperando');
    $('#caja').classList.toggle('te-toca', tipo === 'esperando');
    const cola = [];
    if (e.en_cola) cola.push(e.en_cola === 1 ? '1 mensaje en cola: Claude lo lee al terminar lo que está haciendo.' : e.en_cola + ' mensajes en cola: Claude los lee al terminar lo que está haciendo.');
    if (e.retenidos) cola.push(e.retenidos === 1 ? '1 nota apuntada: va con lo próximo que mandes.' : e.retenidos + ' notas apuntadas: van con lo próximo que mandes.');
    $('#en-cola').hidden = !cola.length; $('#en-cola').textContent = cola.join(' ');

    // Tarjetas contestadas y botones que caducan.
    for (const [k3, t] of Object.entries(tarjetas)) {
      const resp = e.respondidas[k3];
      if (resp === undefined) continue;
      if (t.ev.tipo === 'confirmar') {
        if (!t.el.classList.contains('vista')) {
          t.el.classList.add('vista');
          $('.que', t.el).textContent = resp === 'sí' ? '✓ Dijiste que sí' : 'Dijiste que no';
          const f = $('.fila', t.el); if (f) f.remove();
        }
      } else if (t.ev.tipo === 'valor') {
        if (!t.el.classList.contains('vista')) {
          t.el.classList.add('vista');
          $('.que', t.el).textContent = '✓ Guardado en tu servidor';
          const f = $('form', t.el); if (f) f.remove();
        }
      } else if (t.ev.tipo === 'elige' || (t.ev.opciones && t.ev.opciones.length)) {
        const valores = String(resp).split(', ');
        $$('button', t.el).forEach((x) => { if (x.classList.contains('ir-a')) return; x.disabled = true; x.classList.toggle('elegida', valores.includes(x.dataset.valor || x.textContent)); x.classList.remove('on'); });
      } else if (!t.el.classList.contains('vista')) {
        t.el.classList.add('vista');
        $('.que', t.el).textContent = '✓ ' + (t.ev.tipo === 'decide' ? 'Decidido' : 'Revisado');
        $$('.resolver', t.el).forEach((x) => x.remove());
      }
    }
    for (const a of avisos) a.fila.hidden = !a.activo();
  }

  // ── publicar en su servidor (C-0517): todo dentro de esta conversación ──
  const ESTADO_PUB = {
    preparando: (s) => 'Publicando en «' + s + '»…',
    publicada: (s) => 'Publicada en «' + s + '».',
    fallo: (s) => 'No se pudo publicar en «' + s + '».',
    quitada: (s) => 'Quitada de «' + s + '». Su código y sus datos siguen allí.',
  };
  function nombreServidor(alias) {
    const s = (vistaSrv && vistaSrv.servidores || []).find((x) => x.alias === alias);
    if (s) return s.nombre;
    if (estado && estado.servidor && estado.servidor.alias === alias) return estado.servidor.nombre;
    return String(alias || '').replace(/^estudio-/, '');
  }
  function boton(texto, clase, fn) {
    const b = document.createElement('button'); b.className = clase; b.textContent = texto;
    b.onclick = async () => { b.disabled = true; try { await fn(b); } finally { b.disabled = false; } };
    return b;
  }
  async function publicarEn(alias, que) {
    try {
      await api('/api/publicar', alias ? { servidor: alias, que: que || 'publicar' } : {});
      ir('conversacion'); await sondear(); alFinal();
    } catch (e) { fugaz(e.message); }
  }
  function pintarPublicar(e) {
    const b = $('#bloque-publicar');
    const pub = e.publicacion;
    b.hidden = !(e.indice || []).length && !pub;
    if (b.hidden) return;
    const est = $('#pub-estado');
    est.textContent = pub ? (ESTADO_PUB[pub.estado] || ESTADO_PUB.preparando)(nombreServidor(pub.servidor)) + (pub.nota ? ' ' + pub.nota : '')
      : 'Todavía no está en ningún servidor.';
    est.className = 'pub-estado' + (pub && pub.estado === 'fallo' ? ' mal' : '');
    $('#pub-servidor').textContent = e.servidor ? 'Tu servidor: «' + e.servidor.nombre + '»' : '';
    const cp = e.copias; const lc = $('#pub-copias');
    lc.hidden = !(cp && (cp.aviso || cp.ultima));
    if (cp) {
      lc.className = 'sub chico pub-copias' + (cp.aviso ? ' mal' : '');
      lc.textContent = cp.aviso ? '⚠ ' + cp.aviso : 'Copia de seguridad: ' + cuando(cp.ultima)
        + (cp.donde === 'drive' && cp.drive_ultima === 'ok' ? ' · también en tu Google Drive' : '')
        + (cp.donde === 'computadora' && cp.en_tu_computadora ? ' · y en tu computadora' : '');
    }
    const acc = $('#pub-acciones');
    const firma = JSON.stringify([pub, e.servidor, !!e.permiso_servidor]);
    if (acc.dataset.firma === firma) return;
    acc.dataset.firma = firma; acc.innerHTML = '';
    $('#pub-confirmar').hidden = true;
    if (pub && pub.estado === 'publicada' && /^https?:\/\//.test(pub.url || '')) {
      const a = document.createElement('a'); a.className = 'cta'; a.href = pub.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
      a.textContent = '↗ Abrir la app publicada'; acc.appendChild(a);
    }
    const publicada = pub && pub.estado !== 'quitada';
    const alias = e.servidor && e.servidor.alias;
    acc.appendChild(boton(publicada ? '🚀 Publicar los cambios' : '🚀 Publicar', publicada && pub.estado === 'publicada' ? 'boton' : 'cta',
      () => publicarEn(alias)));
    if (alias) acc.appendChild(boton('Cambiar de servidor', 'boton', async () => {
      try { await api('/api/servidor', { accion: 'tarjeta' }); ir('conversacion'); await sondear(); alFinal(); } catch (err) { fugaz(err.message); }
    }));
    if (publicada && alias) acc.appendChild(boton('Quitar del servidor', 'boton', async () => {
      // Sin confirm(): la pregunta va dentro del bloque, con sus dos botones.
      $('#pub-confirmar-texto').textContent = '¿La quito de «' + nombreServidor(pub.servidor) + '»? Deja de verse en internet; su código y sus datos se quedan en el servidor.';
      $('#pub-confirmar').hidden = false;
    }));
  }
  $('#pub-quitar-si').onclick = () => { $('#pub-confirmar').hidden = true; publicarEn(estado.servidor && estado.servidor.alias, 'quitar'); };
  $('#pub-quitar-no').onclick = () => { $('#pub-confirmar').hidden = true; };

  // ── tu repositorio (0.17): subir los cambios es su clic, no el de Claude ──
  // Antes de subir, el panel enseña qué se sube y a dónde, y espera su sí.
  // Sin confirm(): las preguntas van dentro del bloque, con sus botones.
  let vistaRepo = null;
  let sondeoGh = null;
  const plural = (n, uno, varios) => n + ' ' + (n === 1 ? uno : varios);
  function el(tag, clase, texto) {
    const x = document.createElement(tag); if (clase) x.className = clase;
    if (texto !== undefined) x.textContent = texto; return x;
  }
  function pintarRepo(e) {
    const r = e.repo || {};
    const b = $('#bloque-repo');
    // Un proyecto recién empezado y sin repositorio no lo necesita todavía.
    b.hidden = !r.git || (!(e.indice || []).length && !r.donde);
    if (b.hidden) return;
    const partes = [];
    if (r.donde) {
      partes.push('Conectado a ' + r.donde + (r.rama ? ' (rama ' + r.rama + ').' : '.'));
      if (r.por_subir) partes.push(plural(r.por_subir, 'cambio guardado', 'cambios guardados') + ' sin subir.');
    } else partes.push('Aún no está conectado a ningún repositorio (GitHub, por ejemplo).');
    if (r.sin_guardar) partes.push(plural(r.sin_guardar, 'archivo', 'archivos') + ' con cambios sin guardar.');
    $('#repo-estado').textContent = partes.join(' ');
  }
  function panelRepo() { const pn = $('#repo-panel'); pn.innerHTML = ''; pn.hidden = false; return pn; }
  function cerrarRepo() { $('#repo-panel').hidden = true; $('#repo-panel').innerHTML = ''; clearInterval(sondeoGh); sondeoGh = null; }
  function botonCerrar(texto) { return boton(texto || 'Cancelar', 'boton', async () => cerrarRepo()); }
  // Pedirle ayuda a Claude es un mensaje suyo en el chat, como si lo escribiera ella.
  async function pedirAClaude(texto) {
    try { await api('/api/mensaje', { texto }); fugaz('Se lo pedí a Claude en el chat'); ir('conversacion'); await sondear(); alFinal(); }
    catch (err) { fugaz(err.message); }
  }
  async function mirarRepo() {
    const pn = panelRepo(); pn.appendChild(el('p', 'sub', 'Mirando qué hay para subir…'));
    $('#repo-subir').disabled = true;
    try { vistaRepo = await api('/api/repo', { accion: 'mirar' }); pintarPanelRepo(vistaRepo); }
    catch (err) { pn.innerHTML = ''; pn.appendChild(el('p', 'mal', err.message)); pn.appendChild(botonCerrar('Cerrar')); }
    finally { $('#repo-subir').disabled = false; sondear(); }
  }
  $('#repo-subir').onclick = mirarRepo;
  function dato(titulo, valor) { const d = el('div', 'dato'); d.appendChild(el('span', '', titulo)); d.appendChild(el('b', '', valor)); return d; }
  function lista(items, total, ordenada) {
    const l = el(ordenada ? 'ol' : 'ul');
    for (const x of items) l.appendChild(el('li', '', x));
    if (total > items.length) l.appendChild(el('li', 'sub', 'y ' + (total - items.length) + ' más'));
    return l;
  }
  function pintarPanelRepo(v) {
    const pn = panelRepo();
    if (!v.git) { pn.appendChild(el('p', '', 'Esta carpeta no es un repositorio de git.')); pn.appendChild(botonCerrar('Cerrar')); return; }
    if (!v.remoto) return pintarConectar(pn);
    if (!v.rama) {
      pn.appendChild(el('p', '', 'Ahora mismo no estás en ninguna rama, y así no se puede subir.'));
      const f = el('div', 'fila');
      f.appendChild(boton('Que Claude lo arregle', 'boton', () => pedirAClaude('El botón «Subir cambios al repo» dice que no estoy en ninguna rama. ¿Me vuelves a la rama de trabajo sin perder nada?')));
      f.appendChild(botonCerrar('Cerrar')); pn.appendChild(f); return;
    }
    pn.appendChild(dato('A dónde', v.remoto.donde + ' · rama ' + v.remoto.rama + (v.rama_nueva ? ' (nueva allí)' : '')));
    if (v.fallo) { pintarFallo(pn, v.fallo, v); return; }
    if (v.secretos && v.secretos.length) {
      pintarFallo(pn, { tipo: 'secreto', titulo: 'Hay algo que parece una contraseña',
        texto: 'Entre lo que se subiría está ' + v.secretos[0] + ', que parece una contraseña o una llave. Subido, queda en la historia del repositorio para siempre, aunque luego se borre.',
        pasos: ['Pídele a Claude que lo saque de lo guardado y lo deje en .gitignore.'] }, v);
      return;
    }
    if (v.por_subir) {
      const d = el('div', 'dato'); d.appendChild(el('span', '', (v.por_subir === 1 ? 'Se sube ' : 'Se suben ') + plural(v.por_subir, 'cambio guardado', 'cambios guardados')));
      d.appendChild(lista(v.commits || [], v.por_subir)); pn.appendChild(d);
    }
    if (v.sin_guardar) pintarGuardar(pn, v);
    if (!v.por_subir) {
      if (!v.sin_guardar) { pn.appendChild(el('p', '', '✓ Todo está subido: no hay nada nuevo.')); pn.appendChild(botonCerrar('Cerrar')); }
      else { const f = el('div', 'fila'); f.appendChild(botonCerrar()); pn.appendChild(f); }
      return;
    }
    const c = el('div', 'caja');
    c.appendChild(el('p', 't', '¿Subo ' + plural(v.por_subir, 'cambio', 'cambios') + ' a ' + v.remoto.donde + '?'));
    if (v.sin_guardar) c.appendChild(el('p', 'sub chico', 'Lo que no guardes se queda en tu computadora y no se sube.'));
    const f = el('div', 'fila');
    f.appendChild(boton('Sí, subir', 'cta', subirRepo));
    f.appendChild(botonCerrar());
    c.appendChild(f); pn.appendChild(c);
  }
  function pintarGuardar(pn, v) {
    const c = el('div', 'caja ambar');
    c.appendChild(el('p', 't', 'Hay ' + plural(v.sin_guardar, 'archivo', 'archivos') + ' con cambios sin guardar'));
    c.appendChild(el('p', 'sub chico', 'Para subirlos, primero se guardan (git lo llama «commit»), con una frase que diga qué cambió.'));
    c.appendChild(lista(v.archivos || [], v.sin_guardar));
    if (v.trabajando) c.appendChild(el('p', 'sub chico', 'Claude está trabajando: espera a que termine para guardar.'));
    const l = el('label', '', 'Qué cambió'); const inp = el('input'); inp.id = 'repo-mensaje'; inp.maxLength = 300; inp.value = v.propuesta || '';
    l.appendChild(inp); c.appendChild(l);
    const f = el('div', 'fila');
    f.appendChild(boton('Guardar con este mensaje', 'boton', async () => {
      try { const r = await api('/api/repo', { accion: 'guardar', mensaje: inp.value }); fugaz('Guardado: ' + plural(r.guardados || 0, 'archivo', 'archivos')); await mirarRepo(); }
      catch (err) { fugaz(err.message); }
    }));
    f.appendChild(boton('Que Claude lo guarde', 'boton', () => pedirAClaude('Guarda en un commit los cambios que no están guardados, con un mensaje que yo entienda. Después los subo yo con el botón «Subir cambios al repo».')));
    c.appendChild(f); pn.appendChild(c);
  }
  function pintarConectar(pn) {
    const c = el('div', 'caja');
    c.appendChild(el('p', 't', 'Este proyecto aún no está conectado a ningún repositorio'));
    c.appendChild(el('p', 'sub chico', 'Un repositorio (en GitHub, por ejemplo) guarda una copia de tu código fuera de esta computadora, con su historia. Se conecta una sola vez:'));
    c.appendChild(lista(['En GitHub, crea uno nuevo: ponle nombre, márcalo «Private» y no añadas nada más (ni README).',
      'Copia la dirección de su página y pégala aquí.'], 2, true));
    const a = el('a', 'enlace', '↗ Crear el repositorio en GitHub'); a.href = 'https://github.com/new'; a.target = '_blank'; a.rel = 'noopener noreferrer';
    c.appendChild(a);
    const l = el('label', '', 'Dirección del repositorio'); const inp = el('input'); inp.id = 'repo-url';
    inp.placeholder = 'https://github.com/tu-usuario/tu-app'; inp.autocomplete = 'off'; inp.spellcheck = false;
    l.appendChild(inp); c.appendChild(l);
    const f = el('div', 'fila');
    f.appendChild(boton('Conectar', 'cta', async () => {
      try { const r = await api('/api/repo', { accion: 'conectar', url: inp.value }); fugaz('Conectado a ' + r.donde); await mirarRepo(); }
      catch (err) { fugaz(err.message); }
    }));
    f.appendChild(boton('Que Claude me guíe', 'boton', () => pedirAClaude('Quiero conectar este proyecto a un repositorio de GitHub para subir mis cambios con el botón «Subir cambios al repo». ¿Me guías paso a paso? La dirección la pego yo en el bloque «Tu repositorio».')));
    f.appendChild(botonCerrar());
    c.appendChild(f); pn.appendChild(c);
  }
  async function subirRepo() {
    const pn = panelRepo(); pn.appendChild(el('p', 'sub', 'Subiendo… Si se abre una ventana para entrar en tu cuenta, entra ahí.'));
    $('#repo-subir').disabled = true;
    try {
      const r = await api('/api/repo', { accion: 'subir' });
      const p2 = panelRepo();
      if (r.ok) {
        const c = el('div', 'caja bien');
        c.appendChild(el('p', 't', r.subidos ? '✓ Subido: ' + plural(r.subidos, 'cambio', 'cambios') + ' a ' + r.donde + ' (rama ' + r.rama + ').' : '✓ Ya estaba todo subido.'));
        c.appendChild(botonCerrar('Cerrar')); p2.appendChild(c);
      } else pintarFallo(p2, r.fallo || {}, vistaRepo || {});
    } catch (err) { const p2 = panelRepo(); p2.appendChild(el('p', 'mal', err.message)); p2.appendChild(botonCerrar('Cerrar')); }
    finally { $('#repo-subir').disabled = false; sondear(); }
  }
  function pintarFallo(pn, f, v) {
    const c = el('div', 'caja mal');
    c.appendChild(el('p', 't', f.titulo || 'No se pudo subir'));
    if (f.texto) c.appendChild(el('p', '', f.texto));
    if (f.pasos && f.pasos.length) c.appendChild(lista(f.pasos, f.pasos.length, f.pasos.length > 1));
    if (f.detalle) {
      const d = el('details'); d.appendChild(el('summary', '', 'Lo que dijo git'));
      d.appendChild(el('pre', '', f.detalle)); c.appendChild(d);
    }
    const fila = el('div', 'fila');
    if (f.conectar_github) fila.appendChild(boton('Conectar mi GitHub', 'cta', () => conectarGitHub(c)));
    const donde = v && v.remoto ? ' (' + v.remoto.donde + ')' : '';
    fila.appendChild(boton('Que Claude me guíe', f.conectar_github ? 'boton' : 'cta', () => pedirAClaude(
      'Quise subir mis cambios al repo' + donde + ' con el botón y no se pudo: «' + (f.titulo || 'no se pudo subir') + '». '
      + (f.detalle ? 'Esto dijo git:\n' + f.detalle + '\n' : '')
      + '¿Me guías paso a paso? Cuando esté listo, lo subo yo con el botón «Subir cambios al repo».')));
    fila.appendChild(boton('Intentar otra vez', 'boton', mirarRepo));
    fila.appendChild(botonCerrar('Cerrar'));
    c.appendChild(fila); pn.appendChild(c);
  }
  // Entrar en su GitHub con un código de un solo uso: la sesión la guarda gh.
  async function conectarGitHub(c) {
    let g;
    try { g = await api('/api/repo', { accion: 'github' }); } catch (err) { fugaz(err.message); return; }
    const caja = el('div', 'caja');
    caja.appendChild(el('p', 't', 'Conectar tu GitHub'));
    caja.appendChild(lista(['Copia este código.', 'Abre GitHub, pégalo y pulsa «Authorize».', 'Vuelve aquí: en cuanto lo autorices, sigues donde ibas.'], 3, true));
    const cod = el('p', 'codigo-gh', g.codigo); caja.appendChild(cod);
    const f = el('div', 'fila');
    const bc = el('button', 'boton', 'Copiar el código'); bc.onclick = () => copiar(g.codigo, bc); f.appendChild(bc);
    const a = el('a', 'enlace', '↗ Abrir GitHub'); a.href = /^https:\/\/github\.com\//.test(g.url) ? g.url : 'https://github.com/login/device';
    a.target = '_blank'; a.rel = 'noopener noreferrer'; f.appendChild(a);
    caja.appendChild(f);
    const espera = el('p', 'sub chico', 'Esperando a que lo autorices en GitHub…'); caja.appendChild(espera);
    c.replaceWith(caja);
    clearInterval(sondeoGh);
    sondeoGh = setInterval(async () => {
      let s; try { s = await api('/api/repo', { accion: 'github_estado' }); } catch (err) { return; }
      if (s.conectado) { clearInterval(sondeoGh); sondeoGh = null; fugaz('GitHub conectado'); await mirarRepo(); }
      else if (!s.esperando) { clearInterval(sondeoGh); sondeoGh = null; espera.textContent = 'El código caducó o no se autorizó. Vuelve a pulsar «Subir cambios al repo» para probar otra vez.'; }
    }, 2500);
  }

  // El permiso abierto se ve, y se cierra con un botón.
  function pintarPermiso(e) {
    const caja = $('#permiso-abierto'); const pm = e.permiso_servidor;
    caja.hidden = !pm;
    if (!pm) return;
    $('span', caja).textContent = '🔓 Claude puede entrar en «' + nombreServidor(pm.alias) + '» hasta las ' + hora(pm.hasta)
      + (pm.que === 'quitar' ? ' para quitar tu app'
        : pm.que === 'puerto' && pm.detalle ? ' para publicar tu app y abrir a internet «' + pm.detalle.servicio + '» en ' + pm.detalle.puerto + '/tcp'
          : ' para publicar tu app');
  }
  $('#cerrar-permiso').onclick = () => api('/api/servidor', { accion: 'cerrar' }).then(() => { fugaz('Permiso cerrado'); sondear(); }).catch((e) => fugaz(e.message));

  // ── la tarjeta del servidor ──
  let vistaSrv = null;
  const tarjetasSrv = [];   // las de la conversación; sólo la última está viva
  async function cargarServidores() {
    try { vistaSrv = await api('/api/servidores'); } catch (e) { return; }
    for (const t of tarjetasSrv) pintarPaso(t);
  }
  function copiar(texto, b) {
    const hecho = () => { const antes = b.textContent; b.textContent = '✓ Copiado'; setTimeout(() => { b.textContent = antes; }, 1800); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(texto).then(hecho, () => fugaz('Selecciónala y cópiala a mano'));
    else fugaz('Selecciónala y cópiala a mano');
  }
  function campo(etiqueta, nombre, ph, valor) {
    const l = document.createElement('label'); l.textContent = etiqueta;
    const i = document.createElement('input'); i.name = nombre; i.placeholder = ph; i.autocomplete = 'off'; i.maxLength = nombre === 'nombre' ? 40 : 120;
    if (valor) i.value = valor;
    l.appendChild(i); return l;
  }
  function parrafo(texto, clase) { const p = document.createElement('p'); p.className = clase || 'd'; p.textContent = texto; return p; }
  function bloqueCopiar(etiqueta, texto, rotulo) {
    const d = document.createElement('div'); d.className = 'copiar';
    d.appendChild(parrafo(etiqueta, 'chico'));
    const c = document.createElement('code'); c.className = 'llave'; c.textContent = texto; d.appendChild(c);
    d.appendChild(boton(rotulo, 'boton', (b) => copiar(texto, b)));
    return d;
  }
  function pintarServidor(ev) {
    const m = nuevoMsg('claude');
    const c = document.createElement('div'); c.className = 'revisa decide tarjeta-servidor';
    c.innerHTML = '<span class="que"></span><span class="t"></span><div class="cuerpo-srv"></div>';
    $('.que', c).textContent = ev.que || 'Tu servidor';
    $('.t', c).textContent = ev.titulo || '¿Dónde la publicamos?';
    if (ev.texto) $('.t', c).after(parrafo(ev.texto));
    m.appendChild(c);
    tarjetasSrv.forEach((t) => { t.viva = false; pintarPaso(t); });
    const t = { ev, el: c, paso: null, alias: null, motivo: null, viva: true, hecha: null };
    tarjetasSrv.push(t);
    tarjetas[ev.n] = { ev, el: c };
    if (vistaSrv) pintarPaso(t); else cargarServidores();
  }
  // Un «Publícala en …» después de la tarjeta la da por hecha.
  function resolverServidor(texto) {
    const t = tarjetasSrv[tarjetasSrv.length - 1];
    if (t && t.viva && /^(Publícala en|Quítala de) «/.test(texto || '')) { t.viva = false; t.hecha = texto; pintarPaso(t); }
  }
  function pintarPaso(t) {
    const cuerpo = $('.cuerpo-srv', t.el); cuerpo.innerHTML = '';
    if (!t.viva) {
      t.el.classList.add('vista');
      $('.que', t.el).textContent = '✓ Tu servidor';
      cuerpo.appendChild(parrafo(t.hecha ? t.hecha.replace(/^Publícala en/, 'Elegiste publicarla en').replace(/^Quítala de/, 'Elegiste quitarla de') : 'Hay una tarjeta más reciente abajo.', 'd'));
      return;
    }
    if (!vistaSrv) { cuerpo.appendChild(parrafo('Cargando tus servidores…')); return; }
    const lista = vistaSrv.servidores || [];
    const paso = t.paso || (lista.length ? 'elegir' : 'pregunta');
    const fila = () => { const f = document.createElement('div'); f.className = 'fila'; cuerpo.appendChild(f); return f; };
    const ir_ = (p, extra) => { Object.assign(t, { paso: p }, extra || {}); pintarPaso(t); };
    const srv = lista.find((s) => s.alias === t.alias);
    if (paso === 'pregunta') {
      cuerpo.appendChild(parrafo('Para publicarla hace falta un servidor tuyo en internet (un «VPS»). ¿Ya tienes uno?'));
      const f = fila();
      f.appendChild(boton('Sí, ya tengo uno', 'ir-a', () => ir_('agregar')));
      f.appendChild(boton('Todavía no', 'boton', () => mandar('Todavía no tengo un servidor. ¿Qué tengo que contratar y cómo?')));
      cuerpo.appendChild(parrafo('Si todavía no lo tienes, Claude te explica qué contratar. Cuando lo tengas, vuelve aquí y pulsa «Sí, ya tengo uno».', 'chico sub'));
    } else if (paso === 'elegir') {
      cuerpo.appendChild(parrafo('Elige en cuál la publico:'));
      const ul = document.createElement('div'); ul.className = 'lista-srv';
      for (const s of lista) {
        const r = document.createElement('div'); r.className = 'srv' + (vistaSrv.elegido === s.alias ? ' elegido' : '');
        r.innerHTML = '<span><b></b><small></small></span>';
        $('b', r).textContent = s.nombre; $('small', r).textContent = s.direccion;
        r.appendChild(boton('Usar este', 'ir-a', () => comprobarSrv(t, s.alias)));
        ul.appendChild(r);
      }
      cuerpo.appendChild(ul);
      fila().appendChild(boton('➕ Agregar otro servidor', 'boton', () => ir_('agregar')));
    } else if (paso === 'agregar') {
      cuerpo.appendChild(parrafo('Ponle un nombre que reconozcas y escribe su dirección: la IP que te dio tu proveedor al crearlo (o su nombre, si tiene).'));
      const f = document.createElement('form'); f.className = 'pub-form';
      f.appendChild(campo('Nombre', 'nombre', 'Mi servidor'));
      f.appendChild(campo('Dirección', 'direccion', '203.0.113.10'));
      f.appendChild(parrafo('Se queda en tu computadora: en el proyecto sólo se apunta el nombre del servidor (y, sin dominio, la dirección de prueba de tu app, que lleva su IP).', 'chico sub'));
      const enviar = document.createElement('button'); enviar.className = 'cta'; enviar.textContent = 'Crear su llave →'; f.appendChild(enviar);
      f.onsubmit = async (e) => {
        e.preventDefault(); enviar.disabled = true;
        try {
          const r = await api('/api/servidor', { accion: 'agregar', nombre: f.nombre.value.trim(), direccion: f.direccion.value.trim() });
          await cargarServidores(); ir_('como', { alias: r.alias, motivo: null });
        } catch (err) { fugaz(err.message); enviar.disabled = false; }
      };
      cuerpo.appendChild(f);
      if (lista.length) fila().appendChild(boton('← Volver a mis servidores', 'boton', () => ir_('elegir')));
    } else if (paso === 'como' && srv) {
      // Dos caminos y ella elige (el dueño, 28-nov): hacerlo ella, o darle al
      // estudio los datos del proveedor para que lo haga él.
      cuerpo.appendChild(parrafo('Para que me deje entrar en «' + srv.nombre + '» hay que darle una llave. ¿Cómo prefieres?'));
      const op = document.createElement('div'); op.className = 'opciones-srv';
      const opcion = (titulo, texto, clase, fn) => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'opcion-srv ' + clase;
        b.innerHTML = '<b></b><span></span>'; $('b', b).textContent = titulo; $('span', b).textContent = texto;
        b.onclick = fn; op.appendChild(b);
      };
      opcion('Lo hago yo', 'Copio una llave y la pego en el panel de mi proveedor (o en su consola).', '', () => ir_('llave'));
      opcion('Hazlo tú', 'Te doy la contraseña de root que me dio el proveedor y tú dejas la llave.', '', () => ir_('contrasena'));
      cuerpo.appendChild(op);
    } else if (paso === 'contrasena' && srv) {
      cuerpo.appendChild(parrafo('Pega la contraseña de root que te dio tu proveedor al crear «' + srv.nombre + '» (en su panel o en el correo de bienvenida).'));
      const f = document.createElement('form'); f.className = 'pub-form';
      const i = campoSecreto(); i.name = 'contrasena';
      i.placeholder = 'Contraseña de root'; i.setAttribute('aria-label', 'Contraseña de root');
      f.appendChild(i);
      f.appendChild(parrafo('La uso una sola vez, para dejar tu llave en el servidor. No se guarda en ningún sitio y Claude no la ve.', 'chico sub'));
      if (t.motivo) f.appendChild(parrafo(t.motivo, 'mal'));
      const enviar = document.createElement('button'); enviar.className = 'cta'; enviar.textContent = 'Entrar y dejar la llave'; f.appendChild(enviar);
      f.onsubmit = async (e) => {
        e.preventDefault(); if (!i.value) return; enviar.disabled = true; i.disabled = true;
        enviar.textContent = 'Entrando en tu servidor…';
        const valor = i.value; i.value = '';
        try {
          const r = await api('/api/servidor', { accion: 'contrasena', servidor: srv.alias, contrasena: valor });
          ir_(r.entra ? 'cerrar' : 'contrasena', { motivo: r.entra ? null : r.motivo });
        } catch (err) { ir_('contrasena', { motivo: err.message }); }
      };
      cuerpo.appendChild(f);
      fila().appendChild(boton('Prefiero hacerlo yo', 'boton', () => ir_('llave', { motivo: null })));
    } else if (paso === 'cerrar' && srv) {
      cuerpo.appendChild(parrafo('✓ Dejé tu llave en «' + srv.nombre + '» y ya entro con ella, sin contraseña.', 'bien'));
      cuerpo.appendChild(parrafo('¿Cierro la entrada con contraseña? Así nadie puede entrar probando contraseñas. Tú sigues entrando con la llave desde esta computadora, y con la contraseña en la consola del panel de tu proveedor.'));
      if (t.motivo) cuerpo.appendChild(parrafo(t.motivo, 'mal'));
      const f = fila();
      f.appendChild(boton('Sí, ciérrala (recomendado)', 'cta', async () => {
        try {
          const r = await api('/api/servidor', { accion: 'cerrar_contrasena', servidor: srv.alias });
          if (r.hecho) { fugaz(r.motivo); ir_('listo', { motivo: null }); } else ir_('cerrar', { motivo: r.motivo });
        } catch (err) { ir_('cerrar', { motivo: err.message }); }
      }));
      f.appendChild(boton('Déjala así', 'boton', () => ir_('listo', { motivo: null })));
    } else if (paso === 'llave' && srv) {
      cuerpo.appendChild(parrafo('Ahora dale a «' + srv.nombre + '» esta llave, para que me deje entrar. Es la parte pública: se puede pegar sin miedo.'));
      cuerpo.appendChild(bloqueCopiar('1 · En el panel de tu proveedor, busca «SSH keys» (o «Claves SSH»), añade una y pega esto:', srv.publica || '', '📋 Copiar la llave'));
      if (srv.consola) cuerpo.appendChild(bloqueCopiar('O bien, si tu proveedor tiene «Consola»: entra como root y pega esta línea (y Enter):', srv.consola, '📋 Copiar la línea'));
      cuerpo.appendChild(parrafo('Si el servidor ya estaba creado y el panel sólo deja poner llaves al crearlo, usa la consola, o reinstálalo eligiendo esa llave.', 'chico sub'));
      if (t.motivo) cuerpo.appendChild(parrafo('Todavía no entra: ' + t.motivo, 'mal'));
      const f = fila();
      f.appendChild(boton(t.motivo ? 'Volver a comprobar' : 'Ya la pegué, comprobar', 'cta', () => comprobarSrv(t, srv.alias)));
      if (t.motivo) f.appendChild(boton('Cambiar la dirección', 'boton', () => ir_('direccion')));
      f.appendChild(boton('Mejor hazlo tú', 'boton', () => ir_('contrasena', { motivo: null })));
    } else if (paso === 'direccion' && srv) {
      cuerpo.appendChild(parrafo('Si recreaste «' + srv.nombre + '», tendrá otra dirección. La llave sigue siendo la misma.'));
      const f = document.createElement('form'); f.className = 'pub-form';
      f.appendChild(campo('Dirección nueva', 'direccion', '203.0.113.10', srv.direccion));
      const enviar = document.createElement('button'); enviar.className = 'cta'; enviar.textContent = 'Guardar'; f.appendChild(enviar);
      f.onsubmit = async (e) => {
        e.preventDefault(); enviar.disabled = true;
        try { await api('/api/servidor', { accion: 'direccion', servidor: srv.alias, direccion: f.direccion.value.trim() }); await cargarServidores(); ir_('llave', { motivo: null }); }
        catch (err) { fugaz(err.message); enviar.disabled = false; }
      };
      cuerpo.appendChild(f);
    } else if (paso === 'listo' && srv) {
      cuerpo.appendChild(parrafo('✓ Entro en «' + srv.nombre + '» con su llave.', 'bien'));
      const f = fila();
      f.appendChild(boton('🚀 Publicar en «' + srv.nombre + '»', 'cta', () => publicarEn(srv.alias)));
      f.appendChild(boton('Otro servidor', 'boton', () => ir_(lista.length > 1 ? 'elegir' : 'agregar')));
    } else {
      ir_(lista.length ? 'elegir' : 'pregunta');
    }
  }
  async function comprobarSrv(t, alias) {
    Object.assign(t, { alias, paso: 'comprobando' });
    const cuerpo = $('.cuerpo-srv', t.el); cuerpo.innerHTML = '';
    cuerpo.appendChild(parrafo('Conectándome a tu servidor…'));
    try {
      const r = await api('/api/servidor', { accion: 'comprobar', servidor: alias });
      Object.assign(t, r.entra ? { paso: 'listo', motivo: null } : { paso: 'llave', motivo: r.motivo });
    } catch (e) { Object.assign(t, { paso: 'llave', motivo: e.message }); }
    pintarPaso(t);
  }

  // Un secreto suyo: texto tapado y no `type=password`. Chrome y Edge no hacen
  // caso de autocomplete=off en un campo de contraseña y ofrecen guardarla en
  // su almacén: la de root acabaría en el disco (revisor, 28-nov).
  function campoSecreto() {
    const i = document.createElement('input');
    i.type = 'text'; i.className = 'secreto'; i.autocomplete = 'off'; i.spellcheck = false;
    i.setAttribute('autocapitalize', 'off'); i.setAttribute('data-1p-ignore', ''); i.setAttribute('data-lpignore', 'true');
    return i;
  }

  // ── un dato suyo que va directo a su servidor (la tarjeta «valor») ──
  function pintarValor(ev) {
    const m = nuevoMsg('claude');
    const c = document.createElement('div'); c.className = 'revisa decide tarjeta-valor';
    c.innerHTML = '<span class="que"></span><span class="t"></span><form class="pub-form"></form>';
    $('.que', c).textContent = ev.que || 'Un dato tuyo';
    $('.t', c).textContent = ev.titulo || 'Pega aquí tu dato';
    if (ev.texto) $('.t', c).after(parrafo(ev.texto));
    const f = $('form', c);
    const i = campoSecreto(); i.placeholder = 'Pégalo aquí'; i.setAttribute('aria-label', ev.clave || 'valor');
    f.appendChild(i);
    f.appendChild(parrafo('Va directo al .env de tu servidor: no se guarda aquí y Claude no lo ve.', 'chico sub'));
    const enviar = document.createElement('button'); enviar.className = 'cta'; enviar.textContent = 'Guardar en mi servidor'; f.appendChild(enviar);
    f.onsubmit = async (e) => {
      e.preventDefault(); if (!i.value.trim()) return; enviar.disabled = true;
      try { await api('/api/valor', { tarjeta: ev.n, valor: i.value }); i.value = ''; fugaz('Guardado en tu servidor'); sondear(); }
      catch (err) { fugaz(err.message); enviar.disabled = false; }
    };
    m.appendChild(c);
    tarjetas[ev.n] = { ev, el: c };
  }

  // ── las copias de seguridad (C-0517, 28-nov): dónde, y su Google Drive ──
  // Ella elige y ella conecta: Claude sólo pone la tarjeta. El permiso de
  // Google lo da en su navegador; el token nace en su servidor y se queda allí.
  const tarjetasCopias = [];
  function cuando(iso) {
    if (!iso) return 'ninguna todavía';
    const d = new Date(iso); const dias = Math.floor((Date.now() - d.getTime()) / 86400000);
    const hh = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    if (dias <= 0 && new Date().toDateString() === d.toDateString()) return 'hoy a las ' + hh;
    if (dias <= 1) return 'ayer a las ' + hh;
    return 'hace ' + dias + ' días';
  }
  function pintarCopias(ev) {
    const m = nuevoMsg('claude');
    const c = document.createElement('div'); c.className = 'revisa decide tarjeta-servidor tarjeta-copias';
    c.innerHTML = '<span class="que"></span><span class="t"></span><div class="cuerpo-srv"></div>';
    $('.que', c).textContent = ev.que || 'Copias de seguridad';
    $('.t', c).textContent = ev.titulo || '¿Dónde guardamos las copias?';
    if (ev.texto) $('.t', c).after(parrafo(ev.texto));
    m.appendChild(c);
    const t = { ev, el: c, drive: null, firma: null };
    tarjetasCopias.push(t);
    pintarCopiasCuerpo(t);
  }
  function pintarCopiasCuerpo(t) {
    const cp = (estado && estado.copias) || {};
    const firma = JSON.stringify([cp.donde, cp.drive, cp.drive_ultima, cp.ultima, cp.en_tu_computadora, t.drive]);
    if (t.firma === firma) return;
    t.firma = firma;
    const cuerpo = $('.cuerpo-srv', t.el); cuerpo.innerHTML = '';
    const fila = () => { const f = document.createElement('div'); f.className = 'fila'; cuerpo.appendChild(f); return f; };
    if (!cp.donde) {
      cuerpo.appendChild(parrafo('Cada noche tu servidor guarda una copia de tu app (tus clientes, tus datos). Para no perderla si el servidor se pierde, guardo otra fuera de él. ¿Dónde?'));
      const op = document.createElement('div'); op.className = 'opciones-srv';
      const opcion = (titulo, texto, donde) => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'opcion-srv';
        b.innerHTML = '<b></b><span></span>'; $('b', b).textContent = titulo; $('span', b).textContent = texto;
        b.onclick = async () => {
          b.disabled = true;
          try { await api('/api/copias', { accion: 'elegir', donde, tarjeta: t.ev.n }); await sondear(); } catch (e) { fugaz(e.message); b.disabled = false; }
        };
        op.appendChild(b);
      };
      opcion('En tu Google Drive (Recomendada)', 'Llega aunque tu computadora esté apagada. Sólo ve la carpeta «Estudio» que crea, nada más de tu Drive.', 'drive');
      opcion('En tu computadora', 'Cada día que el estudio esté abierto me traigo la última. Sin cuenta nueva, pero sólo si la enciendes.', 'computadora');
      cuerpo.appendChild(op);
      return;
    }
    cuerpo.appendChild(parrafo('En tu servidor, la última: ' + cuando(cp.ultima) + (cp.programada ? ' (se hace sola cada noche)' : '') + '.', 'chico'));
    if (cp.donde === 'computadora') {
      cuerpo.appendChild(parrafo('Fuera del servidor: en tu computadora, en la carpeta de copias del estudio (no dentro del proyecto). Cada día que el estudio esté abierto me traigo la última.'));
      if (cp.en_tu_computadora) cuerpo.appendChild(parrafo('✓ La última que traje: ' + cuando(cp.en_tu_computadora) + '.', 'bien'));
      fila().appendChild(boton('Traer una ahora', 'boton', async () => {
        try { await api('/api/copias', { accion: 'traer' }); fugaz('Copia traída a tu computadora'); await sondear(); } catch (e) { fugaz(e.message); }
      }));
      return;
    }
    // Google Drive.
    const d = t.drive || {};
    const falla = /^fallo/.test(cp.drive_ultima || '');
    if ((d.estado === 'listo' || cp.drive === 'conectado') && !falla) {
      cuerpo.appendChild(parrafo('✓ Tu Google Drive está conectado: cada copia de la noche va también a su carpeta «Estudio».', 'bien'));
      return;
    }
    if (d.estado === 'esperando' && d.url) {
      cuerpo.appendChild(parrafo('Se abre Google: entra con tu cuenta y pulsa «Permitir». Después vuelve aquí; yo me doy cuenta solo.'));
      const a = document.createElement('a'); a.className = 'cta'; a.href = d.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
      a.textContent = '↗ Abrir Google y dar permiso'; fila().appendChild(a);
      return;
    }
    cuerpo.appendChild(parrafo('Para guardarlas en tu Google Drive, dale permiso una vez. Sólo podré ver la carpeta «Estudio» que creo yo.'));
    if (d.estado === 'fallo' && d.motivo) cuerpo.appendChild(parrafo(d.motivo, 'mal'));
    else if (falla) cuerpo.appendChild(parrafo('La última vez no llegó a tu Drive: vuelve a conectarlo.', 'mal'));
    fila().appendChild(boton('Conectar mi Google Drive', 'cta', async (b) => {
      b.textContent = 'Preparando tu servidor…';
      try { t.drive = await api('/api/copias', { accion: 'drive' }); } catch (e) { t.drive = { estado: 'fallo', motivo: e.message }; }
      t.firma = null; pintarCopiasCuerpo(t);
      if (t.drive.estado === 'esperando') esperarDrive(t);
    }));
  }
  async function esperarDrive(t) {
    for (let i = 0; i < 300 && t.drive && t.drive.estado === 'esperando'; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      try { t.drive = await api('/api/copias', { accion: 'drive_estado' }); } catch (e) { continue; }
    }
    t.firma = null; pintarCopiasCuerpo(t); sondear();
  }

  // Su sí antes de algo que pisa sus datos o para su app (restaurar, adoptar)
  // o que abre un puerto a internet (puerto). En «puerto», debajo de lo que
  // dice Claude va el aviso del estudio: qué queda abierto y cómo se cierra.
  const SI_CONFIRMAR = { restaurar: 'Sí, restáurala', adoptar: 'Sí, pásala', puerto: 'Sí, ábrela' };
  function pintarConfirmar(ev) {
    const m = nuevoMsg('claude');
    const c = document.createElement('div'); c.className = 'revisa decide tarjeta-servidor tarjeta-confirmar';
    c.innerHTML = '<span class="que"></span><span class="t"></span><div class="fila"></div>';
    $('.que', c).textContent = ev.que || 'Te pido un sí';
    $('.t', c).textContent = ev.titulo || '¿Lo hago?';
    if (ev.texto) $('.t', c).after(parrafo(ev.texto));
    if (ev.accion_servidor === 'puerto' && ev.aviso) c.insertBefore(parrafo(ev.aviso, 'aviso-puerta'), $('.fila', c));
    const responder_ = (si) => async () => {
      try { await api('/api/servidor', { accion: 'confirmar', tarjeta: ev.n, si }); await sondear(); alFinal(); } catch (e) { fugaz(e.message); }
    };
    $('.fila', c).appendChild(boton(SI_CONFIRMAR[ev.accion_servidor] || 'Sí', 'cta', responder_(true)));
    $('.fila', c).appendChild(boton('No', 'boton', responder_(false)));
    m.appendChild(c);
    tarjetas[ev.n] = { ev, el: c };
  }

  function pintarPublicada(ev) {
    const m = nuevoMsg('claude');
    const c = document.createElement('div'); c.className = 'revisa vista publicada';
    c.innerHTML = '<span class="que">✓ Publicada</span><span class="t">Tu app ya está en internet</span><div class="fila"></div>';
    if (ev.texto) $('.t', c).after(parrafo(ev.texto));
    if (/^https?:\/\//.test(ev.url || '')) {
      const a = document.createElement('a'); a.className = 'cta'; a.href = ev.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
      a.textContent = '↗ ' + ev.url; $('.fila', c).appendChild(a);
    }
    m.appendChild(c);
  }

  // ── «sin pedir permiso»: su aviso antes de encenderlo ──
  $('#sin-permisos').onchange = (ev) => {
    if (ev.target.checked) { ev.target.checked = false; $('#aviso-permisos').hidden = false; return; }
    api('/api/ajustes', { sin_permisos: false }).then(() => { fugaz('Claude vuelve a pedirte permiso'); sondear(); }).catch((e) => fugaz(e.message));
  };
  $('#sin-permisos-si').onclick = () => {
    $('#aviso-permisos').hidden = true;
    api('/api/ajustes', { sin_permisos: true }).then(() => { fugaz('Encendido: Claude ya no te pedirá permiso'); sondear(); }).catch((e) => fugaz(e.message));
  };
  $('#sin-permisos-no').onclick = () => { $('#aviso-permisos').hidden = true; };

  // ── sondeo: simple, y aguanta reinicios ──
  let ocupado = false, primeraCargaHecha = false;
  async function sondear() {
    if (ocupado) return; ocupado = true;
    try {
      const abajo = mensajes.scrollHeight - mensajes.scrollTop - mensajes.clientHeight < 120;
      const evs = await api('/api/eventos?desde=' + ultimoN);
      for (const ev of evs) { if (ev.n > ultimoN) { pintar(ev); ultimoN = ev.n; } }
      estado = await api('/api/estado');
      aplicarEstado();
      revisarFinVoz();
      if (evs.length && (abajo || !primeraCargaHecha)) alFinal();
      primeraCargaHecha = true;
    } catch (err) {
      $('#latido').className = 'latido libre';
      $('#estado-texto').textContent = 'sin conexión con el estudio; reintentando…';
    } finally { ocupado = false; }
  }
  // Se abre en «Conversación»: el chat empieza en el centro.
  ir('conversacion');
  setInterval(sondear, 1000);
  sondear().then(() => requestAnimationFrame(alFinal));

  // ── el resto de controles ──
  $('#abrir-charla').onclick = () => { $('#charla').classList.add('abierta'); sinLeer = 0; $('#sin-leer').hidden = true; requestAnimationFrame(alFinal); };
  $('#cerrar-charla').onclick = () => $('#charla').classList.remove('abierta');
  // Sin diálogo de «¿seguro?»: parar no pierde nada, el turno queda para «Retomar».
  $('#parar').onclick = () => api('/api/parar', {}).then(() => { fugaz('Parado: puedes retomarlo cuando quieras'); sondear(); }).catch((e) => fugaz(e.message));
  $('#compactar').onclick = () => api('/api/compactar', {}).then(() => { fugaz('Compactando la conversación'); sondear(); }).catch((e) => fugaz(e.message));
  $('#auto-compactar').onchange = (ev) => api('/api/ajustes', { autocompactar: ev.target.checked }).then(sondear).catch((e) => fugaz(e.message));
  $('#anillo-ctx').onclick = () => {
    if (movil()) {
      const u = estado && estado.uso ? Math.round(estado.uso.pct) + ' %' : 'no disponible';
      fugaz('Memoria ' + $('#ctx-valor').textContent + ' · semana ' + u + ' · ' + $('#modelo-nombre').textContent);
      return;
    }
    llevar('conversacion', '#bloque-sesion');
  };
  $('#abrir-cajon').onclick = async () => {
    $('#cajon').classList.add('abierto');
    const l = $('#lista-resp');
    try {
      const rs = await api('/api/respuestas');
      if (!rs.length) return;
      l.innerHTML = '';
      for (const r of rs.slice().reverse()) {
        const d = document.createElement('div'); d.className = 'resp';
        d.innerHTML = '<div class="q"><span></span><span></span></div><div></div>';
        d.children[0].children[0].textContent = (ICONO[r.accion] || '•') + ' ' + r.accion;
        d.children[0].children[1].textContent = [r.pagina, r.elemento, hora(r.t)].filter(Boolean).join(' · ');
        d.children[1].textContent = r.texto;
        l.appendChild(d);
      }
      const det = document.createElement('details');
      det.innerHTML = '<summary>Cómo queda en el archivo del proyecto (estudio/respuestas.jsonl)</summary><pre></pre>';
      $('pre', det).textContent = rs.map((r) => JSON.stringify(r)).join('\n');
      l.appendChild(det);
    } catch (e) { fugaz(e.message); }
  };
  $('#cerrar-cajon').onclick = () => $('#cajon').classList.remove('abierto');
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { $('#cajon').classList.remove('abierto'); $('#charla').classList.remove('abierta'); } });
})();
