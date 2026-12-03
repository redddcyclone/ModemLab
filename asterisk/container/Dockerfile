FROM ubuntu:26.04

RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d \
    && chmod 755 /usr/sbin/policy-rc.d \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y \
        --no-install-recommends asterisk \
    && asterisk -V | grep -E '^Asterisk 22\.'

RUN rm -rf /var/lib/apt/lists/*

COPY entrypoint.sh /usr/local/bin/modemlab-asterisk

RUN chmod 755 /usr/local/bin/modemlab-asterisk

ENTRYPOINT ["/usr/local/bin/modemlab-asterisk"]
