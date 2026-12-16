import socket
import unittest
from unittest.mock import Mock
from http import HTTPStatus

from proxy import handle_client, parse_request_headers, read_headers, build_error_response, BodyFraming, determine_body_framing, MAX_BODY_SIZE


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
        self.assertEqual(
            response.split(b"\r\n\r\n", 1)[1],
            b"Forbidden"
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

    def test_unsupported_method(self):
        response = self.exchange(
            b"PUT http://10.77.0.10:8000/ HTTP/1.1\r\n"
            b"Host: 10.77.0.10:8000\r\n"
            b"Content-Length: 0\r\n"
            b"\r\n"
        )

        self.assertTrue(
            response.startswith(b"HTTP/1.1 501 ")
        )


class HeaderTests(unittest.TestCase):
    def test_split_delimiter(self):
        connection = Mock()

        head = b"POST / HTTP/1.1\r\nContent-Length: 5"

        connection.recv.side_effect = [
            head + b"\r\n\r",
            b"\nHe"
        ]

        self.assertEqual(
            read_headers(connection),
            (head, b"He")
        )

    def test_repeated_fields(self):
        head = (
            b"GET / HTTP/1.1\r\n"
            b"X-Lab: one\r\n"
            b"X-Lab: two"
        )

        request = parse_request_headers(head)

        self.assertEqual(request.method, "GET")
        self.assertEqual(request.target, "/")
        self.assertEqual(request.version, "HTTP/1.1")

        self.assertEqual(
            request.headers,
            (
                ("X-Lab", "one"),
                ("X-Lab", "two"),
            )
        )

class ErrorResponseTests(unittest.TestCase):
    def test_utf8_length(self):
        response = build_error_response(HTTPStatus.BAD_REQUEST, "café".encode())

        self.assertEqual(response, (
            b"HTTP/1.1 400 Bad Request\r\n"
            b"Content-Length: 5\r\n"
            b"Connection: close\r\n\r\n"
            b"caf\xc3\xa9"
        ))

class FramingTests(unittest.TestCase):

    def test_valid(self):
        cases = [
            (
                (),
                BodyFraming.NONE,
                0
            ),
            (
                (("Content-Length", "0"),),
                BodyFraming.CONTENT_LENGTH,
                0
            ),
            (
                (("content-length", "5"),),
                BodyFraming.CONTENT_LENGTH,
                5
            ),
            (
                (("Transfer-Encoding", "Chunked"),),
                BodyFraming.CHUNKED,
                None
            ),
        ]

        for headers, kind, length in cases:
            with self.subTest(headers=headers):
                self.assertEqual(
                    determine_body_framing(headers),
                    (kind, length)
                )

    def test_invalid(self):
        cl = ("Content-Length", "5")

        cases = [
            (cl, cl),
            (cl, ("Transfer-Encoding", "chunked")),
            (("Content-Length", "-1"),),
            (("Content-Length", str(MAX_BODY_SIZE + 1)),),
        ]

        for headers in cases:
            with self.subTest(headers=headers):
                with self.assertRaises(ValueError):
                    determine_body_framing(headers)