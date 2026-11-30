FROM ghcr.io/astral-sh/uv:python3.13-trixie

COPY ./zorvyn/pyproject.toml /zorvyn/pyproject.toml
COPY ./zorvyn/uv.lock /zorvyn/uv.lock
WORKDIR /zorvyn
RUN uv sync --frozen --no-dev --no-install-project -i https://mirrors.aliyun.com/pypi/simple/

COPY ./zorvyn /zorvyn
RUN uv sync --frozen --no-dev -i https://mirrors.aliyun.com/pypi/simple/

ENV TZ=Asia/Shanghai