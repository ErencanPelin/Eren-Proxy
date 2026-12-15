import time
import socket
from urllib.parse import urlsplit

HOST = "10.77.0.1"
PORT = 8080
MAX_BODY_SIZE = 1024 * 1024  # 1 MB
CLIENT_TIMEOUT = 10  # seconds
HEADER_DEADLINE = 15

server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

server.bind((HOST, PORT))
server.listen()

print(f"Listening on {HOST}:{PORT}")

class RequestTimeout(Exception):
    pass

def receive_client_data(connection, size):
    try:
        return connection.recv(size)
    except socket.timeout as e:
        raise RequestTimeout("Client request timed out") from e

def read_chunked_body(connection, initial_data, max_body_size):
    buffered = bytearray(initial_data)
    raw_body = bytearray()
    decoded_size = 0

    def read_line():
        while True:
            index = buffered.find(b"\r\n")

            if index != -1:
                line = bytes(buffered[:index + 2])
                del buffered[:index + 2]
                return line

            if len(buffered) > 8192:
                raise ValueError("Chunk line too large")

            chunk = receive_client_data(connection, 4096)

            if not chunk:
                raise ValueError("Incomplete chunked body")

            buffered.extend(chunk)

    def read_exactly(length):
        while len(buffered) < length:
            chunk = receive_client_data(
                connection,
                min(4096, length - len(buffered))
            )

            if not chunk:
                raise ValueError("Incomplete chunk data")

            buffered.extend(chunk)

        result = bytes(buffered[:length])
        del buffered[:length]

        return result

    def append_raw(data):
        raw_body.extend(data)

        if len(raw_body) > max_body_size + 65536:
            raise ValueError("Encoded body too large")

    while True:
        # Read the chunk-size line
        size_line = read_line()
        append_raw(size_line)

        size_text = size_line[:-2].split(b";", 1)[0].strip()

        if not size_text or any(
            char not in b"0123456789abcdefABCDEF"
            for char in size_text
        ):
            raise ValueError("Invalid chunk size")

        chunk_size = int(size_text, 16)

        # A zero-size chunk marks the end of the data
        if chunk_size == 0:
            while True:
                trailer = read_line()
                append_raw(trailer)

                if trailer == b"\r\n":
                    break

                if b":" not in trailer:
                    raise ValueError("Invalid chunk trailer")

            break

        decoded_size += chunk_size

        if decoded_size > max_body_size:
            raise ValueError("Request body too large")

        # Read the actual chunk data
        chunk_data = read_exactly(chunk_size)
        delimiter = read_exactly(2)

        if delimiter != b"\r\n":
            raise ValueError("Invalid chunk delimiter")

        append_raw(chunk_data)
        append_raw(delimiter)

    return bytes(raw_body)

while True:
    connection, address = server.accept()

    print(f"\nConnection received from {address}")

    try:
        connection.settimeout(CLIENT_TIMEOUT)

        # 1. Read the complete HTTP request headers
        deadline = time.monotonic() + HEADER_DEADLINE
        request_data = b""

        while b"\r\n\r\n" not in request_data:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise RequestTimeout("Header deadline exceeded")

            connection.settimeout(min(CLIENT_TIMEOUT, remaining))

            try:            
                chunk = receive_client_data(connection, 4096)
            finally:
                connection.settimeout(CLIENT_TIMEOUT)

            if time.monotonic() > deadline:
                raise RequestTimeout("Header deadline exceeded")

            if not chunk:
                break

            request_data += chunk

            if len(request_data) > 65536:
                raise ValueError("Request headers too large")

        if b"\r\n\r\n" not in request_data:
            raise ValueError("Incomplete HTTP request")

        # 2. Split headers and body
        header_data, body = request_data.split(b"\r\n\r\n", 1)

        lines = header_data.decode("iso-8859-1").split("\r\n")

        method, target, version = lines[0].split(" ", 2)

        print(f"Method: {method}")
        print(f"Target: {target}")

        if method not in ("GET", "POST"):
            raise NotImplementedError(
                f"Method {method} is not supported"
            )

        # 3. Parse incoming headers
        headers = []

        for line in lines[1:]:
            name, separator, value = line.partition(":")

            if not separator or not name.strip():
                raise ValueError("Malformed HTTP header")

            headers.append((name.strip(), value.strip()))

        content_lengths = [
            value for name, value in headers
            if name.lower() == "content-length"
        ]

        transfer_encodings = [
            value for name, value in headers
            if name.lower() == "transfer-encoding"
        ]

        # 4. Determine request body length
        if transfer_encodings and content_lengths:
            raise ValueError(
                "Cannot accept both Transfer-Encoding and Content-Length"
            )

        has_transfer_encoding = False

        if transfer_encodings:
            codings = [
                coding.strip().lower()
                for value in transfer_encodings
                for coding in value.split(",")
            ]

            if codings != ["chunked"]:
                raise NotImplementedError(
                    "Only chunked transfer encoding is supported"
                )

            body = read_chunked_body(
                connection,
                body,
                MAX_BODY_SIZE
            )

            has_transfer_encoding = True

        else:
            if len(content_lengths) > 1:
                raise ValueError("Duplicate Content-Length headers")

            has_content_length = bool(content_lengths)

            if has_content_length:
                raw_length = content_lengths[0]

                if not raw_length.isascii() or not raw_length.isdecimal():
                    raise ValueError("Invalid Content-Length")

                content_length = int(raw_length)
            else:
                content_length = 0

            if content_length > MAX_BODY_SIZE:
                raise ValueError("Request body too large")

            if len(body) > content_length:
                raise ValueError("Unexpected data after request body")

            while len(body) < content_length:
                chunk = receive_client_data(
                    connection,
                    min(4096, content_length - len(body))
                )

                if not chunk:
                    raise ValueError("Incomplete request body")

                body += chunk

        if len(content_lengths) > 1:
            raise ValueError("Duplicate Content-Length headers")

        has_content_length = bool(content_lengths)

        if has_content_length:
            raw_length = content_lengths[0]

            if not raw_length.isascii() or not raw_length.isdecimal():
                raise ValueError("Invalid Content-Length")

            content_length = int(raw_length)
        else:
            content_length = 0

        if content_length > MAX_BODY_SIZE:
            raise ValueError("Request body too large")

        # 5. Read any remaining body bytes
        if len(body) > content_length:
            raise ValueError("Unexpected data after request body")

        while len(body) < content_length:
            chunk = receive_client_data(
                connection,
                min(4096, content_length - len(body))
            )

            if not chunk:
                raise ValueError("Incomplete request body")

            body += chunk

        print(f"Received body: {len(body)} bytes")

        # 6. Extract destination URL
        parsed = urlsplit(target)

        if parsed.scheme != "http" or not parsed.hostname:
            raise ValueError("Invalid HTTP destination")

        host = parsed.hostname
        port = parsed.port or 80

        # Restrict destinations to our lab server
        if host != "10.77.0.10" or port != 8000:
            raise PermissionError("Destination not allowed in this lab")

        path = parsed.path or "/"

        if parsed.query:
            path += "?" + parsed.query

        # 7. Remove hop-by-hop headers
        connection_tokens = {
            token.strip().lower()
            for name, value in headers
            if name.lower() == "connection"
            for token in value.split(",")
        }

        hop_by_hop = {
            "connection",
            "proxy-connection",
            "keep-alive",
            "te",
            "trailer",
            "transfer-encoding",
            "upgrade"
        } | connection_tokens

        # 8. Reconstruct the HTTP request
        forwarded_headers = [
            f"{method} {path} HTTP/1.1",
            f"Host: {host}:{port}"
        ]

        for name, value in headers:
            lower_name = name.lower()

            if lower_name in hop_by_hop or lower_name in (
                "host",
                "content-length"
            ):
                continue

            forwarded_headers.append(f"{name}: {value}")

        if has_content_length:
            forwarded_headers.append(
                f"Content-Length: {content_length}"
            )
        
        if has_transfer_encoding:
            forwarded_headers.append(
                "Transfer-Encoding: chunked"
            )

        forwarded_headers.extend([
            "Connection: close",
            "",
            ""
        ])

        forwarded_request = (
            "\r\n".join(forwarded_headers).encode("iso-8859-1")
            + body
        )

        # 5. Establish a TCP connection to the destination
        print(f"Connecting to {host}:{port}")

        with socket.create_connection((host, port), timeout=5) as upstream:
            # 6. Forward the HTTP request
            upstream.sendall(forwarded_request)

            print("Request forwarded successfully")

            # 7. Relay the destination's response
            while True:
                response = upstream.recv(4096)

                if not response:
                    break

                connection.sendall(response)

            print("Response relayed successfully")
    except RequestTimeout as e:
        print (f"Request timeout: {e}")

        try:
            connection.sendall(
                b"HTTP/1.1 408 Request Timeout\r\n"
                b"Content-Length: 0\r\n"
                b"Connection: close\r\n\r\n"
            )
        except OSError:
            pass
    except NotImplementedError as exc:
        print(f"Not implemented: {exc}")
        body = b"Method or feature not supported"

        connection.sendall(
            b"HTTP/1.1 501 Not Implemented\r\n"
            + f"Content-Length: {len(body)}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + body
        )
    except PermissionError as exc:
        print(f"Blocked: {exc}")
        body = str(exc).encode()
        connection.sendall(
            b"HTTP/1.1 403 Forbidden\r\n"
            + f"Content-Length: {len(body)}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + body
        )
    except ValueError as exc:
        print(f"Invalid request: {exc}")
        body = b"Bad request"

        connection.sendall(
            b"HTTP/1.1 400 Bad Request\r\n"
            + f"Content-Length: {len(body)}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + body
        )

    except OSError as exc:
        print(f"Proxy error: {exc}")
        body = b"Upstream server error"

        connection.sendall(
            b"HTTP/1.1 502 Bad Gateway\r\n"
            + f"Content-Length: {len(body)}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + body
        )
    finally:
        connection.close()
        print(f"Connection closed for {address}")
