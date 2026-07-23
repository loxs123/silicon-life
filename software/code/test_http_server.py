import socket
import json


class HttpServer:

    def __init__(self, host="0.0.0.0", port=8000):
        self.host = host
        self.port = port
        self.routes = {}

    # 注册 GET
    def get(self, path):
        def decorator(func):
            self.routes[("GET", path)] = func
            return func
        return decorator

    # 注册 POST
    def post(self, path):
        def decorator(func):
            self.routes[("POST", path)] = func
            return func
        return decorator

    def start(self):
        addr = socket.getaddrinfo(self.host, self.port)[0][-1]

        server = socket.socket()
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(addr)
        server.listen(5)

        print("HTTP Server listening:", addr)

        while True:
            client, _ = server.accept()

            try:
                self.handle(client)
            except Exception as e:
                print("Error:", e)

            client.close()

    def handle(self, client):

        data = client.recv(4096).decode()

        if not data:
            return

        header, _, body = data.partition("\r\n\r\n")

        lines = header.split("\r\n")

        method, path, _ = lines[0].split()

        headers = {}

        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip()] = v.strip()

        if body:
            try:
                body = json.loads(body)
            except:
                body = {}
        else:
            body = {}

        handler = self.routes.get((method, path))

        if handler is None:
            self.send_json(client, 404, {
                "error": "Not Found"
            })
            return

        result = handler(body)

        self.send_json(client, 200, result)

    def send_json(self, client, status, obj):

        body = json.dumps(obj)

        response = (
            "HTTP/1.1 %d OK\r\n"
            "Content-Type: application/json\r\n"
            "Content-Length: %d\r\n"
            "Connection: close\r\n"
            "\r\n"
            "%s"
        ) % (
            status,
            len(body),
            body
        )

        client.send(response.encode())

app = HttpServer(port=8000)

@app.get("/status")
def status(data):
    return {
        "status": "ok",
        "name": "Silicon Life"
    }


@app.post("/chat")
def chat(data):

    text = data.get("text", "")

    print("收到：", text)

    return {
        "reply": "你好，我收到了：" + text
    }


@app.post("/memory")
def memory(data):

    print(data)

    return {
        "success": True
    }


app.start()