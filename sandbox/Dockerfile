# Execution stays gated by the separate launcher and security review.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
RUN pip install --no-cache-dir pytest==8.3.5 coverage==7.8.0 mutmut==3.3.1
RUN if ! getent passwd 65534 >/dev/null; then \
        useradd --uid 65534 --no-create-home --shell /usr/sbin/nologin sandbox; \
    fi
WORKDIR /workspace
COPY sandbox/runner /opt/runner
USER 65534:65534
ENTRYPOINT ["python", "/opt/runner/main.py"]
