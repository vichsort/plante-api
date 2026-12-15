# The same major version as the database: pg_dump refuses a newer server
FROM postgres:16-alpine

RUN apk add --no-cache age bash curl rclone tzdata

# rclone's way to say there is no configuration file: the scripts set everything in the environment
ENV RCLONE_CONFIG=/notfound

COPY *.sh /usr/local/bin/

USER postgres
# The Postgres image asks for SIGINT, which bash holds until its sleep ends
STOPSIGNAL SIGTERM
ENTRYPOINT []
CMD ["schedule.sh"]
