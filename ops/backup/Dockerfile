FROM postgres:18-alpine
RUN apk add --no-cache age
COPY ops/backup/backup.sh /usr/local/bin/backup.sh
ENTRYPOINT ["/usr/local/bin/backup.sh"]
