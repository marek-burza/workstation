FROM python:3.13.18-alpine3.25

RUN apk add --no-cache \
    enscript \
    ghostscript \
    imagemagick \
    poppler-utils \
    qpdf

COPY --chmod=0755 *.py /usr/local/bin/

RUN adduser -D -u 1000 user
USER 1000
WORKDIR /home/user/workspace

HEALTHCHECK NONE
