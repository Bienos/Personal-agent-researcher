# Base images come from the ECR Public mirror of the Docker official images (no Docker Hub pull limits).
# One image: API + built web app + in-process worker. Built and run by Render (render.yaml).
# The store (SQLite + raw pages) lives on the mounted disk, never in the image.

FROM public.ecr.aws/docker/library/node:22-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npx vite build

FROM public.ecr.aws/docker/library/python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf \
    DOS_WEB_DIST=/app/web/dist
WORKDIR /app
# Run from the source tree: the server finds its seed files relative to the repository root.
COPY server/pyproject.toml server/pyproject.toml
COPY server/doddy_os server/doddy_os
RUN pip install -e ./server
# Bake the local embedding model into the image so a restart never re-downloads it.
RUN python -c "from model2vec import StaticModel; StaticModel.from_pretrained('minishlab/potion-base-32M')"
COPY server/seed server/seed
COPY --from=web /app/web/dist web/dist
# Runs as root: a Render disk is mounted root-owned.
CMD ["python", "-m", "doddy_os", "serve"]
