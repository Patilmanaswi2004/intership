FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN SECRET_KEY=build-only python manage.py collectstatic --noinput \
    && useradd --create-home app && mkdir -p /data && chown -R app /data /app
USER app
ENV PORT=8000 SQLITE_PATH=/data/db.sqlite3 MEDIA_ROOT=/data/uploads
EXPOSE 8000
# Mount a volume on /data (SQLite + resumes) or point DB_ENGINE=mysql at a real database.
CMD ["sh", "-c", "python setup_db.py && gunicorn wsgi:application --bind 0.0.0.0:${PORT} --workers 3 --timeout 60"]
