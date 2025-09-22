# run builder
# Use a Python image with uv pre-installed
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

# Install the project into `/app`
WORKDIR /app

RUN apt-get update && apt-get install git -y

# Enable bytecode compilation
ENV UV_COMPILE_BYTECODE=1

# Copy from the cache instead of linking since it's a mounted volume
ENV UV_LINK_MODE=copy

RUN --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv lock
# Install the project's dependencies using the lockfile and settings
RUN --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-dev

# Then, add the rest of the project source code and install it
# Installing separately from its dependencies allows optimal layer caching
ADD . /app
RUN --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-cache


# run stage
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
ENV TZ=Europe/Moscow

RUN apt-get update && apt-get install zsh neovim -y
# retrieve packages from build stage
WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY src/ src/
COPY service-account.json /app/service-account.json

ENV PATH="/app/.venv/bin:$PATH"

CMD ["python", "-m", "src"]