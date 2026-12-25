FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir .
COPY examples ./examples
COPY configs ./configs
ENTRYPOINT ["python", "-m", "data_pipeline"]
CMD ["run", "--config", "configs/demo.yaml", "--output", "/app/runs/demo"]
