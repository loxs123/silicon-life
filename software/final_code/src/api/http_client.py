# -*- coding: utf-8 -*-
"""
基于 socket 的流式 HTTP 客户端，替代 requests.Session 的流式 POST 功能。
专为 ESP32 MicroPython 设计，支持 HTTPS (SSL)、chunked 传输编码和逐行迭代。

用法:
    client = StreamingClient()
    remaining = client.post_stream(url, host, port, headers, payload)
    for line in client.iter_lines(remaining):
        ...
    client.close()
"""

import socket
import ssl
import json

try:
    import uasyncio as asyncio
except ImportError:
    import asyncio


class StreamingClient:
    """流式 HTTP 客户端，等价于 requests.Session().post(..., stream=True) + iter_lines。"""

    def __init__(self):
        self.sock = None
        self._chunked = False
        self._content_length = None
        self._status_code = None

    def close(self):
        """关闭连接"""
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_path(url):
        """从完整 URL 中提取路径部分 (e.g. 'https://host/api/x' -> '/api/x')"""
        if url.startswith('http://'):
            url = url[7:]
        elif url.startswith('https://'):
            url = url[8:]
        slash = url.find('/')
        if slash == -1:
            return '/'
        return url[slash:]

    def _wrap_ssl(self, raw_sock, host):
        """用 SSL 包装 socket，兼容新旧 MicroPython"""
        try:
            ctx = ssl.create_default_context()
            try:
                ctx.verify_mode = ssl.CERT_NONE
            except (AttributeError, ValueError):
                pass
            return ctx.wrap_socket(raw_sock, server_hostname=host)
        except (AttributeError, NotImplementedError):
            # 旧版 MicroPython 没有 create_default_context
            return ssl.wrap_socket(raw_sock, server_hostname=host)

    # ------------------------------------------------------------------
    # 发送请求
    # ------------------------------------------------------------------

    def post_stream(self, url, host, port, headers, payload, timeout=60):
        """
        发送 HTTPS POST 请求，返回响应头之后的剩余数据。

        自动处理 SSL (端口 443)、响应头解析和传输编码检测。

        Returns:
            bytes: 响应头之后的剩余数据，传给 iter_lines 使用。
        """
        # 建立连接
        addr = socket.getaddrinfo(host, port)[0][-1]
        raw_sock = socket.socket()
        raw_sock.settimeout(timeout)
        raw_sock.connect(addr)

        # SSL 包装 (HTTPS)
        if port == 443:
            self.sock = self._wrap_ssl(raw_sock, host)
        else:
            self.sock = raw_sock

        # 构建 HTTP 请求
        body_bytes = json.dumps(payload).encode('utf-8')
        path = self._extract_path(url)

        request_lines = [
            "POST {} HTTP/1.1".format(path),
            "Host: {}".format(host),
            "Connection: close",
            "Content-Length: {}".format(len(body_bytes)),
        ]
        for k, v in headers.items():
            # 跳过 Connection，使用我们自己的 close
            if k.lower() == 'connection':
                continue
            request_lines.append("{}: {}".format(k, v))

        request = "\r\n".join(request_lines)
        self.sock.send(request.encode('utf-8') + b"\r\n\r\n" + body_bytes)

        # 读取响应头
        header_data = b""
        while b"\r\n\r\n" not in header_data:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise OSError("Connection closed while reading response headers")
            header_data += chunk

        # 解析状态码和响应头
        header_end = header_data.index(b"\r\n\r\n")
        header_section = header_data[:header_end].decode('utf-8', 'ignore')
        lines = header_section.split('\r\n')

        self._status_code = int(lines[0].split(' ')[1])

        self._chunked = False
        self._content_length = None
        for line in lines[1:]:
            key, sep, value = line.partition(':')
            if not sep:
                continue
            key = key.strip().lower()
            value = value.strip()
            if key == 'transfer-encoding' and 'chunked' in value.lower():
                self._chunked = True
            elif key == 'content-length':
                try:
                    self._content_length = int(value)
                except ValueError:
                    pass

        # 返回头部之后的剩余数据 (可能已包含部分 body)
        return header_data[header_end + 4:]

    # ------------------------------------------------------------------
    # 逐行迭代
    # ------------------------------------------------------------------

    def iter_lines(self, remaining_data=b""):
        """
        逐行迭代读取响应体，自动处理 chunked 编码。

        类似 requests 的 response.iter_lines(decode_unicode=True)。

        Yields:
            str: 每一行文本 (UTF-8 解码)，空行为空字符串。
        """
        line_buf = b""

        for raw_data in self._iter_content(remaining_data):
            line_buf += raw_data
            while b"\n" in line_buf:
                idx = line_buf.index(b"\n")
                line = line_buf[:idx]
                line_buf = line_buf[idx + 1:]
                if line.endswith(b"\r"):
                    line = line[:-1]
                yield line.decode('utf-8') if line else ""

        # 处理最后残留的数据 (没有尾部换行的情况)
        if line_buf:
            if line_buf.endswith(b"\r"):
                line_buf = line_buf[:-1]
            if line_buf:
                yield line_buf.decode('utf-8')

    # ------------------------------------------------------------------
    # 原始字节迭代 (内部)
    # ------------------------------------------------------------------

    def _iter_content(self, remaining_data=b""):
        """迭代读取响应体原始字节 (已解码 chunked 编码)"""
        if self._chunked:
            yield from self._iter_chunked(remaining_data)
        else:
            yield from self._iter_plain(remaining_data)

    def _iter_chunked(self, remaining_data=b""):
        """解码 chunked 传输编码，yield 原始字节块"""
        buf = remaining_data

        while True:
            # ---- 读取 chunk 大小行 ----
            while b"\r\n" not in buf:
                data = self.sock.recv(1024)
                if not data:
                    return
                buf += data

            line_end = buf.index(b"\r\n")
            size_str = buf[:line_end].decode('ascii').strip()
            # 处理 chunk extensions: "1a3;ext=val"
            if ';' in size_str:
                size_str = size_str.split(';')[0].strip()

            try:
                chunk_size = int(size_str, 16)
            except ValueError:
                return

            buf = buf[line_end + 2:]  # 跳过大小行的 \r\n

            # ---- chunk_size == 0 表示结束 ----
            if chunk_size == 0:
                # 读取 trailer (直到空行)
                while b"\r\n" not in buf:
                    data = self.sock.recv(1024)
                    if not data:
                        break
                    buf += data
                return

            # ---- 读取 chunk 数据 + 尾部 \r\n ----
            while len(buf) < chunk_size + 2:
                data = self.sock.recv(1024)
                if not data:
                    yield buf[:chunk_size]
                    return
                buf += data

            yield buf[:chunk_size]
            buf = buf[chunk_size + 2:]  # 跳过 chunk 数据和尾部 \r\n

    def _iter_plain(self, remaining_data=b""):
        """普通模式 (Content-Length 或 Connection: close)"""
        if remaining_data:
            yield remaining_data

        while True:
            data = self.sock.recv(1024)
            if not data:
                return
            yield data

    # ------------------------------------------------------------------
    # 异步版本：使用回调（MicroPython 不支持 async generator）
    # ------------------------------------------------------------------

    async def _recv_async(self, bufsize=1024):
        """非阻塞 recv，等待数据时让出事件循环"""
        while True:
            try:
                data = self.sock.recv(bufsize)
                if data is None:
                    # SSL 非阻塞模式：暂无数据，让出事件循环
                    await asyncio.sleep_ms(1)
                    continue
                if len(data) == 0:
                    return None  # 连接关闭
                return data
            except OSError:
                # EAGAIN / EWOULDBLOCK — 暂无数据，让出事件循环
                await asyncio.sleep_ms(1)

    @staticmethod
    def _extract_lines(line_buf, raw_data, on_line):
        """从 raw_data 中提取完整行，调用 on_line(str)，返回更新后的 line_buf"""
        line_buf += raw_data
        while b"\n" in line_buf:
            idx = line_buf.index(b"\n")
            line = line_buf[:idx]
            line_buf = line_buf[idx + 1:]
            if line.endswith(b"\r"):
                line = line[:-1]
            on_line(line.decode('utf-8') if line else "")
        return line_buf

    async def for_each_line_async(self, remaining_data, on_line):
        """
        异步逐行读取，每行调用 on_line(str)。
        替代 async generator（MicroPython 不支持 async def + yield）。
        """
        # 切换到非阻塞模式（SSL socket 可能不支持 settimeout，尝试 setblocking）
        try:
            self.sock.settimeout(0)
        except (AttributeError, OSError):
            try:
                self.sock.setblocking(False)
            except (AttributeError, OSError):
                pass
        line_buf = b""

        if self._chunked:
            buf = remaining_data
            while True:
                # ---- 读取 chunk 大小行 ----
                while b"\r\n" not in buf:
                    data = await self._recv_async()
                    if data is None:
                        if line_buf:
                            l = line_buf.rstrip(b"\r")
                            if l:
                                on_line(l.decode('utf-8'))
                        return
                    buf += data

                line_end = buf.index(b"\r\n")
                size_str = buf[:line_end].decode('ascii').strip()
                if ';' in size_str:
                    size_str = size_str.split(';')[0].strip()
                try:
                    chunk_size = int(size_str, 16)
                except ValueError:
                    return
                buf = buf[line_end + 2:]

                if chunk_size == 0:
                    while b"\r\n" not in buf:
                        data = await self._recv_async()
                        if data is None:
                            break
                        buf += data
                    if line_buf:
                        l = line_buf.rstrip(b"\r")
                        if l:
                            on_line(l.decode('utf-8'))
                    return

                while len(buf) < chunk_size + 2:
                    data = await self._recv_async()
                    if data is None:
                        line_buf = self._extract_lines(line_buf, buf[:chunk_size], on_line)
                        return
                    buf += data

                raw = buf[:chunk_size]
                buf = buf[chunk_size + 2:]
                line_buf = self._extract_lines(line_buf, raw, on_line)
        else:
            if remaining_data:
                line_buf = self._extract_lines(line_buf, remaining_data, on_line)
            while True:
                data = await self._recv_async()
                if data is None:
                    if line_buf:
                        l = line_buf.rstrip(b"\r")
                        if l:
                            on_line(l.decode('utf-8'))
                    return
                line_buf = self._extract_lines(line_buf, data, on_line)
