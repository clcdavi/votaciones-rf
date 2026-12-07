import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import crear_app  # noqa: E402

VOTO = {"c_servidor": "ana", "c_joven": "sofia", "c_alegria": "rosa"}


@pytest.fixture
def app(tmp_path):
    return crear_app({"SECRET_KEY": "s", "ADMIN_PASSWORD": "clave", "PHONE_DIGITS": "9",
                      "COUNTRY_CODE": "51", "TIMEZONE": "UTC",
                      "DATABASE": str(tmp_path / "v.db"), "TESTING": True})


def post(c, url, data=None, desde="/"):
    html = c.get(desde).get_data(as_text=True)
    token = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    return c.post(url, data={**(data or {}), "csrf": token}, follow_redirects=True)


def admin(app):
    c = app.test_client()
    post(c, "/admin/login", {"clave": "clave"}, "/admin/login")
    return c


def abrir(a, valor="1"):
    post(a, "/admin/estado", {"abierta": valor}, "/admin")


IPS = iter(range(1, 10**6))


def votar(app, tel, voto=VOTO, ip=None):
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = ip or f"10.{next(IPS) // 250}.0.{next(IPS) % 250 + 1}"
    r = post(c, "/ingresar", {"telefono": tel})
    if r.request.path != "/votar":
        return r
    return post(c, "/votar", voto, "/votar")


def datos(a):
    return a.get("/admin/datos").get_json()


def test_cerrada_por_defecto(app):
    assert "cerrada" in app.test_client().get("/").get_data(as_text=True)


def test_un_voto_por_numero_aunque_cambie_el_formato(app):
    a = admin(app)
    abrir(a)
    assert votar(app, "999 888 777").request.path == "/gracias"
    for otro in ("999888777", "+51 999-888-777", "0051999888777"):
        assert "ya votó" in votar(app, otro).get_data(as_text=True)
    assert datos(a)["total"] == 1


def test_dos_pestanas_no_duplican_ni_cambian(app):
    a = admin(app)
    abrir(a)
    uno, dos = app.test_client(), app.test_client()
    for c in (uno, dos):
        post(c, "/ingresar", {"telefono": "999888777"})
    post(uno, "/votar", VOTO, "/votar")
    r = post(dos, "/votar", {**VOTO, "c_servidor": "luis"}, "/votar")
    assert "ya votó" in r.get_data(as_text=True)
    servidor = datos(a)["categorias"][0]
    assert servidor["ganadores"] == ["Ana Pérez"] and servidor["total"] == 1


def test_rechaza_invalidos(app):
    a = admin(app)
    abrir(a)
    assert votar(app, "12345").request.path == "/"
    assert votar(app, "999888777", {**VOTO, "c_joven": "nadie"}).request.path == "/votar"
    assert datos(a)["total"] == 0


def test_cierre_bloquea_boleta_ya_abierta(app):
    a = admin(app)
    abrir(a)
    c = app.test_client()
    post(c, "/ingresar", {"telefono": "999888777"})
    token = re.search(r'name="csrf" value="([^"]+)"', c.get("/votar").get_data(as_text=True)).group(1)
    abrir(a, "0")
    c.post("/votar", data={**VOTO, "csrf": token})
    assert datos(a)["total"] == 0


def test_padron(app):
    a = admin(app)
    abrir(a)
    post(a, "/admin/padron", {"numeros": "999888777"}, "/admin")
    assert "no está registrado" in votar(app, "911111111").get_data(as_text=True)
    assert votar(app, "999888777").request.path == "/gracias"


def test_empate_anular_y_csv(app):
    a = admin(app)
    abrir(a)
    votar(app, "999888777")
    votar(app, "911111111", {**VOTO, "c_servidor": "luis"})
    d = datos(a)
    assert sorted(d["categorias"][0]["ganadores"]) == ["Ana Pérez", "Luis Gómez"]
    assert "Servidor del año" in a.get("/admin/resultados.csv").get_data(as_text=True)
    post(a, f"/admin/anular/{d['votantes'][0]['id']}", None, "/admin")
    assert datos(a)["total"] == 1


def test_resultados_privados_y_login(app):
    c = app.test_client()
    for url in ("/admin", "/admin/datos", "/admin/resultados.csv"):
        assert c.get(url).status_code == 302
    assert "incorrecta" in post(c, "/admin/login", {"clave": "x"}, "/admin/login").get_data(as_text=True)
    assert c.post("/admin/estado", data={"abierta": "1"}).status_code == 302


def test_argentina_mismo_numero_en_todos_los_formatos(tmp_path):
    app = crear_app({"SECRET_KEY": "s", "ADMIN_PASSWORD": "clave", "PHONE_DIGITS": "10",
                     "COUNTRY_CODE": "54", "DATABASE": str(tmp_path / "v.db"), "TESTING": True})
    a = admin(app)
    abrir(a)
    assert votar(app, "11 2345-6789").request.path == "/gracias"
    for otro in ("+54 9 11 2345-6789", "011 15 2345-6789", "5411 2345 6789", "54 9 11 15 2345 6789"):
        assert "ya votó" in votar(app, otro).get_data(as_text=True), otro
    assert votar(app, "0351 15 234-5678").request.path == "/gracias"   # Córdoba
    assert "ya votó" in votar(app, "+54 9 351 234 5678").get_data(as_text=True)
    assert votar(app, "02944 15 12-3456").request.path == "/gracias"   # Bariloche
    assert "ya votó" in votar(app, "2944 123456").get_data(as_text=True)
    assert votar(app, "15 2345 6789").request.path == "/"              # falta código de área
    assert datos(a)["total"] == 3


def ids(a):
    """(categoría, [nominados]) creados desde el panel, leídos de los enlaces del editor."""
    html = a.get("/admin").get_data(as_text=True)
    return re.findall(r'action="/admin/nominado/(\w+)/(\w+)"', html)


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
    (c1, juan), (_, lia) = ids(a)
    assert [n["nombre"] for n in datos(a)["categorias"][0]["nominados"]] == ["Juan Paz", "Lía Sol"]

    abrir(a)
    assert votar(app, "999888777", {f"c_{cid}": juan}).request.path == "/gracias"
    assert votar(app, "911111111", {f"c_{cid}": lia}).request.path == "/gracias"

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
    otra = crear_app({"SECRET_KEY": "s", "ADMIN_PASSWORD": "clave", "PHONE_DIGITS": "9",
                      "DATABASE": str(tmp_path / "v.db"), "TESTING": True})
    assert [c["nombre"] for c in datos(admin(otra))["categorias"]] == ["Joven destacado", "La sonrisa que más contagia"]


def test_un_voto_por_ip_y_se_puede_desactivar(app):
    a = admin(app)
    abrir(a)
    assert votar(app, "999888777", ip="181.1.1.1").request.path == "/gracias"
    r = votar(app, "911111111", ip="181.1.1.1")
    assert "desde esta conexión" in r.get_data(as_text=True)
    assert votar(app, "922222222", ip="181.1.1.2").request.path == "/gracias"
    d = datos(a)
    assert d["total"] == 2 and d["bloqueos"] == 1 and d["votantes"][0]["ip"] == "181.1.1.2"

    post(a, "/admin/limite-ip", {"activo": "0"}, "/admin")
    assert votar(app, "911111111", ip="181.1.1.1").request.path == "/gracias"

    # Anular un voto libera esa IP
    post(a, "/admin/limite-ip", {"activo": "1"}, "/admin")
    for v in datos(a)["votantes"]:
        if v["ip"] == "181.1.1.2":
            post(a, f"/admin/anular/{v['id']}", None, "/admin")
    assert votar(app, "933333333", ip="181.1.1.2").request.path == "/gracias"


def test_ip_ocupada_mientras_la_boleta_estaba_abierta(app):
    a = admin(app)
    abrir(a)
    lento = app.test_client()
    lento.environ_base["REMOTE_ADDR"] = "181.9.9.9"
    post(lento, "/ingresar", {"telefono": "999888777"})
    assert votar(app, "911111111", ip="181.9.9.9").request.path == "/gracias"
    assert "desde esta conexión" in post(lento, "/votar", VOTO, "/votar").get_data(as_text=True)
    assert datos(a)["total"] == 1


def test_descripcion_foto_resumen_y_podio(app):
    import io
    from PIL import Image
    a = admin(app)
    post(a, "/admin/categoria/servidor", {"nombre": "Servidor del año", "descripcion": "Quien más ayudó"}, "/admin")
    png = io.BytesIO()
    Image.new("RGB", (900, 600), "purple").save(png, "PNG")
    png.seek(0)
    post(a, "/admin/nominado/servidor/ana", {"nombre": "Ana Pérez", "descripcion": "Siempre presente",
                                             "foto": (png, "ana.png")}, "/admin")
    cat = datos(a)["categorias"][0]
    assert cat["descripcion"] == "Quien más ayudó"
    foto = next(n["foto"] for n in cat["nominados"] if n["nombre"] == "Ana Pérez")
    r = app.test_client().get(f"/foto/{foto}")
    assert r.status_code == 200 and Image.open(io.BytesIO(r.data)).size == (480, 480)

    # Un archivo que no es imagen se rechaza y conserva la foto anterior
    r = post(a, "/admin/nominado/servidor/ana", {"nombre": "Ana Pérez", "foto": (io.BytesIO(b"no soy foto"), "x.jpg")}, "/admin")
    assert "No pude leer esa imagen" in r.get_data(as_text=True)

    abrir(a)
    r = votar(app, "999888777")
    html = r.get_data(as_text=True)
    assert "Boleta #001" in html and "Ana Pérez" in html and f"/foto/{foto}" in html and "Servidor del año" in html
    assert "Resumen" not in app.test_client().get("/gracias").get_data(as_text=True)  # otro visitante no ve nada

    assert app.test_client().get("/admin/podio").status_code == 302
    assert a.get("/admin/podio").status_code == 200
    assert datos(a)["categorias"][0]["nominados"][0]["lugar"] == 1

    abrir(a, "0")
    post(a, "/admin/nominado/servidor/ana/borrar", None, "/admin")
    assert app.test_client().get(f"/foto/{foto}").status_code == 404
