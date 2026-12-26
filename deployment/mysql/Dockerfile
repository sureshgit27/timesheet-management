FROM mysql:26.10
COPY 10-runtime-user.sh /docker-entrypoint-initdb.d/10-runtime-user.sh
RUN sed -i 's/\r$//' /docker-entrypoint-initdb.d/10-runtime-user.sh \
    && chmod 0755 /docker-entrypoint-initdb.d/10-runtime-user.sh
