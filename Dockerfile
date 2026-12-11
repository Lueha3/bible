FROM python:3.12-slim

WORKDIR /app
ENV HOST=0.0.0.0 \
    PORT=8787 \
    PYTHONUNBUFFERED=1

COPY server.py ./
COPY app ./app
COPY data/proverbs_31.json ./data/proverbs_31.json
COPY static ./static
COPY scripts ./scripts

EXPOSE 8787

CMD ["python3", "server.py"]
