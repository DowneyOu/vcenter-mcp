FROM python:3.12-slim
# build 階段走 proxy 抓 PyPI(apigw 為封閉內網,需經內部 proxy 上網)
ARG HTTP_PROXY=
ARG HTTPS_PROXY=
ARG NO_PROXY=
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
EXPOSE 8000
CMD ["python", "-m", "vcenter_mcp.server"]
