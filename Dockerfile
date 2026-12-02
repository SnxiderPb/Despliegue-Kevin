FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates wget \
    && wget -q https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -O /app/rds-global-bundle.pem \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /usr/sbin/nologin app \
    && chown app:app /app/rds-global-bundle.pem

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app:app backend ./backend
COPY --chown=app:app wsgi.py ./
COPY --chown=app:app *.Html ./
COPY --chown=app:app *.Css ./
COPY --chown=app:app *.Js ./

ENV NODE_ENV=production
ENV DB_SSL_CA_PATH=/app/rds-global-bundle.pem
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

USER app

EXPOSE 3000

ENTRYPOINT ["sh", "backend/entrypoint.sh"]
