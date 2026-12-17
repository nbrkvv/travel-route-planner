FROM python:3.13-slim
WORKDIR /app
COPY mvp/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src src
COPY lab5/participants/ml/code lab5/participants/ml/code
COPY mvp mvp
USER 10001
CMD ["python","-m","uvicorn","mvp.api:app","--host","0.0.0.0"]
