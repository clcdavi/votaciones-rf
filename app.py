"""Votación de premios: un voto por número de celular, sin cambios."""
import csv
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from functools import wraps
from zoneinfo import ZoneInfo

import segno
from PIL import Image, ImageOps
from flask import (Flask, Response, abort, flash, jsonify, redirect,
                   render_template, request, send_from_directory, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

SCHEMA = """
CREATE TABLE IF NOT EXISTS votantes (
    id INTEGER PRIMARY KEY,
    telefono TEXT NOT NULL UNIQUE,
    dispositivo TEXT NOT NULL,
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS votos (
    votante_id INTEGER NOT NULL REFERENCES votantes(id) ON DELETE CASCADE,
    categoria_id TEXT NOT NULL,
    nominado_id TEXT NOT NULL,
    PRIMARY KEY (votante_id, categoria_id)
);
CREATE TABLE IF NOT EXISTS categorias (id TEXT PRIMARY KEY, nombre TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS nominados (
    categoria_id TEXT NOT NULL REFERENCES categorias(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    foto TEXT,
    PRIMARY KEY (categoria_id, id)
);
CREATE TABLE IF NOT EXISTS padron (telefono TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
"""


def cargar_categorias(ruta):
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    cats = datos["categorias"]
    if not cats:
        raise ValueError("categorias.json no tiene categorías")
    if len({c["id"] for c in cats}) != len(cats):
        raise ValueError("Hay ids de categoría repetidos")
    for c in cats:
        ids = {n["id"] for n in c["nominados"]}
        if not ids or len(ids) != len(c["nominados"]):
            raise ValueError(f"Nominados vacíos o repetidos en '{c['id']}'")
    return datos


def crear_app(config=None):
    app = Flask(__name__)
    base = os.path.dirname(os.path.abspath(__file__))
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD"),
        PHONE_DIGITS=os.environ.get("PHONE_DIGITS"),
        COUNTRY_CODE=os.environ.get("COUNTRY_CODE", ""),
        PUBLIC_URL=os.environ.get("PUBLIC_URL", ""),
        TIMEZONE=os.environ.get("TIMEZONE", "UTC"),
        DATABASE=os.environ.get("DATABASE", os.path.join(base, "data", "votos.db")),
        CATEGORIAS=os.environ.get("CATEGORIAS", os.path.join(base, "categorias.json")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
        MAX_CONTENT_LENGTH=15 * 1024 * 1024,
    )
    app.config.update(config or {})
    for clave in ("SECRET_KEY", "ADMIN_PASSWORD", "PHONE_DIGITS"):
        if not app.config[clave]:
            raise RuntimeError(f"Falta la variable de entorno {clave}")
    largo = int(app.config["PHONE_DIGITS"])
    zona = ZoneInfo(app.config["TIMEZONE"])
    if os.environ.get("TRUST_PROXY") == "1":  # solo detrás de un proxy propio
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    argentina = app.config["COUNTRY_CODE"] == "54"
    ayuda = ("Con código de área, sin 0 ni 15. Ej.: 11 2345 6789" if argentina
             else f"{largo} dígitos")

    FOTOS = os.path.join(os.path.dirname(app.config["DATABASE"]), "fotos")
    os.makedirs(FOTOS, exist_ok=True)

    @app.template_filter("iniciales")
    def iniciales(nombre):
        return "".join(p[0] for p in nombre.split()[:2]).upper()

    def conectar():
        con = sqlite3.connect(app.config["DATABASE"], timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    with closing(conectar()) as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)
        for tabla, columna in (("votantes", "ip"), ("categorias", "descripcion"), ("nominados", "descripcion")):
            if columna not in [c["name"] for c in con.execute(f"PRAGMA table_info({tabla})")]:
                con.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} TEXT")
        if not con.execute("SELECT 1 FROM ajustes WHERE clave='sembrado'").fetchone():
            # Primera vez: copia categorias.json a la base. Después se edita desde el panel.
            semilla = cargar_categorias(app.config["CATEGORIAS"])
            con.execute("BEGIN")
            con.execute("INSERT OR IGNORE INTO ajustes VALUES ('titulo', ?)", (semilla["titulo"],))
            for c in semilla["categorias"]:
                con.execute("INSERT OR IGNORE INTO categorias (id, nombre) VALUES (?,?)", (c["id"], c["nombre"]))
                con.executemany("INSERT OR IGNORE INTO nominados (categoria_id, id, nombre) VALUES (?,?,?)",
                                [(c["id"], n["id"], n["nombre"]) for n in c["nominados"]])
            con.execute("INSERT INTO ajustes VALUES ('sembrado', '1')")
            con.execute("COMMIT")

    def leer_categorias(con):
        cats = [dict(f) for f in con.execute("SELECT id, nombre, descripcion FROM categorias ORDER BY rowid")]
        por_categoria = {}
        for n in con.execute("SELECT categoria_id, id, nombre, descripcion, foto FROM nominados ORDER BY rowid"):
            por_categoria.setdefault(n["categoria_id"], []).append(dict(n))
        for c in cats:
            c["nominados"] = por_categoria.get(c["id"], [])
        return cats

    def votable(cats):
        return bool(cats) and all(c["nominados"] for c in cats)

    def abierta(con):
        fila = con.execute("SELECT valor FROM ajustes WHERE clave='abierta'").fetchone()
        return bool(fila) and fila[0] == "1"

    def normalizar(texto):
        """Devuelve el número nacional o None. '+51 999...' y '999...' son el mismo."""
        if not re.fullmatch(r"[\d\s()+.\-]+", texto or ""):
            return None
        num = re.sub(r"\D", "", texto).lstrip("0")
        pais = app.config["COUNTRY_CODE"]
        if pais and len(num) > largo and num.startswith(pais):
            num = num[len(pais):].lstrip("0")
        if argentina:
            # +54 9 11 2345-6789, 011 15 2345-6789 y 11 2345 6789 son el mismo celular
            if len(num) > largo and num.startswith("9"):
                num = num[1:].lstrip("0")
            if len(num) == largo + 2:  # quitar el 15 que va después del código de área
                for i in ((2,) if num.startswith("11") else (3, 4)):
                    if num[i:i + 2] == "15":
                        num = num[:i] + num[i + 2:]
                        break
            if not re.match(r"11|[23]", num):  # sin código de área (p. ej. empieza con 15)
                return None
        return num if len(num) == largo else None

    def ya_voto(con, tel):
        return con.execute("SELECT 1 FROM votantes WHERE telefono=?", (tel,)).fetchone() is not None

    def limite_ip(con):
        fila = con.execute("SELECT valor FROM ajustes WHERE clave='limite_ip'").fetchone()
        return not fila or fila[0] == "1"  # activado salvo que el organizador lo apague

    def ip_usada(con):
        return limite_ip(con) and con.execute(
            "SELECT 1 FROM votantes WHERE ip=?", (request.remote_addr,)).fetchone() is not None

    AVISO_IP = "Ya se votó desde esta conexión. Si todavía no votaste, avisa al organizador."

    def en_padron(con, tel):
        if not con.execute("SELECT 1 FROM padron LIMIT 1").fetchone():
            return True  # sin padrón cargado, cualquiera puede votar
        return con.execute("SELECT 1 FROM padron WHERE telefono=?", (tel,)).fetchone() is not None

    # ---------- seguridad ----------
    def token_csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    @app.context_processor
    def comunes():
        with closing(conectar()) as con:
            fila = con.execute("SELECT valor FROM ajustes WHERE clave='titulo'").fetchone()
        return {"csrf": token_csrf, "titulo": fila[0] if fila else "Votación"}

    @app.before_request
    def verificar_csrf():
        if request.method == "POST":
            enviado = request.form.get("csrf", "")
            if not hmac.compare_digest(enviado.encode(), session.get("csrf", "-").encode()):
                flash("La página caducó. Inténtalo de nuevo.")
                return redirect(request.path if request.path.startswith("/admin") else url_for("inicio"))

    @app.after_request
    def cabeceras(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "same-origin"
        if not request.path.startswith(("/static", "/foto/")):
            r.headers["Cache-Control"] = "no-store"
        return r

    def solo_admin(vista):
        @wraps(vista)
        def envoltura(*a, **kw):
            if not session.get("admin"):
                return redirect(url_for("login"))
            return vista(*a, **kw)
        return envoltura

    # ---------- votante ----------
    @app.get("/")
    def inicio():
        with closing(conectar()) as con:
            estado = abierta(con)
        return render_template("inicio.html", abierta=estado, ayuda=ayuda)

    @app.post("/ingresar")
    def ingresar():
        tel = normalizar(request.form.get("telefono"))
        if not tel:
            flash("Revisa tu número de celular. " + ayuda + ".")
            return redirect(url_for("inicio"))
        with closing(conectar()) as con:
            if not abierta(con):
                return redirect(url_for("inicio"))
            if ya_voto(con, tel):
                flash("Este número ya votó.")
                return redirect(url_for("inicio"))
            if not en_padron(con, tel):
                flash("Este número no está registrado. Habla con el organizador.")
                return redirect(url_for("inicio"))
            if ip_usada(con):
                con.execute("INSERT INTO ajustes VALUES ('bloqueos_ip', '1') "
                            "ON CONFLICT(clave) DO UPDATE SET valor = valor + 1")
                flash(AVISO_IP)
                return redirect(url_for("inicio"))
        session["telefono"] = tel
        return redirect(url_for("votar"))

    @app.route("/votar", methods=["GET", "POST"])
    def votar():
        tel = session.get("telefono")
        if not tel:
            return redirect(url_for("inicio"))
        with closing(conectar()) as con:
            if request.method == "GET":
                if not abierta(con):
                    return redirect(url_for("inicio"))
                return render_template("votar.html", categorias=leer_categorias(con), telefono=tel, elegido={})

            dispositivo = session.setdefault("dispositivo", secrets.token_hex(8))
            con.execute("BEGIN IMMEDIATE")
            try:
                cats = leer_categorias(con)
                if not abierta(con) or not en_padron(con, tel) or not votable(cats):
                    con.execute("ROLLBACK")
                    return redirect(url_for("inicio"))
                if ya_voto(con, tel):
                    raise sqlite3.IntegrityError
                if ip_usada(con):
                    con.execute("ROLLBACK")
                    flash(AVISO_IP)
                    return redirect(url_for("inicio"))
                elegido = {c["id"]: request.form.get("c_" + c["id"]) for c in cats}
                if any(elegido[c["id"]] not in {n["id"] for n in c["nominados"]} for c in cats):
                    con.execute("ROLLBACK")
                    flash("Elige un nominado en cada categoría.")
                    return render_template("votar.html", categorias=cats, telefono=tel, elegido=elegido)
                cur = con.execute(
                    "INSERT INTO votantes (telefono, dispositivo, creado, ip) VALUES (?,?,?,?)",
                    (tel, dispositivo, datetime.now(timezone.utc).isoformat(timespec="seconds"), request.remote_addr))
                con.executemany(
                    "INSERT INTO votos VALUES (?,?,?)",
                    [(cur.lastrowid, c, n) for c, n in elegido.items()])
                con.execute("COMMIT")
            except sqlite3.IntegrityError:
                con.execute("ROLLBACK")
                session.pop("telefono", None)
                flash("Este número ya votó.")
                return redirect(url_for("inicio"))
        session.pop("telefono", None)
        session["boleta"] = cur.lastrowid
        return redirect(url_for("gracias"))

    @app.get("/gracias")
    def gracias():
        boleta, resumen = None, []
        with closing(conectar()) as con:
            v = con.execute("SELECT id, creado FROM votantes WHERE id=?", (session.get("boleta"),)).fetchone()
            if v:
                boleta = {"numero": f"{v['id']:03d}",
                          "hora": datetime.fromisoformat(v["creado"]).astimezone(zona).strftime("%H:%M")}
                resumen = [dict(f) for f in con.execute(
                    "SELECT c.nombre AS categoria, n.nombre, n.foto FROM votos v "
                    "JOIN categorias c ON c.id = v.categoria_id "
                    "JOIN nominados n ON n.categoria_id = v.categoria_id AND n.id = v.nominado_id "
                    "WHERE v.votante_id = ? ORDER BY c.rowid", (v["id"],))]
        return render_template("gracias.html", boleta=boleta, resumen=resumen)

    @app.get("/foto/<nombre>")
    def foto(nombre):
        return send_from_directory(FOTOS, nombre, max_age=86400)

    # ---------- administrador ----------
    intentos = {}

    @app.route("/admin/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            ahora, ip = time.time(), request.remote_addr
            recientes = [t for t in intentos.get(ip, []) if ahora - t < 300]
            if len(recientes) >= 5:
                flash("Demasiados intentos. Espera 5 minutos.")
            elif hmac.compare_digest(request.form.get("clave", "").encode(),
                                     app.config["ADMIN_PASSWORD"].encode()):
                intentos.pop(ip, None)
                session.clear()
                session["admin"] = True
                return redirect(url_for("panel"))
            else:
                intentos[ip] = recientes + [ahora]
                flash("Contraseña incorrecta.")
        return render_template("login.html")

    @app.post("/admin/salir")
    def salir():
        session.clear()
        return redirect(url_for("login"))

    def resultados(con):
        conteo = {(f[0], f[1]): f[2] for f in con.execute(
            "SELECT categoria_id, nominado_id, COUNT(*) FROM votos GROUP BY 1,2")}
        salida = []
        for c in leer_categorias(con):
            filas = sorted(
                ({"nombre": n["nombre"], "foto": n["foto"], "votos": conteo.get((c["id"], n["id"]), 0)}
                 for n in c["nominados"]),
                key=lambda x: -x["votos"])
            total = sum(f["votos"] for f in filas)
            maximo = filas[0]["votos"] if filas else 0
            for f in filas:
                f["pct"] = round(100 * f["votos"] / total) if total else 0
                f["gana"] = maximo > 0 and f["votos"] == maximo
                f["lugar"] = 1 + sum(1 for g in filas if g["votos"] > f["votos"])
            salida.append({"id": c["id"], "nombre": c["nombre"], "descripcion": c["descripcion"] or "",
                           "total": total, "nominados": filas,
                           "ganadores": [f["nombre"] for f in filas if f["gana"]]})
        return salida

    @app.get("/admin")
    @solo_admin
    def panel():
        url = app.config["PUBLIC_URL"] or url_for("inicio", _external=True)
        qr = segno.make(url, error="m").svg_inline(scale=5, border=2, dark="#000", light="#fff")
        with closing(conectar()) as con:
            padron = [f[0] for f in con.execute("SELECT telefono FROM padron ORDER BY 1")]
            cats = leer_categorias(con)
            conteo = {(f[0], f[1]): f[2] for f in con.execute(
                "SELECT categoria_id, nominado_id, COUNT(*) FROM votos GROUP BY 1,2")}
            estado = abierta(con)
            limite = limite_ip(con)
        for c in cats:
            for n in c["nominados"]:
                n["votos"] = conteo.get((c["id"], n["id"]), 0)
            c["votos"] = sum(n["votos"] for n in c["nominados"])
        return render_template("panel.html", url=url, qr=qr, padron=padron, categorias=cats,
                               abierta=estado, limite=limite, editar=request.args.get("editar"))

    @app.get("/admin/podio")
    @solo_admin
    def podio():
        return render_template("podio.html")

    @app.get("/admin/datos")
    @solo_admin
    def datos_en_vivo():
        with closing(conectar()) as con:
            con.execute("BEGIN")
            votantes = con.execute("SELECT * FROM votantes ORDER BY id DESC").fetchall()
            res = resultados(con)
            estado = abierta(con)
            padron = con.execute("SELECT COUNT(*) FROM padron").fetchone()[0]
            bloqueos = con.execute("SELECT valor FROM ajustes WHERE clave='bloqueos_ip'").fetchone()
            con.execute("COMMIT")
        locales = [datetime.fromisoformat(v["creado"]).astimezone(zona) for v in votantes]
        horas = Counter(h.strftime("%Y-%m-%d %H") for h in locales)
        equipos = Counter(v["dispositivo"] for v in votantes)
        return jsonify(
            abierta=estado,
            total=len(votantes),
            padron=padron,
            bloqueos=int(bloqueos[0]) if bloqueos else 0,
            categorias=res,
            horas=[{"etiqueta": f"{k[8:10]}/{k[5:7]} {k[11:]}h", "votos": horas[k]} for k in sorted(horas)],
            votantes=[{"id": v["id"], "telefono": v["telefono"], "hora": h.strftime("%d/%m %H:%M"), "ip": v["ip"] or "",
                       "equipo": equipos[v["dispositivo"]]} for v, h in zip(votantes, locales)])

    @app.post("/admin/estado")
    @solo_admin
    def cambiar_estado():
        valor = "1" if request.form.get("abierta") == "1" else "0"
        with closing(conectar()) as con:
            con.execute("BEGIN IMMEDIATE")
            if valor == "1" and not votable(leer_categorias(con)):
                flash("Para abrir, cada categoría necesita al menos un nominado.")
            else:
                con.execute("INSERT OR REPLACE INTO ajustes VALUES ('abierta', ?)", (valor,))
            con.execute("COMMIT")
        return redirect(url_for("panel"))

    @app.post("/admin/limite-ip")
    @solo_admin
    def cambiar_limite_ip():
        valor = "1" if request.form.get("activo") == "1" else "0"
        with closing(conectar()) as con:
            con.execute("INSERT OR REPLACE INTO ajustes VALUES ('limite_ip', ?)", (valor,))
        return redirect(url_for("panel"))

    # ---------- editor de categorías y nominados ----------
    def nombres():
        """Nombres enviados, uno por línea, sin espacios sobrantes."""
        return [" ".join(x.split())[:80] for x in request.form.get("nombre", "").splitlines() if x.strip()]

    def descripcion():
        return " ".join(request.form.get("descripcion", "").split())[:140]

    def guardar_foto(archivo):
        """Recorta a cuadrado, reduce y guarda como JPG. Devuelve el nombre del archivo."""
        try:
            img = ImageOps.exif_transpose(Image.open(archivo.stream)).convert("RGB")
            img = ImageOps.fit(img, (480, 480), centering=(0.5, 0.35))
        except Exception:
            raise ValueError("imagen no válida")
        nombre = secrets.token_hex(8) + ".jpg"
        img.save(os.path.join(FOTOS, nombre), "JPEG", quality=82)
        return nombre

    def borrar_fotos(nombres_archivo):
        for nombre in nombres_archivo:
            if nombre:
                try:
                    os.remove(os.path.join(FOTOS, os.path.basename(nombre)))
                except OSError:
                    pass

    def editar(cambio, estructura=False, requiere_nombre=True):
        """Aplica un cambio. Agregar o eliminar (estructura) solo con la votación cerrada."""
        if requiere_nombre and not nombres():
            flash("Escribe un nombre.")
        else:
            with closing(conectar()) as con:
                con.execute("BEGIN IMMEDIATE")
                if estructura and abierta(con):
                    con.execute("ROLLBACK")
                    flash("Cierra la votación para agregar o eliminar.")
                else:
                    cambio(con)
                    con.execute("COMMIT")
        return redirect(url_for("panel", editar=1) + "#editar")

    @app.post("/admin/titulo")
    @solo_admin
    def guardar_titulo():
        return editar(lambda con: con.execute(
            "INSERT OR REPLACE INTO ajustes VALUES ('titulo', ?)", (nombres()[0],)))

    @app.post("/admin/categoria")
    @solo_admin
    def crear_categoria():
        return editar(lambda con: con.execute(
            "INSERT INTO categorias (id, nombre) VALUES (?,?)", (secrets.token_hex(4), nombres()[0])), True)

    @app.post("/admin/categoria/<cid>")
    @solo_admin
    def renombrar_categoria(cid):
        return editar(lambda con: con.execute(
            "UPDATE categorias SET nombre=?, descripcion=? WHERE id=?", (nombres()[0], descripcion(), cid)))

    @app.post("/admin/categoria/<cid>/borrar")
    @solo_admin
    def borrar_categoria(cid):
        def cambio(con):
            borrar_fotos([f[0] for f in con.execute("SELECT foto FROM nominados WHERE categoria_id=?", (cid,))])
            con.execute("DELETE FROM votos WHERE categoria_id=?", (cid,))
            con.execute("DELETE FROM categorias WHERE id=?", (cid,))
        return editar(cambio, True, False)

    @app.post("/admin/categoria/<cid>/nominados")
    @solo_admin
    def crear_nominados(cid):
        def cambio(con):
            if con.execute("SELECT 1 FROM categorias WHERE id=?", (cid,)).fetchone():
                con.executemany("INSERT INTO nominados (categoria_id, id, nombre) VALUES (?,?,?)",
                                [(cid, secrets.token_hex(4), n) for n in nombres()])
        return editar(cambio, True)

    @app.post("/admin/nominado/<cid>/<nid>")
    @solo_admin
    def renombrar_nominado(cid, nid):
        archivo, nueva = request.files.get("foto"), None
        if archivo and archivo.filename:
            try:
                nueva = guardar_foto(archivo)
            except ValueError:
                flash("No pude leer esa imagen. Usa una foto JPG, PNG o WebP.")
                return redirect(url_for("panel", editar=1) + "#editar")

        def cambio(con):
            con.execute("UPDATE nominados SET nombre=?, descripcion=? WHERE categoria_id=? AND id=?",
                        (nombres()[0], descripcion(), cid, nid))
            if nueva:
                borrar_fotos([f[0] for f in con.execute(
                    "SELECT foto FROM nominados WHERE categoria_id=? AND id=?", (cid, nid))])
                con.execute("UPDATE nominados SET foto=? WHERE categoria_id=? AND id=?", (nueva, cid, nid))
        return editar(cambio)

    @app.post("/admin/nominado/<cid>/<nid>/borrar")
    @solo_admin
    def borrar_nominado(cid, nid):
        def cambio(con):
            borrar_fotos([f[0] for f in con.execute(
                "SELECT foto FROM nominados WHERE categoria_id=? AND id=?", (cid, nid))])
            con.execute("DELETE FROM votos WHERE categoria_id=? AND nominado_id=?", (cid, nid))
            con.execute("DELETE FROM nominados WHERE categoria_id=? AND id=?", (cid, nid))
        return editar(cambio, True, False)

    @app.post("/admin/anular/<int:votante_id>")
    @solo_admin
    def anular(votante_id):
        with closing(conectar()) as con:
            con.execute("DELETE FROM votantes WHERE id=?", (votante_id,))
        return redirect(url_for("panel"))

    @app.post("/admin/padron")
    @solo_admin
    def guardar_padron():
        lineas = [x.strip() for x in request.form.get("numeros", "").splitlines() if x.strip()]
        numeros = [normalizar(x) for x in lineas]
        malos = [x for x, n in zip(lineas, numeros) if not n]
        if malos:
            flash("No se guardó. Números no válidos: " + ", ".join(malos[:5]))
            return redirect(url_for("panel"))
        with closing(conectar()) as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("DELETE FROM padron")
            con.executemany("INSERT OR IGNORE INTO padron VALUES (?)", [(n,) for n in numeros])
            con.execute("COMMIT")
        flash(f"Padrón guardado: {len(set(numeros))} números.")
        return redirect(url_for("panel"))

    @app.get("/admin/resultados.csv")
    @solo_admin
    def exportar():
        salida = io.StringIO()
        w = csv.writer(salida)
        w.writerow(["categoria", "nominado", "votos", "porcentaje", "ganador"])
        with closing(conectar()) as con:
            for c in resultados(con):
                for n in c["nominados"]:
                    w.writerow([c["nombre"], n["nombre"], n["votos"], n["pct"], "sí" if n["gana"] else ""])
        return Response("﻿" + salida.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=resultados.csv"})

    return app
