"""netguard.public_url: links from the app must not reach this server or the home network.

    docker exec recipe-server python -m pytest test_netguard.py
"""
import socket

import pytest

from netguard import public_url


def fake(*ips):
    return lambda host, port: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in ips]


@pytest.mark.parametrize("ip", ["127.0.0.1", "192.168.1.10", "10.0.0.5", "172.18.0.3",
                                "100.101.102.103", "169.254.169.254", "0.0.0.0", "::1", "fe80::1%eth0"])
def test_private_addresses_are_refused(ip):
    assert not public_url("http://host.example/recipe/x", resolve=fake(ip))


def test_public_address_is_allowed():
    assert public_url("https://www.example.com/stew", resolve=fake("93.184.216.34"))


def test_one_private_answer_among_public_ones_is_refused():
    assert not public_url("https://x.example/", resolve=fake("93.184.216.34", "127.0.0.1"))


def test_no_host_or_no_answer_is_refused():
    def fails(host, port):
        raise socket.gaierror("no such host")
    assert not public_url("file:///etc/passwd")
    assert not public_url("https://nowhere.invalid/", resolve=fails)
    assert not public_url("http://localhost:8000/recipe/x")    # the real resolver: loopback
