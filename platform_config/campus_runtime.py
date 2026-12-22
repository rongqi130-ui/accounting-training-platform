"""Shared configuration for the direct campus HTTP listener."""
from ipaddress import IPv4Address


def parse_address(address):
    host, sep, port = address.rpartition(":")
    if not sep:
        raise ValueError("Use an explicit IPv4 address and port.")
    ip = IPv4Address(host)
    if ip.is_unspecified or ip.is_multicast or int(ip) == 0xffffffff:
        raise ValueError("Use a specific campus or loopback IPv4 address.")
    if not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    return str(ip), int(port)


def validate_threads(threads):
    if not 1 <= threads <= 64:
        raise ValueError("Threads must be between 1 and 64.")
    return threads
