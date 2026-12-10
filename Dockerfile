# Open Vibes AI: the engine, CalculiX and the web UI in one image.
# bookworm: Debian 13 (trixie) dropped the calculix-ccx package
FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.source="https://github.com/imposiblaa/Open-Vibes-AI" \
      org.opencontainers.image.description="Open Vibes AI: design and tune mallet-percussion bars (openvibes ui)"

# CI passes the date here so apt packages refresh daily instead of freezing in the cache.
ARG REFRESH=local
# calculix-ccx: the 3D solver. The GL/X libraries are what gmsh's wheel links against
# (it never opens a window here).
RUN apt-get update \
 && apt-get install -y --no-install-recommends calculix-ccx curl ca-certificates tzdata \
      libgl1 libglu1-mesa libxcursor1 libxinerama1 libxft2 libxrender1 libgomp1 \
 && rm -rf /var/lib/apt/lists/*

# Run as the host user that owns ./data (1000:1000 by default; see compose.yaml).
ARG UID=1000
ARG GID=1000
RUN groupadd -g "${GID}" app && useradd -m -u "${UID}" -g "${GID}" app
WORKDIR /app
COPY pyproject.toml README.md ./
COPY openvibes ./openvibes
RUN pip install --no-cache-dir ".[fem3d,ui]" && openvibes materials > /dev/null
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

USER app
ENV HOME=/home/app PYTHONUNBUFFERED=1 \
    OPENVIBES_DATA=/data OPENVIBES_PORT=80 OPENVIBES_WORKERS=2 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
VOLUME /data
EXPOSE 80
HEALTHCHECK --interval=60s --timeout=5s CMD curl -fsS "http://127.0.0.1:${OPENVIBES_PORT}/healthz" || exit 1
ENTRYPOINT ["entrypoint.sh"]
CMD ["ui"]
