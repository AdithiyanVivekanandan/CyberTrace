FROM postgres:16
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
USER postgres
WORKDIR /tmp
