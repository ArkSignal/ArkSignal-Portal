#!/bin/sh
# Push the working tree to the test box, rebuild, and refresh both portals (throwaway :18430 and persistent :18431).
cd "$(dirname "$0")/.." || exit 1
# the mark that keeps a test site's made-up stations off the public networks (app/outbound.py): in the test image only, never committed
: > app/no_public_send || exit 1
trap 'rm -f app/no_public_send' EXIT
tar czf /tmp/portal.tgz --exclude=.env --exclude=data --exclude=__pycache__ --exclude=.git --exclude=TEST_CREDENTIALS.md . || exit 1
scp -q /tmp/portal.tgz nastemp:adsb-portal/ || exit 1
ssh -q nastemp "cd ~/adsb-portal && tar xzf portal.tgz && rm portal.tgz && echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker compose up -d --build && echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker tag ghcr.io/arksignal/arksignal-portal:latest mallison01/adsb-portal:latest && cd ~/adsb-portal-persist && echo $TEST_SUDO_PASSWORD | sudo -S -p '' /usr/local/bin/docker compose -p adsbpersist up -d --force-recreate portal-app" 2>&1 | grep -v "^\*\*" | tail -8
python3 tests/testsite_on.py || true   # every feature switched on for the test sites (the deploy keeps their data, the suites do not)
