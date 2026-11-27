// Los componentes de las páginas del estudio (skill `estudio`). Corre dentro
// de la página, encerrada en un origen opaco: no puede tocar el estudio ni
// pedir nada. Lo que ella contesta sale por postMessage al estudio, que es
// quien lo guarda; lo que el estudio le pide (hacer latir algo, recordar lo
// ya contestado) entra igual.
(() => {
  'use strict';
  const PAGINA = window.ESTUDIO_PAGINA || '';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  function mandar(accion, texto, elemento) {
    // '*' porque desde un origen opaco no se puede nombrar el del estudio; el
    // estudio comprueba que el mensaje viene de su marco.
    window.parent.postMessage({ tipo: 'respuesta', pagina: PAGINA, elemento: elemento || null, accion, texto }, '*');
  }

  // ── medidores: <span class="barra bien" data-valor="4" data-de="5"> ──
  $$('.barra[data-valor]').forEach((b) => {
    const v = Number(b.dataset.valor) || 0, de = Number(b.dataset.de) || 5;
    b.innerHTML = '';
    for (let k = 0; k < de; k++) { const i = document.createElement('i'); if (k < v) i.className = 'on'; b.appendChild(i); }
    b.setAttribute('aria-label', v + ' de ' + de);
  });

  // ── qué funciona: el círculo lo pone el componente ──
  $$('.funciona .check').forEach((c) => {
    if ($('.c', c)) return;
    const s = document.createElement('span'); s.className = 'c'; s.textContent = c.classList.contains('si') ? '✓' : '○';
    c.prepend(s);
  });

  // ── navegador: la barra con la dirección ──
  $$('.navegador').forEach((n) => {
    if ($('.barra-nav', n)) return;
    const b = document.createElement('div'); b.className = 'barra-nav';
    b.innerHTML = '<i></i><i></i><i></i><span class="url"></span>';
    $('.url', b).textContent = '🔒 ' + (n.dataset.url || 'tu-app.ejemplo');
    n.prepend(b);
  });

  // ── teléfono o computadora ──
  $$('.dispositivos').forEach((g) => {
    const bs = $$('[data-ver]', g);
    const ver = (v) => { bs.forEach((b) => b.classList.toggle('sel', b.dataset.ver === v)); $$('[data-dispositivo]').forEach((x) => { x.hidden = x.dataset.dispositivo !== v; }); };
    bs.forEach((b) => b.addEventListener('click', () => ver(b.dataset.ver)));
    const sel = bs.find((b) => b.classList.contains('sel')) || bs[0];
    if (sel) ver(sel.dataset.ver);
  });

  // ── pantallas del teléfono: .app[data-app] y [data-ir-app] ──
  let comentando = false;
  function irApp(id) {
    $$('.app').forEach((a) => a.classList.toggle('activa', a.dataset.app === id));
    $$('.pasos-tel [data-ir-app]').forEach((b) => b.classList.toggle('sel', b.dataset.irApp === id));
    $$('.pin[data-app]').forEach((p) => { p.hidden = p.dataset.app !== id; });
  }
  if ($('.app') && !$('.app.activa')) irApp($('.app').dataset.app);
  document.addEventListener('click', (e) => {
    if (comentando) return;
    const d = e.target.closest('[data-ir-app]'); if (d) irApp(d.dataset.irApp);
  });

  // ── elegir: [data-elige="Nombre de la decisión"] con hijos [data-opcion] ──
  function elegir(grupo, op) {
    $$('[data-opcion]', grupo).forEach((x) => x.classList.toggle('elegida', x === op));
    const aviso = $('[data-eleccion]', grupo.closest('.tarjeta') || document);
    if (aviso) aviso.textContent = 'Elegiste ' + op.dataset.opcion + '. Claude lo apunta en el proyecto con su porqué.';
  }
  $$('[data-elige]').forEach((grupo) => {
    if (grupo.classList.contains('linea-tiempo')) return;
    $$('[data-opcion]', grupo).forEach((op) => {
      const disparador = $('.elegir', op) || op;
      disparador.addEventListener('click', (e) => {
        e.stopPropagation();
        elegir(grupo, op);
        mandar('elige', op.dataset.opcion, grupo.dataset.elige);
      });
    });
  });

  // ── el bloque ✋ ¿Así es?: [data-accion] y [data-falta] ──
  const notas = [];
  function abrirFalta(r, prefijo) {
    const c = $('.caja-falta', r); if (!c) return;
    c.hidden = false;
    const t = $('textarea', c);
    if (prefijo) t.value = prefijo;
    t.focus();
  }
  $$('.responder').forEach((r) => {
    $$('[data-accion]', r).forEach((b) => b.addEventListener('click', () => {
      let texto = b.dataset.texto || b.textContent.trim();
      const n = notas.filter((x) => x.guardada).length;
      if (n) texto += ' (con ' + n + (n === 1 ? ' nota' : ' notas') + ' en la página)';
      mandar(b.dataset.accion, texto, 'responder');
      r.classList.add('hecho');
    }));
    const falta = $('[data-falta]', r);
    if (falta) {
      const c = document.createElement('div'); c.className = 'caja-falta'; c.hidden = true;
      c.innerHTML = '<textarea></textarea><div class="fila"><button class="cta">Mandar a Claude</button></div>';
      $('textarea', c).placeholder = falta.dataset.falta || 'Cuéntale qué falta o qué cambiarías…';
      r.appendChild(c);
      falta.addEventListener('click', () => { if (c.hidden) abrirFalta(r); else c.hidden = true; });
      $('.cta', c).addEventListener('click', () => {
        const t = $('textarea', c); if (!t.value.trim()) { t.focus(); return; }
        mandar('comenta', t.value.trim(), 'responder'); t.value = ''; c.hidden = true;
        r.classList.add('hecho');
      });
    }
  });

  // ── cajas de un diagrama: .nodo[data-nodo] abre «Falta algo» con su nombre ──
  const comentados = [];
  $$('.nodo[data-nodo]').forEach((n) => n.addEventListener('click', () => {
    const r = $('.responder'); if (!r) return;
    const nombre = n.dataset.nodo;
    abrirFalta(r, '«' + nombre + '»: ');
    if (!comentados.includes(nombre)) comentados.push(nombre);
    n.classList.add('comentado');
    const aviso = $('[data-comentando]', r); if (aviso) aviso.textContent = 'Comentando: ' + comentados.join(', ');
  }));

  // ── alfileres: [data-comentable="nombre"] ──
  const comentables = $$('[data-comentable]');
  if (comentables.length) {
    let caja = $('[data-comentarios]');
    if (!caja) {
      caja = document.createElement('div'); caja.className = 'tarjeta'; caja.setAttribute('data-comentarios', '');
      const antes = $('.responder');
      if (antes) antes.before(caja); else document.body.appendChild(caja);
    }
    if (!$('.comentarios-lista', caja)) {
      caja.insertAdjacentHTML('beforeend', '<div class="fila" style="justify-content:space-between"><h3>Tus comentarios</h3><button class="boton modo-comentar">📍 Comentar</button></div><p class="sub chico ayuda-comentar"></p><div class="comentarios-lista"><div class="vacio">Sin comentarios todavía</div></div>');
    }
    const ayuda = $('.ayuda-comentar', caja), lista = $('.comentarios-lista', caja), boton = $('.modo-comentar', caja);
    const AYUDA = 'Pulsa «Comentar» y toca el sitio exacto de lo que cambiarías.';
    ayuda.textContent = AYUDA;
    boton.addEventListener('click', () => {
      comentando = !comentando;
      comentables.forEach((c) => c.classList.toggle('comentando', comentando));
      boton.textContent = comentando ? '✕ Dejar de comentar' : '📍 Comentar';
      ayuda.textContent = comentando ? 'Toca donde va tu nota.' : AYUDA;
    });
    comentables.forEach((c) => c.addEventListener('click', (e) => {
      if (!comentando) return;
      // En captura: que tocar para comentar no pulse también lo de debajo.
      e.preventDefault(); e.stopPropagation();
      const r = c.getBoundingClientRect();
      const x = Math.round(((e.clientX - r.left) / r.width) * 100), y = Math.round(((e.clientY - r.top) / r.height) * 100);
      const app = $('.app.activa', c);
      const donde = app ? app.dataset.app : c.dataset.comentable;
      const n = notas.length + 1;
      const pin = document.createElement('div'); pin.className = 'pin'; pin.innerHTML = '<span></span>';
      pin.firstChild.textContent = n; pin.style.left = x + '%'; pin.style.top = y + '%';
      if (app) pin.dataset.app = app.dataset.app;
      c.appendChild(pin);
      const nota = { n, donde, x, y, guardada: false }; notas.push(nota);
      const vacio = $('.vacio', lista); if (vacio) vacio.remove();
      const fila = document.createElement('div'); fila.className = 'coment';
      fila.innerHTML = '<span class="num"></span><div><textarea placeholder="¿Qué cambiarías aquí?"></textarea><div class="fila" style="margin-top:6px"><button class="boton">Guardar nota</button><span class="chico sub"></span></div></div>';
      $('.num', fila).textContent = n; $('.chico', fila).textContent = '«' + donde + '»';
      $('button', fila).addEventListener('click', () => {
        const t = $('textarea', fila).value.trim(); if (!t) { $('textarea', fila).focus(); return; }
        mandar('comenta', t, 'punto ' + n + ' · ' + donde + ' (' + x + ' %, ' + y + ' %)');
        nota.guardada = true;
        $('button', fila).disabled = true; $('button', fila).textContent = '✓ Guardada';
      });
      lista.appendChild(fila);
      $('textarea', fila).focus();
    }, true));
  }

  // ── línea de tiempo: <div class="linea-tiempo" data-elige=… data-max=48 data-valor=12 data-unidad="h antes" data-frase="… {v} …"> ──
  $$('.linea-tiempo').forEach((l) => {
    const min = Number(l.dataset.min) || 1, max = Number(l.dataset.max) || 48, unidad = l.dataset.unidad || '';
    l.innerHTML = '<div class="riel"><div class="libre"></div><div class="pierde"></div></div><div class="marca"><b></b></div><div class="fin"></div><input type="range">';
    $('.fin', l).textContent = l.dataset.icono || '🏁';
    const input = $('input', l);
    input.min = min; input.max = max; input.value = Number(l.dataset.valor) || min;
    input.setAttribute('aria-label', l.dataset.elige || 'Valor');
    let frase = l.nextElementSibling && l.nextElementSibling.classList.contains('frase-politica') ? l.nextElementSibling : null;
    if (!frase && l.dataset.frase) { frase = document.createElement('p'); frase.className = 'frase-politica'; l.after(frase); }
    const texto = () => input.value + (unidad ? ' ' + unidad : '');
    const pintar = () => {
      const pct = 100 - (Number(input.value) / max) * 100;
      $('.libre', l).style.width = pct + '%'; $('.marca', l).style.left = pct + '%';
      $('.marca b', l).textContent = texto();
      if (frase && l.dataset.frase) {
        const [a, b] = l.dataset.frase.split('{v}');
        frase.textContent = a; const bb = document.createElement('b'); bb.textContent = texto(); frase.appendChild(bb);
        if (b !== undefined) frase.append(b);
      }
    };
    input.addEventListener('input', pintar);
    input.addEventListener('change', () => mandar('elige', texto(), l.dataset.elige || 'línea de tiempo'));
    l._poner = (v) => { input.value = v; pintar(); };
    pintar();
  });

  // ── lo que pide el estudio ──
  window.addEventListener('message', (e) => {
    if (e.source !== window.parent) return;
    const d = e.data || {};
    if (d.tipo === 'foco' && typeof d.selector === 'string') {
      let els = [];
      try { els = $$(d.selector); } catch (err) { return; }
      if (!els.length) return;
      const app = els[0].closest('.app');
      if (app && !app.classList.contains('activa')) irApp(app.dataset.app);
      setTimeout(() => {
        // Sólo se desplaza esta página: `scrollIntoView` movería también el
        // estudio que la contiene, y en el teléfono se esconde la cabecera.
        const caja = els[0].getBoundingClientRect();
        window.scrollTo({ top: window.scrollY + caja.top - Math.max(0, (window.innerHeight - caja.height) / 2), behavior: 'smooth' });
        els.forEach((el) => { el.classList.remove('resalta'); void el.offsetWidth; el.classList.add('resalta'); });
      }, 60);
    }
    if (d.tipo === 'contexto' && Array.isArray(d.respuestas)) {
      // Repintar lo ya contestado: abrir la página otra vez no lo borra.
      for (const r of d.respuestas) {
        if (r.elemento === 'responder' && r.accion !== 'elige') $$('.responder').forEach((x) => x.classList.add('hecho'));
        if (r.accion !== 'elige' || !r.elemento) continue;
        const grupo = $$('[data-elige]').find((g) => g.dataset.elige === r.elemento);
        if (!grupo) continue;
        if (grupo.classList.contains('linea-tiempo')) { const v = parseInt(r.texto, 10); if (!isNaN(v) && grupo._poner) grupo._poner(v); continue; }
        const op = $$('[data-opcion]', grupo).find((o) => o.dataset.opcion === r.texto);
        if (op) elegir(grupo, op);
      }
    }
  });
})();
