import socket
import unittest

from proxy import handle_client


class ProxyTests(unittest.TestCase):
    def exchange(self, request):
        client, accepted = socket.socketpair()

        with client, accepted:
            client.settimeout(1)
            client.sendall(request)
            client.shutdown(socket.SHUT_WR)

            handle_client(accepted, ("local", 0))

            with client.makefile("rb") as response:
                return response.read()

    def test_denied_destination(self):
        response = self.exchange(
            b"GET http://example.test/ HTTP/1.1\r\n"
            b"Host: example.test\r\n"
            b"\r\n"
        )

        self.assertTrue(
            response.startswith(b"HTTP/1.1 403 ")
        )

    def test_incomplete_body(self):
        response = self.exchange(
            b"POST http://10.77.0.10:8000/ HTTP/1.1\r\n"
            b"Host: 10.77.0.10:8000\r\n"
            b"Content-Length: 5\r\n"
            b"\r\n"
            b"Hi"
        )

        self.assertTrue(
            response.startswith(b"HTTP/1.1 400 ")
        )