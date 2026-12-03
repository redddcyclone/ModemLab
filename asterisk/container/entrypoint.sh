#!/bin/sh

prepare() {
    mkdir -p /run/asterisk &&
        chown asterisk:asterisk /run/asterisk ||
        return 1

    for name in \
        pjsip.conf \
        pjsip-modemlab.conf \
        pjsip-atas.conf \
        extensions.conf \
        extensions-modemlab.conf \
        rtp.conf \
        manager.conf \
        http.conf \
        logger.conf \
        modules.conf
    do
        if [ ! -f "/modemlab-config/$name" ]; then
            printf '[ERROR] Missing configuration: %s\n' \
                "$name" >&2
            return 1
        fi

        install -m 0600 \
            -o asterisk -g asterisk \
            "/modemlab-config/$name" \
            "/etc/asterisk/$name" ||
            return 1
    done
}

prepare &&
    exec /usr/sbin/asterisk \
        -f -U asterisk -G asterisk -vv
