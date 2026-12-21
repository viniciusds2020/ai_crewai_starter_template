FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN groupadd --gid 10001 starter && useradd --uid 10001 --gid starter --create-home starter \
    && mkdir /app/knowledge /app/state /app/data && chmod 700 /app/state && chown -R starter:starter /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
COPY --chown=starter:starter crewai_starter ./crewai_starter
COPY --chown=starter:starter main.py .
USER starter
EXPOSE 8000
CMD ["uvicorn", "crewai_starter.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
