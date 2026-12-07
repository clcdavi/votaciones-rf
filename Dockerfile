FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py categorias.json ./
COPY templates templates
COPY static static
RUN useradd -m votos && mkdir data && chown votos data
USER votos
EXPOSE 8000
# Un solo proceso: el límite de intentos del login vive en memoria.
CMD ["gunicorn", "--workers", "1", "--threads", "16", "--bind", "0.0.0.0:8000", "--access-logfile", "-", "app:crear_app()"]
