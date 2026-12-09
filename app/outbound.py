"""A hard block that keeps a test site's made-up stations off the public networks (Meshtastic, APRS-IS and CWOP, SondeHub).

A test site is one whose image carries the file app/no_public_send (written only by tests/deploy_test.sh, never committed or released) or whose environment has NO_PUBLIC_SEND=1. No setting in the
admin pages can lift it. A test site may still send to servers on its own private network, which is what the test suites use as stand-ins."""
import ipaddress
import os
import socket

MARKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no_public_send")
REFUSED = "This is a test site: sending to public networks is blocked."


def blocked_site():
    return os.environ.get("NO_PUBLIC_SEND") == "1" or os.path.exists(MARKER)


def allowed(host):
    """May this site send to `host`? Always on a real site; on a test site only when every address of the host is private. An unknown name is refused."""
    if not blocked_site():
        return True
    try:
        found = {i[4][0].split("%")[0] for i in socket.getaddrinfo(host, None)}
        return bool(found) and all(not ipaddress.ip_address(a).is_global for a in found)
    except (OSError, ValueError, UnicodeError):
        return False
