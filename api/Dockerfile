FROM python:3.12-slim
WORKDIR /srv
# 창업 신청서 HWP 채우기(app/assistant/hwp_engine)가 Node.js 18 이상을 쓴다
RUN apt-get update && apt-get install -y --no-install-recommends nodejs && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY templates ./templates
RUN useradd --system app
RUN mkdir -p /srv/data && chown app:app /srv/data
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
