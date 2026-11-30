FROM python:3.11-slim AS assets
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
COPY tailwind.config.js tailwind.config.js
COPY dashboard/templates dashboard/templates
COPY dashboard/static dashboard/static
RUN curl -fsSL -o /tmp/tailwindcss https://github.com/tailwindlabs/tailwindcss/releases/download/v3.4.17/tailwindcss-linux-x64 \
    && chmod +x /tmp/tailwindcss \
    && /tmp/tailwindcss -c tailwind.config.js -i dashboard/static/css/input.css -o dashboard/static/css/app.css --minify

FROM python:3.11-slim
WORKDIR /app
RUN useradd --create-home --uid 10001 robot
COPY requirements.txt requirements-vps.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-vps.txt
COPY server server
COPY sim sim
COPY dashboard dashboard
COPY --from=assets /src/dashboard/static/css/app.css dashboard/static/css/app.css
RUN mkdir -p /data /data/logs && chown -R robot:robot /app /data
USER robot
ENV ROBOT_DB_PATH=/data/robot.db \
    ROBOT_LOG_DIR=/data/logs \
    ROBOT_BIND_HOST=0.0.0.0 \
    ROBOT_SERVER_MODE=vps \
    ROBOT_AUTH_REQUIRED=true
EXPOSE 8000
CMD ["gunicorn", "-k", "gthread", "-w", "1", "--threads", "32", "-b", "0.0.0.0:8000", "server.wsgi:app"]
