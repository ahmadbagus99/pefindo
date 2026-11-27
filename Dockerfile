FROM python:3.12-slim
WORKDIR /service
COPY server.py test-identities.json ./
COPY fixtures ./fixtures
RUN mkdir /data && chown -R 10001:10001 /data /service
USER 10001:10001
ENV HOST=0.0.0.0 PORT=8091 DATABASE=/data/state.sqlite3
EXPOSE 8091
CMD ["python", "server.py"]
