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


def votar(app, tel, voto=VOTO):
    c = app.test_client()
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
