#!/bin/sh
# Install or update the K2AAM noise logger. Run with sudo from this directory.
set -e
cd "$(dirname "$0")"
install -m 755 k2aam-noise-logger /usr/local/bin/k2aam-noise-logger
install -m 644 k2aam-noise-logger.service /etc/systemd/system/k2aam-noise-logger.service
systemctl daemon-reload
systemctl enable k2aam-noise-logger.service
systemctl restart k2aam-noise-logger.service
echo "Noise logger running. Log: journalctl -u k2aam-noise-logger -f   Data: /var/lib/k2aam-noise/noise.db"
