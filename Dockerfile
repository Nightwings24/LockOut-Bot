FROM python:3.12-slim

# postgresql-client provides pg_dump for the scheduled backups
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# Print logs straight away instead of buffering them
ENV PYTHONUNBUFFERED=1
CMD ["python", "main.py"]
