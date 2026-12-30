# Start from a small Linux compyter that already has Python 3.12
From python:3.12-slim-bookworm

#Install Java, because spark runs on java
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps

# work inside the /app folder
WORKDIR /app

# install our python libraries
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt