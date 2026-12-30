"""Finding an address and port that other devices on the network can use."""

import socket

EVERYWHERE = "0.0.0.0"
LOOPBACK = "127.0.0.1"
# Reserved for documentation. Nothing is sent: it only makes the system pick a route.
OUTSIDE = ("192.0.2.1", 9)


def address():
    """This computer's address on the local network, or loopback if offline."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(OUTSIDE)
            return probe.getsockname()[0]
        except OSError:
            return LOOPBACK


def free_port(preferred):
    """`preferred` unless something is listening there, else any free port."""
    with socket.socket() as probe:
        if probe.connect_ex((LOOPBACK, preferred)):
            return preferred
    with socket.socket() as probe:
        probe.bind((EVERYWHERE, 0))
        return probe.getsockname()[1]
