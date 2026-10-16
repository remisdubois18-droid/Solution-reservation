"""Lance le faux fournisseur OpenID Connect des tests pour le test navigateur e2e/oidc.cjs (jamais en production).

Usage (depuis la racine du dépôt) : .venv/bin/python e2e/faux_fournisseur_oidc.py [port]
Le fournisseur écoute sur https://localhost:<port> (8802 par défaut), avec le certificat de l'autorité de test
(accounts/tests/oidc_data/ca.pem). Il imite un fournisseur générique (identifiant épinglé = empreinte du « sub ») :
le serveur Django ne doit jamais contacter le vrai login.microsoftonline.com pendant un test.
Il s'arrête avec Ctrl-C.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from accounts.tests import oidc_provider  # noqa: E402


class FixedPortProvider(oidc_provider.FakeProvider):
    def __init__(self, port):
        super().__init__(host="localhost", tenant_id="")
        self.wanted_port = port

    def start(self):
        from http.server import ThreadingHTTPServer

        original = ThreadingHTTPServer.__init__

        def bind_fixed(server, address, handler):
            original(server, ("127.0.0.1", self.wanted_port), handler)

        ThreadingHTTPServer.__init__ = bind_fixed
        try:
            return super().start()
        finally:
            ThreadingHTTPServer.__init__ = original


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8802
    provider = FixedPortProvider(port).start()
    sys.stdout.write(f"Faux fournisseur : {provider.issuer} (sub de l'agent : {provider.sub})\n")
    sys.stdout.flush()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        provider.stop()
