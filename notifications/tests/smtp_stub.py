"""Mini serveur SMTP pour les tests : permet d'essayer le vrai moteur d'envoi (smtplib) sans réseau extérieur.

Il comprend juste ce qu'il faut du protocole (EHLO, MAIL, RCPT, DATA, RSET, QUIT), compte les connexions et
les messages reçus, et peut refuser certains destinataires (réponse 550, ou un autre code avec `codes`) comme un vrai
serveur. `slow` : destinataires dont le message est ACCEPTÉ (compté dans `messages`) mais dont la réponse « 250 » arrive
après `delay` secondes, comme un relais lent (audit MET-04).
"""

import socket
import socketserver
import threading
import time


class _Handler(socketserver.StreamRequestHandler):
    def reply(self, text):
        try:
            self.wfile.write(text.encode("ascii") + b"\r\n")
        except OSError:
            pass  # le client a abandonné (délai dépassé) : rien à faire

    def handle(self):
        server = self.server
        with server.lock:
            server.connections += 1
        self.reply("220 stub ESMTP ready")
        current = None
        while True:
            line = self.rfile.readline()
            if not line:
                return
            command = line.decode("ascii", "replace").strip()
            verb = command.split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                self.reply("250 stub")
            elif verb == "MAIL":
                current = {"from": command, "to": [], "data": b""}
                self.reply(f"{server.sender_code} Sender refused" if server.sender_code else "250 OK")
            elif verb == "RCPT":
                address = command.split("<", 1)[1].split(">", 1)[0]
                if address in server.codes:
                    self.reply(f"{server.codes[address]} <{address}>: Recipient address rejected")
                elif address in server.refused:
                    self.reply(f"550 5.1.1 <{address}>: Recipient address rejected: User unknown")
                else:
                    current["to"].append(address)
                    self.reply("250 OK")
            elif verb == "DATA":
                self.reply("354 End data with <CRLF>.<CRLF>")
                data = b""
                while True:
                    chunk = self.rfile.readline()
                    if chunk in (b".\r\n", b""):
                        break
                    data += chunk
                current["data"] = data
                with server.lock:
                    server.messages.append(current)
                if set(current["to"]) & server.slow:
                    time.sleep(server.delay)
                self.reply("250 OK message accepted")
            elif verb == "RSET":
                self.reply("250 OK")
            elif verb == "QUIT":
                self.reply("221 Bye")
                return
            else:
                self.reply("502 unknown command")


class SmtpStub(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, refused=(), codes=None, slow=(), delay=0, sender_code=""):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.lock = threading.Lock()
        self.connections = 0
        self.messages = []
        self.refused = set(refused)
        self.codes = dict(codes or {})
        self.slow = set(slow)
        self.delay = delay
        self.sender_code = sender_code  # ex. « 553 5.7.1 » : expéditeur refusé (réglage du relais faux)

    @property
    def port(self):
        return self.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc_info):
        self.shutdown()
        self.server_close()


def unused_port():
    """Un port sur lequel personne n'écoute (pour simuler un serveur de messagerie éteint)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
