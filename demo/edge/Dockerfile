# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

## The demo's edge (dev/demo.md, The edge): nginx with the stack's config built in. Build it from
## the repo root, as compose.demo.yaml does:
##   docker build -f demo/edge/Dockerfile .

FROM nginx:1.31-alpine@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8

## the modes are set here, not taken from the checkout: a checkout made with umask 077 leaves the
## files to their owner, and the edge's root has no CAP_DAC_OVERRIDE to read them anyway. The base
## image has no /etc/nginx/templates, and a COPY that creates it gives it a mode that depends on the
## BuildKit version (a current one gives it the file's 0644, with no search bit).
RUN install -d -m 0755 /etc/nginx/templates
COPY --chmod=0644 demo/edge/default.conf.template /etc/nginx/templates/default.conf.template
COPY --chmod=0755 demo/edge/15-trusted-proxies.sh /docker-entrypoint.d/15-trusted-proxies.sh
