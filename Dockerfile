FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py reporter.py report.py storage.py machines.py ./
COPY templates ./templates
COPY static ./static

# Run as a non-root user
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

# Web app by default. The scheduled job overrides the command with: python reporter.py
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT} --workers 2 --access-logfile - app:app"]
