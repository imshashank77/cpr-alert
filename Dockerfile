FROM python:3.12-slim
WORKDIR /app
COPY *.py ./
ENV PYTHONUNBUFFERED=1
# Settings (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, NTFY_TOPIC) come from the host's environment.
CMD ["python", "alerts.py", "--service"]
