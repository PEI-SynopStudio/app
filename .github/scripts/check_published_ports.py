# T4.29: only Traefik (80 and 443) may be reachable from other machines; every other published port must be bound
# to this machine. Reads `docker compose config --format json` on stdin.
import json
import sys

LOCAL_ADDRESSES = ("127.0.0.1", "::1")
ALLOWED = [("traefik", "443"), ("traefik", "80")]

services = json.load(sys.stdin)["services"]
open_ports = sorted(
    (name, str(port.get("published")))
    for name, service in services.items()
    for port in service.get("ports", [])
    if port.get("host_ip") not in LOCAL_ADDRESSES
)
if open_ports != sorted(ALLOWED):
    sys.exit(f"Ports reachable from other machines: {open_ports}; only {sorted(ALLOWED)} are allowed")
print(f"Reachable from other machines: {open_ports}")
