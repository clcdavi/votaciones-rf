/* Trofeo 3D giratorio: réplica del premio modelada con three.js.
   Uso: <div class="trofeo" data-trofeo><img src="trofeo.jpg"></div>
   Si no hay WebGL o no carga three.js, queda la foto. */
(function () {
  const ORO = '#E3B23C', ORO_OSCURO = '#9C6F12';
  const ALTO = 7.2;
  // Perfil del cuerpo: (altura, radio). Base ancha, cuello angosto y copa que se abre.
  const PERFIL = [[0, 2.5], [0.9, 2.5], [1.0, 2.3], [2.3, 2.3], [2.45, 2.1], [2.7, 1.6], [3.2, 1.2],
                  [3.9, 1.0], [4.5, 1.08], [5.3, 1.35], [6.2, 1.75], [7.0, 2.05], [ALTO, 2.1]];

  function radio(y) {
    for (let i = 1; i < PERFIL.length; i++) {
      const [y0, r0] = PERFIL[i - 1], [y1, r1] = PERFIL[i];
      if (y <= y1) return r0 + (r1 - r0) * (y - y0) / (y1 - y0);
    }
    return PERFIL[PERFIL.length - 1][1];
  }

  function lienzo(lado) {
    const c = document.createElement('canvas');
    c.width = c.height = lado;
    const x = c.getContext('2d');
    x.fillStyle = ORO;
    x.fillRect(0, 0, lado, lado);
    return [c, x];
  }

  function texturaCuerpo(THREE) {
    const [c, x] = lienzo(1024);
    x.globalAlpha = 0.07;                       // vetas finas, como las capas de impresión
    x.fillStyle = '#6b4700';
    for (let y = 0; y < 1024; y += 7) x.fillRect(0, y, 1024, 2);
    x.globalAlpha = 1;
    x.fillStyle = ORO_OSCURO;
    x.textAlign = 'center';
    x.textBaseline = 'middle';
    const fila = alto => (1 - alto / ALTO) * 1024;
    const escribir = (texto, fuente, u, alto) => {
      x.save();
      x.translate(u * 1024, fila(alto));
      x.scale(0.68, 1);                         // compensa el estiramiento al envolver la copa
      x.font = fuente;
      x.fillText(texto, 0, 0);
      x.restore();
    };
    for (const u of [0, 0.5, 1]) {              // grabado al frente y atrás, alineado con la medalla
      escribir('♛', '64px serif', u, 6.68);
      escribir('RF', 'italic 700 132px Georgia, "Times New Roman", serif', u, 6.0);
      escribir('AWARDS', '700 50px Georgia, "Times New Roman", serif', u, 5.38);
      escribir('—✦—', '34px serif', u, 5.0);
    }
    return new THREE.CanvasTexture(c);
  }

  function texturaMedalla(THREE, alListo) {
    const [c, x] = lienzo(512);
    const aro = () => {
      x.strokeStyle = ORO_OSCURO;
      x.lineWidth = 22;
      x.beginPath();
      x.arc(256, 256, 232, 0, Math.PI * 2);
      x.stroke();
    };
    aro();
    const textura = new THREE.CanvasTexture(c);
    const reverso = new THREE.CanvasTexture(c);   // misma imagen, girada para la cara de atrás
    reverso.center.set(0.5, 0.5);
    reverso.rotation = Math.PI;
    const img = new Image();
    img.onload = function () {
      const [t, tx] = lienzo(512);
      tx.drawImage(img, 0, 0, 512, 512);
      const px = tx.getImageData(0, 0, 512, 512), d = px.data;
      const claro = [0xE3, 0xB2, 0x3C], oscuro = [0x9C, 0x6F, 0x12];
      for (let i = 0; i < d.length; i += 4) {
        const n = i / 4, dx = (n % 512) - 256, dy = Math.floor(n / 512) - 256;
        const dentro = Math.hypot(dx, dy) < 205;  // solo el dibujo; el aro del logo se redibuja
        const luz = (d[i] + d[i + 1] + d[i + 2]) / 3;
        const m = dentro ? Math.max(0, Math.min(1, (luz - 70) / 110)) : 1;
        for (let k = 0; k < 3; k++) d[i + k] = oscuro[k] + (claro[k] - oscuro[k]) * m;
        d[i + 3] = 255;
      }
      x.putImageData(px, 0, 0);
      aro();
      textura.needsUpdate = reverso.needsUpdate = true;
      alListo();
    };
    img.src = RUTA_LOGO;
    return [textura, reverso];
  }

  const RUTA_LOGO = (document.currentScript && document.currentScript.dataset.logo) || '/static/logo.jpg';

  function montar(caja) {
    const THREE = window.THREE;
    if (!THREE || caja.dataset.montado) return;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
    } catch (e) { return; }
    caja.dataset.montado = '1';
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

    const escena = new THREE.Scene();
    const camara = new THREE.PerspectiveCamera(28, 0.72, 0.1, 100);
    camara.position.set(0, 1.6, 25.5);
    camara.lookAt(0, 0.2, 0);
    escena.add(new THREE.HemisphereLight(0xfff4d6, 0x6b4a10, 0.62));
    const principal = new THREE.DirectionalLight(0xffffff, 0.5);
    principal.position.set(7, 10, 6);
    const relleno = new THREE.DirectionalLight(0xffdf9a, 0.28);
    relleno.position.set(-9, 2, 6);
    escena.add(principal, relleno);

    const puntos = [new THREE.Vector2(0, 0)];
    for (let i = 0; i <= 60; i++) { const y = ALTO * i / 60; puntos.push(new THREE.Vector2(radio(y), y)); }
    puntos.push(new THREE.Vector2(0, ALTO));
    const brillo = { specular: 0x8a6a20, shininess: 55 };
    const cuerpo = new THREE.Mesh(new THREE.LatheGeometry(puntos, 72),
                                  new THREE.MeshPhongMaterial(Object.assign({ map: texturaCuerpo(THREE) }, brillo)));
    const mate = { specular: 0x3a2a08, shininess: 25 };
    const [frente, reverso] = texturaMedalla(THREE, () => pintar());
    const cara = new THREE.MeshPhongMaterial(Object.assign({ map: frente }, mate));
    const dorso = new THREE.MeshPhongMaterial(Object.assign({ map: reverso }, mate));
    const canto = new THREE.MeshPhongMaterial(Object.assign({ color: 0xE3B23C }, brillo));
    const medalla = new THREE.Mesh(new THREE.CylinderGeometry(2.15, 2.15, 0.5, 72), [canto, cara, dorso]);
    medalla.rotation.set(Math.PI / 2, Math.PI / 2, 0);   // de canto hacia arriba, con el dibujo derecho
    medalla.position.y = ALTO + 2.0;

    const trofeo = new THREE.Group();
    trofeo.add(cuerpo, medalla);
    trofeo.position.y = -5.6;
    const eje = new THREE.Group();
    eje.add(trofeo);
    eje.rotation.y = -0.5;
    const fijo = new URLSearchParams(location.search).get('giro');
    if (fijo !== null) eje.rotation.y = parseFloat(fijo);
    escena.add(eje);

    function ajustar() {
      const w = caja.clientWidth, h = caja.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camara.aspect = w / h;
      camara.updateProjectionMatrix();
    }
    function pintar() { renderer.render(escena, camara); }

    ajustar();
    caja.appendChild(renderer.domElement);
    caja.classList.add('vivo');
    if (window.ResizeObserver) new ResizeObserver(() => { ajustar(); pintar(); }).observe(caja);

    const quieto = fijo !== null || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let antes = null;
    function cuadro(t) {
      if (antes !== null && !document.hidden) eje.rotation.y += Math.min(t - antes, 100) / 1000 * 0.9;
      antes = t;
      pintar();
      if (!quieto) requestAnimationFrame(cuadro);
    }
    requestAnimationFrame(cuadro);
  }

  window.Trofeo = { montar };
  const iniciar = () => document.querySelectorAll('[data-trofeo]').forEach(montar);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
})();
