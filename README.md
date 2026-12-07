# Votación de premios

El votante abre el link o QR, escribe su celular y vota una sola vez, sin poder cambiarlo.
El organizador entra a `/admin`.

## Números de celular (Argentina)
Se guardan como 10 dígitos: código de área + número, sin 0 ni 15.
`11 2345-6789`, `011 15 2345-6789` y `+54 9 11 2345-6789` cuentan como el mismo número.

## Un voto por conexión (IP)
Activado por defecto: después de un voto, la misma IP no puede votar otra vez.
Las operadoras a veces dan la misma IP a varios celulares; si alguien que no votó queda bloqueado,
desactiva el control en el panel («Un voto por conexión») o anula el voto que ocupa esa IP.
El panel muestra la IP de cada voto y cuántos intentos se bloquearon.

## Editar categorías y nominados
Desde el panel (`/admin` → «Categorías y nominados»): título del evento, categorías, nominados,
descripciones y foto de cada nominado (JPG, PNG o WebP; se recorta a cuadrado y se reduce sola).
Los textos y fotos se pueden corregir en cualquier momento; agregar o eliminar solo con la votación cerrada.
Eliminar una categoría o un nominado borra también sus votos.
`categorias.json` solo se usa la primera vez que arranca una base vacía.

## Podio
`/admin/podio` muestra el podio y el desglose por categoría, pensado para proyectar. Requiere la sesión del
organizador y se actualiza solo cada 5 segundos.

## Diseño
Colores, tipografías y pantallas vienen del proyecto «RF Awards 2026» de Google Stitch; están en
`static/estilo.css` y `templates/`. Las fuentes se cargan desde Google Fonts.

## Despliegue automático (GitHub Actions)
Cada push a `main` corre las pruebas y, si pasan, copia los archivos al servidor y reconstruye el contenedor.
Necesita tres secretos en el repositorio (Settings → Secrets and variables → Actions):

| Secreto | Valor |
|---|---|
| `SSH_HOST` | IP del servidor |
| `SSH_USER` | `ubuntu` |
| `SSH_PRIVATE_KEY` | Contenido completo de la clave privada SSH |

Sin esos secretos, el workflow solo corre las pruebas y avisa que no desplegó.
`.github/known_hosts` fija la identidad del servidor; si reinstalas el servidor, regenera el archivo con
`ssh-keyscan -H -t ed25519 IP > .github/known_hosts`.

## Servidor
La app vive en `~/votaciones-rf` y publica el puerto `8090`.
El archivo `.env` existe solo en el servidor (ver `.env.example`); el despliegue no lo toca.
La base de datos está en el volumen Docker `votaciones-rf_datos`.

Ver la contraseña del panel:

    grep ADMIN_PASSWORD ~/votaciones-rf/.env

El puerto debe estar abierto en Oracle: VCN → Security List → regla de entrada TCP 8090 desde `0.0.0.0/0`.

## Antes del evento
Anula los votos de prueba uno por uno en el panel, o borra toda la base
(**elimina todos los votos y el padrón**):

    cd ~/votaciones-rf && docker compose down && docker volume rm votaciones-rf_datos && docker compose up -d

## Copia de seguridad

    docker compose exec app python -c "import sqlite3; sqlite3.connect('data/votos.db').backup(sqlite3.connect('data/copia.db'))"
    docker compose cp app:/app/data/copia.db ./copia.db

## Probar en local

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt pytest
    .venv/bin/python -m pytest
    SECRET_KEY=x ADMIN_PASSWORD=prueba-local PHONE_DIGITS=10 COUNTRY_CODE=54 .venv/bin/flask --app app:crear_app run --port 5055

## Límites conocidos
- El número no se verifica: alguien podría escribir números inventados o de otra persona.
  Para evitarlo, carga el **padrón** en el panel (solo esos números votan) y revisa la columna «Mismo equipo».
- El sitio va por HTTP, sin cifrado. Para HTTPS hace falta un dominio y un proxy delante;
  en ese caso agrega `COOKIE_SECURE=1` y `TRUST_PROXY=1` al `.env`.
