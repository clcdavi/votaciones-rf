/* Trofeo 3D giratorio hecho a partir de la imagen del premio.
   El cuerpo es un sólido de revolución con la silueta de la imagen, y la imagen se proyecta sobre él
   (la mitad de atrás repite el frente, así el grabado se lee de los dos lados). La medalla es un disco aparte.
   Uso: <div class="trofeo" data-trofeo><img src="trofeo.webp"></div>
   Si no hay WebGL o no carga three.js, queda la imagen. */
(function () {
  const ANCHO = 750, ALTO = 1000, CX = 375.5;         // medidas de la imagen (px)
  const MEDALLA = { cy: 176, r: 146 };
  const PERFIL = [[934,139.0],[928,143.5],[922,147.5],[916,150.5],[910,153.0],[904,155.0],[898,156.0],[892,156.5],[886,156.5],[880,157.0],[874,157.5],[868,158.0],[862,158.0],[856,158.0],[850,157.0],[844,156.0],[838,154.0],[832,152.0],[826,148.5],[820,145.0],[814,140.5],[808,135.5],[802,132.0],[796,131.5],[790,131.5],[784,131.5],[778,132.0],[772,132.0],[766,132.0],[760,133.5],[754,137.0],[748,139.5],[742,141.0],[736,142.5],[730,142.5],[724,142.5],[718,142.0],[712,140.0],[706,138.0],[700,134.0],[694,129.5],[688,123.0],[682,115.5],[676,106.5],[670,98.5],[664,90.0],[658,80.0],[652,76.5],[646,74.5],[640,73.0],[634,71.5],[628,70.5],[622,70.0],[616,69.0],[610,69.0],[604,69.0],[598,69.5],[592,70.0],[586,71.0],[580,71.5],[574,73.5],[568,74.5],[562,76.0],[556,77.5],[550,79.5],[544,81.0],[538,83.0],[532,84.5],[526,86.0],[520,88.0],[514,90.0],[508,91.0],[502,93.0],[496,95.0],[490,97.0],[484,98.5],[478,100.0],[472,102.0],[466,103.5],[460,105.5],[454,107.0],[448,109.0],[442,110.5],[436,112.0],[430,114.0],[424,115.5],[418,117.5],[412,119.0],[406,121.0],[400,122.5],[394,124.0],[388,126.0],[382,127.5],[376,129.0],[370,131.0],[364,132.5],[358,134.0],[352,136.0],[346,137.5],[340,139.0],[334,141.0],[328,142.5],[322,143.5],[320,143.5]];  // [fila, radio] de abajo hacia arriba
  const ESCALA = 1 / 50;                                    // px → unidades 3D
  const BASE = PERFIL[0][0], TOPE = 30;                     // filas inferior y superior del trofeo
  const ESTATICO = (document.currentScript && document.currentScript.dataset.estatico) || '/static/';
  const altura = fila => (BASE - fila) * ESCALA;
  // La foto está tomada un poco desde arriba: cada anillo se ve como una elipse, más abierta hacia la base.
  // Esto dice cuánto baja el frente de un anillo respecto de sus costados, para enderezarlo al envolver.
  const caida = fila => 0.16 + 0.0003 * (fila - 320);

  // Media vuelta del cuerpo entre dos filas de la imagen (desde = abajo, hasta = arriba)
  function mitadCuerpo(THREE, material, atras, desde, hasta) {
    const tramo = PERFIL.filter(p => p[0] <= desde && p[0] >= hasta);
    const puntos = [new THREE.Vector2(0, altura(tramo[0][0]))];
    for (const [fila, r] of tramo) puntos.push(new THREE.Vector2(r * ESCALA, altura(fila)));
    puntos.push(new THREE.Vector2(0, altura(tramo[tramo.length - 1][0])));
    const filas = [tramo[0][0]].concat(tramo.map(p => p[0]), [tramo[tramo.length - 1][0]]);
    const radios = [0].concat(tramo.map(p => p[1]), [0]);
    const gajos = 36, inicio = atras ? Math.PI / 2 : -Math.PI / 2;
    const geo = new THREE.LatheGeometry(puntos, gajos, inicio, Math.PI);
    const uv = geo.attributes.uv;
    for (let i = 0; i <= gajos; i++) {
      const angulo = inicio + Math.PI * i / gajos;
      const seno = Math.sin(angulo) * (atras ? -1 : 1), frente = Math.abs(Math.cos(angulo));
      for (let j = 0; j < puntos.length; j++) {
        // 0.975: no llegar al borde exacto de la silueta, donde la imagen se funde con el fondo
        uv.setXY(i * puntos.length + j, (CX + radios[j] * seno * 0.975) / ANCHO,
                 1 - (filas[j] + caida(filas[j]) * radios[j] * frente) / ALTO);
      }
    }
    uv.needsUpdate = true;
    return new THREE.Mesh(geo, material);
  }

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
    const total = altura(TOPE);
    // Cámara algo elevada, como en la foto, para que los anillos vuelvan a verse en elipse
    const camara = new THREE.PerspectiveCamera(19.5, 0.72, 0.1, 300);
    camara.position.set(0, 13.6, 59);
    camara.lookAt(0, 0, 0);
    // Solo aporta destellos: el color viene de la imagen
    const luz = new THREE.DirectionalLight(0xfff0c8, 1);
    luz.position.set(-6, 8, 10);
    escena.add(luz);

    let pendientes = 3, vivo = false;
    const cargador = new THREE.TextureLoader();
    const textura = nombre => {
      const t = cargador.load(ESTATICO + nombre, listo);
      t.generateMipmaps = false;
      t.minFilter = THREE.LinearFilter;
      return t;
    };
    // La imagen va como emisión (se ve tal cual); la luz solo suma un brillo que recorre el metal al girar
    const conImagen = t => new THREE.MeshPhongMaterial({ color: 0x000000, emissive: 0xffffff, emissiveMap: t,
                                                         specular: 0x3d2f14, shininess: 28 });
    const cuerpoMat = conImagen(textura('trofeo-cuerpo.jpg'));
    const caraMat = conImagen(textura('trofeo-medalla.jpg'));
    const reves = textura('trofeo-medalla.jpg');           // misma imagen, girada para que atrás se vea derecha
    reves.center.set(0.5, 0.5);
    reves.rotation = Math.PI;
    const dorsoMat = conImagen(reves);
    const cantoMat = new THREE.MeshPhongMaterial({ color: 0x000000, emissive: 0xb98a2c, specular: 0x6a5220, shininess: 40 });

    const radioMedalla = MEDALLA.r * ESCALA;
    const medalla = new THREE.Mesh(new THREE.CylinderGeometry(radioMedalla, radioMedalla, 0.42, 64), [cantoMat, caraMat, dorsoMat]);
    medalla.rotation.set(Math.PI / 2, Math.PI / 2, 0);     // de canto hacia arriba, con el dibujo derecho
    medalla.position.y = altura(MEDALLA.cy);

    // Gira la parte grabada (copa y medalla). El pie es liso y de revolución: al girar se ve igual,
    // así que queda quieto mostrando el frente de la imagen, con sus brillos en su lugar.
    const CINTURA = 598, TOPE_CUERPO = PERFIL[PERFIL.length - 1][0];
    const trofeo = new THREE.Group();
    trofeo.add(mitadCuerpo(THREE, cuerpoMat, false, CINTURA, TOPE_CUERPO), mitadCuerpo(THREE, cuerpoMat, true, CINTURA, TOPE_CUERPO), medalla);
    trofeo.position.y = -total / 2;
    const eje = new THREE.Group();
    eje.add(trofeo);
    const pie = mitadCuerpo(THREE, cuerpoMat, false, BASE, CINTURA);
    pie.position.y = -total / 2;
    escena.add(eje, pie);
    const fijo = new URLSearchParams(location.search).get('giro');   // ?giro=<radianes> deja el trofeo quieto
    if (fijo !== null) eje.rotation.y = parseFloat(fijo);

    function ajustar() {
      const w = caja.clientWidth, h = caja.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camara.aspect = w / h;
      camara.updateProjectionMatrix();
    }
    function pintar() { if (vivo) renderer.render(escena, camara); }
    function listo() {
      if (--pendientes) return;
      vivo = true;                                          // recién ahora se oculta la imagen de respaldo
      ajustar();
      caja.appendChild(renderer.domElement);
      caja.classList.add('vivo');
      pintar();
    }
    if (window.ResizeObserver) new ResizeObserver(() => { ajustar(); pintar(); }).observe(caja);

    const quieto = fijo !== null || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let antes = null;
    function cuadro(t) {
      if (antes !== null && !document.hidden && !quieto) eje.rotation.y += Math.min(t - antes, 100) / 1000 * 0.9;
      antes = t;
      pintar();
      if (!quieto || !vivo) requestAnimationFrame(cuadro);
    }
    requestAnimationFrame(cuadro);
  }

  window.Trofeo = { montar };
  const iniciar = () => document.querySelectorAll('[data-trofeo]').forEach(montar);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
})();
