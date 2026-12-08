# Votación de premios

El votante abre el link o QR, ve la bienvenida con el trofeo, entra a votar y envía su boleta una sola vez,
sin poder cambiarla. No se pide celular ni ningún dato. El organizador entra a `/admin`.

## Cómo se evita el voto doble
- **Un voto por dispositivo:** el navegador que ya votó no puede votar otra vez (se salta con modo incógnito).
- **Un voto por conexión (IP):** activado por defecto; después de un voto, la misma IP no puede votar otra vez.
  Las operadoras a veces dan la misma IP a varios celulares; si alguien que no votó queda bloqueado,
  desactiva el control en el panel o anula la boleta que ocupa esa IP.

El panel muestra la IP de cada boleta y cuántos intentos se bloquearon.

## Trofeo
La portada y el podio muestran la imagen del premio (`static/trofeo.webp`) flotando, con un brillo que la recorre.
Es solo CSS (`static/estilo.css`): no deforma la imagen ni carga librerías.

## Compartir
En el panel, bajo el QR, hay un botón **Compartir por WhatsApp** (abre WhatsApp con el mensaje y el link ya escritos)
y otro para copiar ese mensaje. El link va siempre con `http://` delante: sin eso WhatsApp no lo vuelve tocable.
La portada lleva etiquetas de vista previa (título, descripción e imagen `static/compartir.jpg`).

## Editar categorías y nominados
Desde el panel (`/admin` → «Categorías y nominados»): título del evento, categorías, nominados,
descripciones y foto de cada nominado (JPG, PNG, WebP o HEIC; se recorta a cuadrado y se reduce sola).
Cada botón **Guardar** guarda solo su fila; el panel confirma lo guardado y avisa si quedan otras filas sin guardar.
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

## Servidor y dominio
La dirección pública es `https://votos.pedidosrf.com` (panel en `/admin`).
- **Cloudflare (zona `pedidosrf.com`):** registro `A votos` con proxy, y una regla de origen que manda ese
  subdominio al puerto `8090` del servidor. El candado lo pone Cloudflare (modo flexible).
- **Servidor:** la app vive en `~/votaciones-rf` y publica el puerto `8090`. El `.env` existe solo ahí
  (ver `.env.example`) y el despliegue no lo toca. Lleva `PUBLIC_URL=https://votos.pedidosrf.com`,
  `TRUST_PROXY=1` y `COOKIE_SECURE=1`; con eso, quien entra por `http://` o por la IP es enviado al dominio.
- La base de datos y las fotos están en el volumen Docker `votaciones-rf_datos`.

Ver la contraseña del panel:

    grep ADMIN_PASSWORD ~/votaciones-rf/.env

El puerto 8090 debe seguir abierto en Oracle (Security List), porque Cloudflare entra por ahí.

## Antes del evento
Anula los votos de prueba uno por uno en el panel, o borra toda la base
(**elimina todos los votos, categorías y fotos**):

    cd ~/votaciones-rf && docker compose down && docker volume rm votaciones-rf_datos && docker compose up -d

## Copia de seguridad

    docker compose exec app python -c "import sqlite3; sqlite3.connect('data/votos.db').backup(sqlite3.connect('data/copia.db'))"
    docker compose cp app:/app/data/copia.db ./copia.db

## Probar en local

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt pytest
    .venv/bin/python -m pytest
    SECRET_KEY=x ADMIN_PASSWORD=prueba-local .venv/bin/flask --app app:crear_app run --port 5055

## Límites conocidos
- No se verifica la identidad: quien borre sus cookies y cambie de red puede votar otra vez.
- El tramo entre Cloudflare y el servidor va sin cifrar (modo flexible).

## Respaldos y nueva votación

- La app guarda sola un respaldo diario (base + fotos) en `data/respaldos/`, y otro antes de eliminar una categoría o un nominado y antes de empezar una nueva votación. Conserva 14 diarios y 30 del resto.
- **Descargar respaldo** en el panel baja un `.tar.gz` con `votos.db` y `fotos/`. Para restaurar: detener la app, reemplazar esos dos en el volumen `datos` y volver a iniciarla.
- **Empezar una nueva votación** (solo con la votación cerrada, escribiendo `NUEVA`) archiva los resultados actuales en «Votaciones anteriores» (podio y CSV) y deja los votos en cero, con las mismas categorías o vacía. El link y el QR no cambian.
