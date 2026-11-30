# The API (and the CLI) as the compose file runs it (docs/deployment.md): on its database, which
# also holds its settings. The secrets come from the environment.

# Each image by its tag and its digest: a rebuild takes exactly this image, never a newer one the
# machine happens to pull, and Dependabot proposes the next digest when the tag is rebuilt
# (docs/deployment.md, "Redeploying").
# uv, in a stage of its own: Dependabot updates the images of `FROM` lines only, not an image
# named in `COPY --from`.
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

# Build: the virtual environment, without uv's cache, which the image does not need.
FROM python:3.12-slim-trixie@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
# Dependencies first, so a change to the code does not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY LICENSE ./
COPY src ./src
RUN uv sync --locked --no-dev

# Run: the environment and the code, without uv.
FROM python:3.12-slim-trixie@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
RUN useradd --system --uid 10001 --home-dir /app app
COPY --from=build /app/.venv ./.venv
COPY --from=build /app/src ./src
USER app
# The container is reached only through the interface's proxy (web/nginx/default.conf), which sets
# X-Forwarded-For to the browser's address alone and X-Forwarded-Proto to its scheme: the limits
# per address and the session cookie's Secure flag rely on them.
ENV PATH="/app/.venv/bin:$PATH" FORWARDED_ALLOW_IPS="*" PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["indijobhunter", "api", \
     "--host", "0.0.0.0", "--port", "8000"]
