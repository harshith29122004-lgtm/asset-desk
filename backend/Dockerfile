FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/*.py ./
COPY data/devices.csv /app/data/devices.csv
RUN useradd --system --create-home assetdesk && mkdir /state && chown assetdesk /state
USER assetdesk
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
