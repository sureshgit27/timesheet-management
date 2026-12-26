FROM python:3.12-slim-bookworm AS dependencies
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
RUN /opt/venv/bin/python -m pip install --no-cache-dir --upgrade "pip==26.3.1"
WORKDIR /build
COPY requirements.txt .
RUN /opt/venv/bin/python -m pip install --no-cache-dir -r requirements.txt "PyMySQL[rsa]" "bcrypt<5" \
    && /opt/venv/bin/python -m pip check

FROM python:3.12-slim-bookworm AS runtime
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/timesheet
RUN groupadd --gid 10001 timesheet \
    && useradd --uid 10001 --gid 10001 --create-home timesheet \
    && mkdir -p /var/lib/timesheet/recovery /var/lib/timesheet/notifications \
    && touch /var/lib/timesheet/recovery/.volume /var/lib/timesheet/notifications/.volume \
    && chown -R 10001:10001 /var/lib/timesheet \
    && chmod 700 /var/lib/timesheet/recovery /var/lib/timesheet/notifications
COPY --from=dependencies /opt/venv /opt/venv
WORKDIR /opt/timesheet/backend
COPY app /opt/timesheet/backend/app
COPY alembic /opt/timesheet/backend/alembic
COPY alembic.ini /opt/timesheet/backend/alembic.ini
COPY scripts /opt/timesheet/backend/scripts
COPY database /opt/timesheet/backend/database
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
