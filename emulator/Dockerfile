FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home appuser
USER appuser

COPY emulator.py .

ENV PYTHONUNBUFFERED=1

CMD ["python", "emulator.py"]
