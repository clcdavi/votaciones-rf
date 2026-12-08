import io
import os
import re
import sqlite3
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import crear_app  # noqa: E402

VOTO = {"c_servidor": "ana", "c_joven": "sofia", "c_alegria": "rosa"}
IPS = iter(range(1, 10**6))


def config(tmp_path):
    return {"SECRET_KEY": "s", "ADMIN_PASSWORD": "clave", "TIMEZONE": "UTC",
            "DATABASE": str(tmp_path / "v.db"), "TESTING": True}


@pytest.fixture
def app(tmp_path):
    return crear_app(config(tmp_path))


def post(c, url, data=None, desde="/votar"):
    html = c.get(desde).get_data(as_text=True)
    token = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    return c.post(url, data={**(data or {}), "csrf": token}, follow_redirects=True)


def admin(app):
    c = app.test_client()
    post(c, "/admin/login", {"clave": "clave"}, "/admin/login")
    return c


def abrir(a, valor="1"):
    post(a, "/admin/estado", {"abierta": valor}, "/admin")


def visitante(app, ip=None):
    """Un celular nuevo: navegador sin cookies y con su propia IP."""
    c = app.test_client()
    n = next(IPS)
    c.environ_base["REMOTE_ADDR"] = ip or f"10.{n // 250}.0.{n % 250 + 1}"
    return c


def votar(app, voto=VOTO, ip=None, c=None):
    c = c or visitante(app, ip)
    r = c.get("/votar", follow_redirects=True)
    if r.request.path != "/votar":
        return r
    return post(c, "/votar", voto)


def datos(a):
    return a.get("/admin/datos").get_json()


def test_cerrada_por_defecto(app):
    c = app.test_client()
    assert "cerrada" in c.get("/").get_data(as_text=True)
    assert c.get("/votar", follow_redirects=True).request.path == "/"


def test_portada_sin_celular_y_un_voto_por_dispositivo(app):
    a = admin(app)
    abrir(a)
    c = visitante(app)
    portada = c.get("/").get_data(as_text=True)
    assert 'href="/votar"' in portada and 'name="telefono"' not in portada
    assert votar(app, c=c).request.path == "/gracias"
    # El mismo navegador vuelve: ve su boleta, no puede votar otra vez
    assert c.get("/votar", follow_redirects=True).request.path == "/gracias"
    assert datos(a)["total"] == 1


def test_dos_pestanas_no_duplican_ni_cambian(app):
    a = admin(app)
    abrir(a)
    c = visitante(app)
    html = c.get("/votar").get_data(as_text=True)  # dos pestañas abiertas con la misma boleta
    token = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    c.post("/votar", data={**VOTO, "csrf": token})
    r = c.post("/votar", data={**VOTO, "c_servidor": "luis", "csrf": token}, follow_redirects=True)
    assert "Ya votaste desde este dispositivo" in r.get_data(as_text=True)
    servidor = datos(a)["categorias"][0]
    assert servidor["ganadores"] == ["Ana Pérez"] and servidor["total"] == 1


def test_rechaza_boleta_incompleta_o_invalida(app):
    a = admin(app)
    abrir(a)
    assert votar(app, {**VOTO, "c_joven": "nadie"}).request.path == "/votar"
    assert votar(app, {"c_servidor": "ana"}).request.path == "/votar"
    assert datos(a)["total"] == 0


def test_cierre_bloquea_boleta_ya_abierta(app):
    a = admin(app)
    abrir(a)
    c = visitante(app)
    token = re.search(r'name="csrf" value="([^"]+)"', c.get("/votar").get_data(as_text=True)).group(1)
    abrir(a, "0")
    c.post("/votar", data={**VOTO, "csrf": token})
    assert datos(a)["total"] == 0


def test_empate_anular_y_csv(app):
    a = admin(app)
    abrir(a)
    c = visitante(app)
    votar(app, c=c)
    votar(app, {**VOTO, "c_servidor": "luis"})
    d = datos(a)
    assert sorted(d["categorias"][0]["ganadores"]) == ["Ana Pérez", "Luis Gómez"]
    assert "Servidor del año" in a.get("/admin/resultados.csv").get_data(as_text=True)
    for v in d["votantes"]:
        post(a, f"/admin/anular/{v['id']}", None, "/admin")
    assert datos(a)["total"] == 0
    assert votar(app, c=c).request.path == "/gracias"  # anular permite que ese celular vote de nuevo


def test_resultados_privados_y_login(app):
    c = app.test_client()
    for url in ("/admin", "/admin/datos", "/admin/resultados.csv", "/admin/podio"):
        assert c.get(url).status_code == 302
    assert "incorrecta" in post(c, "/admin/login", {"clave": "x"}, "/admin/login").get_data(as_text=True)
    assert c.post("/admin/estado", data={"abierta": "1"}).status_code == 302


def ids(a):
    return re.findall(r'action="/admin/nominado/(\w+)/(\w+)"', a.get("/admin").get_data(as_text=True))


def test_editor_de_categorias_y_nominados(app):
    a = admin(app)
    for cid in ("servidor", "joven", "alegria"):
        post(a, f"/admin/categoria/{cid}/borrar", None, "/admin")
    assert datos(a)["categorias"] == []

    post(a, "/admin/categoria", {"nombre": "Mejor voz"}, "/admin")
    abrir(a)
    assert not datos(a)["abierta"]  # sin nominados no se puede abrir
    cid = re.search(r'action="/admin/categoria/(\w+)/nominados"', a.get("/admin").get_data(as_text=True)).group(1)
    post(a, f"/admin/categoria/{cid}/nominados", {"nombre": "  Juan   Paz \n\nLía Sol\n"}, "/admin")
    (_, juan), (_, lia) = ids(a)
    assert [n["nombre"] for n in datos(a)["categorias"][0]["nominados"]] == ["Juan Paz", "Lía Sol"]

    abrir(a)
    assert votar(app, {f"c_{cid}": juan}).request.path == "/gracias"
    assert votar(app, {f"c_{cid}": lia}).request.path == "/gracias"

    # Abierta: se puede renombrar, no agregar ni eliminar
    post(a, f"/admin/nominado/{cid}/{juan}", {"nombre": "Juan Pablo Paz"}, "/admin")
    post(a, f"/admin/categoria/{cid}", {"nombre": "Mejor voz 2026"}, "/admin")
    post(a, f"/admin/nominado/{cid}/{lia}/borrar", None, "/admin")
    post(a, "/admin/categoria", {"nombre": "Otra"}, "/admin")
    post(a, "/admin/titulo", {"nombre": "Premios RF"}, "/admin")
    d = datos(a)
    assert len(d["categorias"]) == 1 and d["categorias"][0]["nombre"] == "Mejor voz 2026"
    assert sorted(n["nombre"] for n in d["categorias"][0]["nominados"]) == ["Juan Pablo Paz", "Lía Sol"]
    assert "Premios RF" in app.test_client().get("/").get_data(as_text=True)

    # Cerrada: eliminar un nominado borra también sus votos
    abrir(a, "0")
    post(a, f"/admin/nominado/{cid}/{lia}/borrar", None, "/admin")
    cat = datos(a)["categorias"][0]
    assert cat["total"] == 1 and cat["ganadores"] == ["Juan Pablo Paz"]


def test_los_cambios_del_panel_sobreviven_al_reinicio(app, tmp_path):
    a = admin(app)
    post(a, "/admin/categoria/servidor/borrar", None, "/admin")
    otra = crear_app(config(tmp_path))
    assert [c["nombre"] for c in datos(admin(otra))["categorias"]] == ["Joven destacado", "La sonrisa que más contagia"]


def test_un_voto_por_ip_y_se_puede_desactivar(app):
    a = admin(app)
    abrir(a)
    assert votar(app, ip="181.1.1.1").request.path == "/gracias"
    assert "desde esta conexión" in votar(app, ip="181.1.1.1").get_data(as_text=True)
    assert votar(app, ip="181.1.1.2").request.path == "/gracias"
    d = datos(a)
    assert d["total"] == 2 and d["bloqueos"] == 1 and d["votantes"][0]["ip"] == "181.1.1.2"

    post(a, "/admin/limite-ip", {"activo": "0"}, "/admin")
    assert votar(app, ip="181.1.1.1").request.path == "/gracias"

    # Anular un voto libera esa IP
    post(a, "/admin/limite-ip", {"activo": "1"}, "/admin")
    for v in datos(a)["votantes"]:
        if v["ip"] == "181.1.1.2":
            post(a, f"/admin/anular/{v['id']}", None, "/admin")
    assert votar(app, ip="181.1.1.2").request.path == "/gracias"


def test_ip_ocupada_mientras_la_boleta_estaba_abierta(app):
    a = admin(app)
    abrir(a)
    lento = visitante(app, "181.9.9.9")
    token = re.search(r'name="csrf" value="([^"]+)"', lento.get("/votar").get_data(as_text=True)).group(1)
    assert votar(app, ip="181.9.9.9").request.path == "/gracias"
    r = lento.post("/votar", data={**VOTO, "csrf": token}, follow_redirects=True)
    assert "desde esta conexión" in r.get_data(as_text=True)
    assert datos(a)["total"] == 1


def test_descripcion_foto_resumen_y_podio(app):
    a = admin(app)
    post(a, "/admin/categoria/servidor", {"nombre": "Servidor del año", "descripcion": "Quien más ayudó"}, "/admin")
    png = io.BytesIO()
    Image.new("RGB", (900, 600), "purple").save(png, "PNG")
    png.seek(0)
    r = post(a, "/admin/nominado/servidor/ana", {"nombre": "Ana Pérez", "descripcion": "Siempre presente",
                                                 "foto": (png, "ana.png")}, "/admin")
    assert "Foto y datos guardados." in r.get_data(as_text=True)
    cat = datos(a)["categorias"][0]
    assert cat["descripcion"] == "Quien más ayudó"
    foto = next(n["foto"] for n in cat["nominados"] if n["nombre"] == "Ana Pérez")
    r = app.test_client().get(f"/foto/{foto}")
    assert r.status_code == 200 and Image.open(io.BytesIO(r.data)).size == (480, 480)

    # Un archivo que no es imagen se rechaza y conserva la foto anterior
    r = post(a, "/admin/nominado/servidor/ana", {"nombre": "Ana Pérez", "foto": (io.BytesIO(b"no soy foto"), "x.jpg")}, "/admin")
    assert "No pude leer la imagen «x.jpg»" in r.get_data(as_text=True)
    assert next(n["foto"] for n in datos(a)["categorias"][0]["nominados"] if n["nombre"] == "Ana Pérez") == foto

    abrir(a)
    html = votar(app).get_data(as_text=True)
    assert "Boleta #001" in html and "Ana Pérez" in html and f"/foto/{foto}" in html and "Servidor del año" in html
    assert "Resumen" not in app.test_client().get("/gracias").get_data(as_text=True)  # otro visitante no ve nada

    assert a.get("/admin/podio").status_code == 200
    assert datos(a)["categorias"][0]["nominados"][0]["lugar"] == 1

    abrir(a, "0")
    post(a, "/admin/nominado/servidor/ana/borrar", None, "/admin")
    assert app.test_client().get(f"/foto/{foto}").status_code == 404


def test_base_anterior_con_celulares_conserva_sus_votos(tmp_path):
    con = sqlite3.connect(tmp_path / "v.db")
    con.executescript("""
        CREATE TABLE votantes (id INTEGER PRIMARY KEY, telefono TEXT NOT NULL UNIQUE, dispositivo TEXT NOT NULL, creado TEXT NOT NULL, ip TEXT);
        CREATE TABLE votos (votante_id INTEGER NOT NULL REFERENCES votantes(id) ON DELETE CASCADE, categoria_id TEXT NOT NULL,
                            nominado_id TEXT NOT NULL, PRIMARY KEY (votante_id, categoria_id));
        INSERT INTO votantes VALUES (7, '1123456789', 'abc', '2026-12-07T20:00:00+00:00', '181.5.5.5');
        INSERT INTO votos VALUES (7, 'servidor', 'luis'), (7, 'joven', 'sofia'), (7, 'alegria', 'rosa');
    """)
    con.close()
    app = crear_app(config(tmp_path))
    a = admin(app)
    d = datos(a)
    assert d["total"] == 1 and d["votantes"][0]["telefono"] == "1123456789"
    assert d["categorias"][0]["ganadores"] == ["Luis Gómez"]
    abrir(a)
    assert votar(app).request.path == "/gracias"
    assert datos(a)["total"] == 2
    assert datos(admin(crear_app(config(tmp_path))))["total"] == 2  # reiniciar no repite la migración


def test_vista_previa_y_compartir_por_whatsapp(tmp_path):
    app = crear_app({**config(tmp_path), "PUBLIC_URL": "http://203.0.113.5:8090/"})
    portada = app.test_client().get("/").get_data(as_text=True)
    assert '<meta property="og:image" content="http://203.0.113.5:8090/static/compartir.jpg">' in portada
    assert app.test_client().get("/static/compartir.jpg").status_code == 200
    panel = admin(app).get("/admin").get_data(as_text=True)
    assert "https://wa.me/?text=" in panel and "http%3A//203.0.113.5%3A8090" in panel
    assert "//203.0.113.5:8090//" not in panel


def test_sin_candado_redirige_a_la_direccion_oficial(tmp_path):
    app = crear_app({**config(tmp_path), "PUBLIC_URL": "https://votos.example.com", "TRUST_PROXY": True})
    c = app.test_client()
    r = c.get("/votar?x=1")
    assert r.status_code == 302 and r.headers["Location"] == "https://votos.example.com/votar?x=1"
    assert c.get("/", headers={"X-Forwarded-Proto": "https"}).status_code == 200
    c.environ_base["REMOTE_ADDR"] = "172.18.0.1"
    a = admin_https = app.test_client()
    html = a.get("/admin/login", headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "181.7.7.7"}).get_data(as_text=True)
    assert "Contraseña" in html


def test_sesion_vencida_en_el_panel_vuelve_al_login_sin_error(app):
    c = app.test_client()
    r = c.post("/admin/nominado/servidor/ana", data={"nombre": "X", "csrf": "viejo"}, follow_redirects=True)
    assert r.status_code == 200 and r.request.path == "/admin/login"


def test_foto_heic_de_iphone(app):
    pytest.importorskip("pillow_heif")
    a = admin(app)
    heic = io.BytesIO()
    Image.new("RGB", (640, 800), "teal").save(heic, "HEIF")
    heic.seek(0)
    post(a, "/admin/nominado/servidor/ana", {"nombre": "Ana Pérez", "foto": (heic, "IMG_0012.HEIC")}, "/admin")
    assert next(n["foto"] for n in datos(a)["categorias"][0]["nominados"] if n["nombre"] == "Ana Pérez")


def test_nueva_votacion_conserva_nominados_y_fotos(app, tmp_path):
    a = admin(app)
    cats = datos(a)["categorias"]
    con = sqlite3.connect(tmp_path / "v.db")
    cid, nid = con.execute("SELECT categoria_id, id FROM nominados LIMIT 1").fetchone()
    img = io.BytesIO()
    Image.new("RGB", (600, 800), "red").save(img, "JPEG")
    img.seek(0)
    post(a, f"/admin/nominado/{cid}/{nid}", {"nombre": "Ana", "foto": (img, "a.jpg")}, "/admin")
    foto = con.execute("SELECT foto FROM nominados WHERE categoria_id=? AND id=?", (cid, nid)).fetchone()[0]
    antes = con.execute("SELECT categoria_id, id, nombre, foto FROM nominados ORDER BY 1,2").fetchall()
    abrir(a)
    celular = visitante(app)
    votar(app, c=celular)
    votar(app)

    # con la votación abierta, o sin la palabra, no pasa nada
    assert "Cierra la votación" in post(a, "/admin/nueva-votacion", {"modo": "mismas", "confirmar": "NUEVA"}, "/admin").get_data(as_text=True)
    abrir(a, "0")
    assert "escribe la palabra NUEVA" in post(a, "/admin/nueva-votacion", {"modo": "mismas", "confirmar": "si"}, "/admin").get_data(as_text=True)
    assert datos(a)["total"] == 2

    r = post(a, "/admin/nueva-votacion", {"modo": "mismas", "confirmar": "nueva"}, "/admin").get_data(as_text=True)
    assert "Votación anterior archivada" in r and "Votaciones anteriores" in r
    assert datos(a)["total"] == 0
    assert con.execute("SELECT categoria_id, id, nombre, foto FROM nominados ORDER BY 1,2").fetchall() == antes
    assert (tmp_path / "fotos" / foto).exists()
    assert len(datos(a)["categorias"]) == len(cats)

    viejo = a.get("/admin/anteriores/1/datos").get_json()
    assert viejo["total"] == 2 and sum(n["votos"] for n in viejo["categorias"][0]["nominados"]) == 2
    assert a.get("/admin/anteriores/1").status_code == 200
    assert "ana" in a.get("/admin/anteriores/1/resultados.csv").get_data(as_text=True).lower()
    assert a.get("/admin/anteriores/9").status_code == 404
    assert app.test_client().get("/admin/anteriores/1/datos").status_code == 302

    # el mismo celular vota de nuevo y no ve la boleta vieja
    abrir(a)
    assert "Boleta" not in celular.get("/gracias").get_data(as_text=True) or "#001" not in celular.get("/gracias").get_data(as_text=True)
    votar(app, c=celular)
    assert datos(a)["total"] == 1


def test_nueva_votacion_vacia_y_respaldos(app, tmp_path):
    import tarfile
    a = admin(app)
    abrir(a)
    votar(app)
    abrir(a, "0")
    r = a.get("/admin/respaldo")
    assert r.status_code == 200
    nombres = tarfile.open(fileobj=io.BytesIO(r.data)).getnames()
    assert any(n.endswith("/votos.db") for n in nombres) and any(n.endswith("/fotos") for n in nombres)

    post(a, "/admin/nueva-votacion", {"modo": "vacia", "confirmar": "NUEVA"}, "/admin")
    d = datos(a)
    assert d["total"] == 0 and d["categorias"] == []
    assert len(a.get("/admin/anteriores/1/datos").get_json()["categorias"]) == 3
    # quedó un respaldo previo con los datos completos
    previo = [f for f in os.listdir(tmp_path / "respaldos") if "antes-de-nueva" in f]
    assert len(previo) == 1
    with tarfile.open(tmp_path / "respaldos" / previo[0]) as t:
        t.extractall(tmp_path / "x")
    copia = sqlite3.connect(next((tmp_path / "x").glob("*/votos.db")))
    assert copia.execute("SELECT COUNT(*) FROM categorias").fetchone()[0] == 3
    assert copia.execute("SELECT COUNT(*) FROM votantes").fetchone()[0] == 1


def test_respaldo_antes_de_eliminar(app, tmp_path):
    a = admin(app)
    con = sqlite3.connect(tmp_path / "v.db")
    cid = con.execute("SELECT id FROM categorias LIMIT 1").fetchone()[0]
    post(a, f"/admin/categoria/{cid}/borrar", {}, "/admin")
    assert len(datos(a)["categorias"]) == 2
    assert len([f for f in os.listdir(tmp_path / "respaldos") if "antes-de-borrar" in f]) == 1
    assert app.test_client().get("/admin/respaldo").status_code == 302
