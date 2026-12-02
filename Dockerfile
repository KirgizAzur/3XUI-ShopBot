FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Виртуальное окружение вне каталога проекта: его не перекрывает bind-mount
# из docker-compose.yml.
RUN python3 -m venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

COPY . /app/project/
WORKDIR /app/project

RUN pip install --upgrade pip setuptools wheel \
    && pip install -e .

EXPOSE 1488

CMD ["python3", "-m", "shop_bot"]
