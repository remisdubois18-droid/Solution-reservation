#!/usr/bin/env python3
"""Test de charge de Rendevo (ENF-09 : environ 100 utilisateurs simultanés).

Ce script simule de vraies familles et de vrais agents par HTTP :
  A. consultation : 100 familles parcourent les pages publiques en même temps ;
  B. ruée sur les créneaux : 100 familles réservent en même temps, dont 64 se disputent 8 créneaux ;
  C. agents : des agents connectés (double authentification) parcourent agenda et réservations
     pendant que les familles consultent (scénario mixte).

Il vérifie en plus la garantie centrale : jamais deux rendez-vous sur le même créneau, exactement un
gagnant par créneau disputé, aucune erreur serveur (5xx).

À utiliser SUR UNE RECETTE avec des données de démonstration (manage.py seed_demo), jamais en production :
il crée de vraies réservations. Chaque client simule une adresse IP différente par l'en-tête X-Forwarded-For
(le serveur doit faire confiance à l'adresse de ce poste, voir RESCO_TRUSTED_PROXIES) ; en recette, réglez
RESCO_ANTIROBOT_MAX=1000 pour ne pas mesurer le calcul de la preuve de travail côté client.

Usage :
    python loadtest/run.py --base http://127.0.0.1:8802 --slots slots.json --db resco_load
où slots.json est produit par loadtest/prepare.py (créneaux libres, adresses, mot de passe et secret de double
authentification des comptes d'agents de charge : tirés au hasard en recette, fixes en développement). Relancez
prepare.py avant CHAQUE passage : les réservations du passage précédent occupent des créneaux. Un ancien fichier qui
ne contient que la liste des créneaux reste accepté (valeurs fixes de seed_demo, développement seulement).
"""

import argparse
import base64
import concurrent.futures as cf
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
import urllib.parse
from collections import Counter, defaultdict

import requests

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

# Valeurs fixes de manage.py seed_demo (développement) : utilisées seulement si le fichier --slots ne donne pas les
# siennes (ancien format, simple liste de créneaux).
TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
DEMO_PASSWORD = "Demonstration-2026!"
AGENT_EMAILS = [f"loadagent{i:02d}@demo.invalid" for i in range(20)]


def read_slots(path):
    """(créneaux, adresses des agents, mot de passe, secret) lus dans le fichier écrit par loadtest/prepare.py."""
    with open(path) as handle:
        data = json.load(handle)
    if isinstance(data, list):  # ancien format : créneaux seulement
        return data, AGENT_EMAILS, DEMO_PASSWORD, TOTP_SECRET
    agents = data["agents"]
    return data["creneaux"], agents["emails"], agents["mot_de_passe"], agents["secret_totp"]

LOCK = threading.Lock()
SAMPLES = defaultdict(list)  # nom de requête -> [secondes]
STATUS = defaultdict(Counter)  # nom de requête -> {code HTTP: nombre}
ERRORS = []


def record(name, started, status):
    elapsed = time.perf_counter() - started
    with LOCK:
        SAMPLES[name].append(elapsed)
        STATUS[name][status] += 1


def fake_ip(n):
    return f"10.{(n >> 16) & 255}.{(n >> 8) & 255}.{n & 255}"


class Client:
    def __init__(self, base, n):
        self.base = base
        self.s = requests.Session()
        self.s.headers.update({"X-Forwarded-For": fake_ip(n + 10), "User-Agent": f"charge-{n}"})
        self.n = n

    def get(self, name, path, **kw):
        started = time.perf_counter()
        try:
            r = self.s.get(self.base + path, timeout=60, allow_redirects=kw.pop("allow_redirects", True), **kw)
        except requests.RequestException as exc:
            record(name, started, "ERR")
            ERRORS.append(f"{name}: {exc}")
            return None
        record(name, started, r.status_code)
        return r

    def post(self, name, path, data, **kw):
        started = time.perf_counter()
        try:
            r = self.s.post(self.base + path, data=data, timeout=60, allow_redirects=False, **kw)
        except requests.RequestException as exc:
            record(name, started, "ERR")
            ERRORS.append(f"{name}: {exc}")
            return None
        record(name, started, r.status_code)
        return r


def hidden(html, name):
    m = re.search(r'name="%s"[^>]*value="([^"]*)"' % re.escape(name), html) or re.search(
        r'value="([^"]*)"[^>]*name="%s"' % re.escape(name), html
    )
    return m.group(1) if m else ""


def solve(challenge):
    for number in range(challenge["maxnumber"] + 1):
        if hashlib.sha256(f"{challenge['salt']}{number}".encode()).hexdigest() == challenge["challenge"]:
            payload = {
                "algorithm": challenge["algorithm"],
                "challenge": challenge["challenge"],
                "number": number,
                "salt": challenge["salt"],
                "signature": challenge["signature"],
            }
            return base64.b64encode(json.dumps(payload).encode()).decode()
    raise ValueError("défi sans solution")


# --------------------------------------------------------------------------- scénarios


def browse(client, slots, rounds):
    for _ in range(rounds):
        client.get("GET accueil", "/")
        slot = random.choice(slots)
        client.get("GET disponibilités", f"/professeur/{slot['teacher']}/?jour={slot['day']}")
        client.get("GET formulaire", f"/professeur/{slot['teacher']}/reserver/?debut={urllib.parse.quote(slot['iso'])}")


def letters(n):
    """Numéro écrit en lettres minuscules (0 → « a », 27 → « bb ») : des noms d'élèves distincts sans chiffre."""
    text = ""
    while True:
        n, rest = divmod(n, 26)
        text = chr(ord("a") + rest) + text
        if n == 0:
            return text


def book(client, slot, n, barrier=None):
    """Une famille réserve un créneau. Renvoie 'ok', 'conflit' ou 'autre:<statut>'."""
    path = f"/professeur/{slot['teacher']}/reserver/?debut={urllib.parse.quote(slot['iso'])}"
    r = client.get("GET formulaire (réservation)", path)
    if r is None or r.status_code != 200:
        return "autre:formulaire"
    html = r.text
    ch = client.get("GET défi anti-robot", "/anti-robot/defi")
    if ch is None or ch.status_code != 200:
        return "autre:défi"
    proof = solve(ch.json())
    options = re.findall(r'<option value="([^"]+)"', html)
    instrument = options[0] if options else "Piano"
    data = {
        "csrfmiddlewaretoken": hidden(html, "csrfmiddlewaretoken"),
        "jeton": hidden(html, "jeton"),
        "debut": slot["iso"],
        "antirobot": proof,
        "site_web": "",
        # Lettres seulement : le nom de l'élève n'accepte ni chiffre ni lien (core/validators.py).
        "student_last_name": "Charge" + letters(n),
        "student_first_name": "Test",
        "email": f"charge{n}@example.invalid",
        "instrument": instrument,
        "class_name": "",
        "phone": "",
    }
    if barrier is not None:
        barrier.wait(timeout=120)  # tout le monde confirme au même instant
    r = client.post("POST réservation", path, data, headers={"Referer": client.base + path})
    if r is None:
        return "autre:réseau"
    if r.status_code == 302:
        return "ok"
    if r.status_code == 200 and re.search(r"n(?:'|&#x27;)est plus disponible", r.text):
        return "conflit"
    return f"autre:{r.status_code}"


def agent_session(base, n, email, rounds, password=DEMO_PASSWORD, totp_secret=TOTP_SECRET):
    from accounts import totp

    c = Client(base, 5000 + n)
    r = c.get("GET connexion", "/gestion/connexion")
    if r is None:
        return
    r = c.post("POST connexion", "/gestion/connexion", {"csrfmiddlewaretoken": hidden(r.text, "csrfmiddlewaretoken"), "email": email, "password": password})
    if r is None or r.status_code not in (302, 303):
        ERRORS.append(f"connexion agent {email}: {getattr(r, 'status_code', None)}")
        return
    r = c.get("GET double authentification", "/gestion/double-authentification")
    code = totp.current_code(totp_secret)
    r = c.post("POST code TOTP", "/gestion/double-authentification", {"csrfmiddlewaretoken": hidden(r.text, "csrfmiddlewaretoken"), "code": code})
    if r is None or r.status_code not in (302, 303):
        ERRORS.append(f"TOTP agent {email}: {getattr(r, 'status_code', None)}")
        return
    for _ in range(rounds):
        c.get("agent GET agenda", "/gestion/agenda")
        c.get("agent GET agenda (liste)", "/gestion/agenda?vue=liste")
        c.get("agent GET réservations", "/gestion/reservations")
        c.get("agent GET rapports", "/gestion/rapports/")


def percentile(values, p):
    values = sorted(values)
    if not values:
        return float("nan")
    k = min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))
    return values[k]


def report(title, wall):
    print(f"\n--- {title} (durée {wall:.1f} s)")
    total = 0
    bad = 0
    for name in sorted(SAMPLES):
        v = SAMPLES[name]
        total += len(v)
        codes = dict(STATUS[name])
        bad += sum(n for c, n in codes.items() if c == "ERR" or (isinstance(c, int) and c >= 500))
        print(
            f"  {name:34} n={len(v):5}  p50={percentile(v, 50) * 1000:6.0f} ms  p95={percentile(v, 95) * 1000:6.0f} ms  "
            f"p99={percentile(v, 99) * 1000:6.0f} ms  max={max(v) * 1000:6.0f} ms  codes={codes}"
        )
    print(f"  TOTAL {total} requêtes, {total / wall:.1f} requêtes/s, erreurs serveur ou réseau : {bad}")
    return bad


def reset():
    SAMPLES.clear()
    STATUS.clear()
    ERRORS.clear()


def db_rows(db, sql):
    import subprocess

    out = subprocess.run(
        ["psql", "-h", os.environ.get("PGHOST", "localhost"), "-p", os.environ.get("PGPORT", "5433"), "-U", os.environ.get("PGUSER", "postgres"), "-d", db, "-AtF", "|", "-c", sql],
        capture_output=True, text=True, check=True,
    ).stdout
    return [line.split("|") for line in out.strip().splitlines() if line]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--slots", required=True)
    ap.add_argument("--db", required=True, help="base PostgreSQL de la recette (pour vérifier les invariants)")
    ap.add_argument("--users", type=int, default=100)
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--agents", type=int, default=12, help="au plus 20 (un compte par agent)")
    args = ap.parse_args()
    slots, emails, password, totp_secret = read_slots(args.slots)
    random.seed()  # créneaux différents à chaque passage
    failures = 0

    # ---------------------------------------------------------------- A. consultation
    reset()
    clients = [Client(args.base, i) for i in range(args.users)]
    t0 = time.perf_counter()
    with cf.ThreadPoolExecutor(args.users) as pool:
        list(pool.map(lambda c: browse(c, slots, args.rounds), clients))
    failures += report(f"A. {args.users} familles consultent en même temps ({args.rounds} parcours chacune)", time.perf_counter() - t0)

    # ---------------------------------------------------------------- B. ruée sur les créneaux
    reset()
    by_teacher = defaultdict(list)
    for s in slots:
        by_teacher[s["teacher"]].append(s)
    hot = [random.choice(v) for v in by_teacher.values()]
    while len(hot) < 8:
        c = random.choice(slots)
        if c not in hot:
            hot.append(c)
    hot = hot[:8]
    pool_slots = [s for s in slots if s not in hot]
    # créneaux « solitaires » : jamais voisins d'un créneau déjà choisi (même professeur, même jour)
    solo, used_days = [], {f"{s['teacher']}:{s['day']}" for s in hot}
    for s in random.sample(pool_slots, len(pool_slots)):
        key = f"{s['teacher']}:{s['day']}:{s['iso']}"
        if len(solo) < args.users - 64 and key not in used_days:
            solo.append(s)
            used_days.add(key)
    targets = [hot[i % 8] for i in range(64)] + solo[: args.users - 64]
    targets = targets[: args.users]
    first_id = int(db_rows(args.db, "select coalesce(max(id), 0) from core_booking")[0][0])  # on ne compte que NOS rendez-vous
    barrier = threading.Barrier(len(targets))
    results = []
    clients = [Client(args.base, 1000 + i) for i in range(len(targets))]
    t0 = time.perf_counter()
    with cf.ThreadPoolExecutor(len(targets)) as pool:
        futures = [pool.submit(book, clients[i], targets[i], i, barrier) for i in range(len(targets))]
        results = [f.result() for f in futures]
    failures += report(f"B. {len(targets)} familles réservent au même instant (64 se disputent 8 créneaux)", time.perf_counter() - t0)
    outcome = Counter(results)
    print("  Issues :", dict(outcome))
    # invariants vérifiés dans la base
    rows = db_rows(args.db, f"select teacher_id, to_char(starts_at at time zone 'UTC','YYYY-MM-DD\"T\"HH24:MI'), count(*) from core_booking where id > {first_id} and student_last_name like 'Charge%' and status <> 'cancelled' group by 1,2")
    per_slot = {(r[0], r[1]): int(r[2]) for r in rows}
    overlaps = db_rows(args.db, "select count(*) from core_booking a join core_booking b on a.id < b.id and a.teacher_id = b.teacher_id and a.status <> 'cancelled' and b.status <> 'cancelled' and tstzrange(a.starts_at,a.ends_at) && tstzrange(b.starts_at,b.ends_at)")[0][0]
    multi = {k: v for k, v in per_slot.items() if v > 1}
    created = sum(per_slot.values())
    expected_ok = 8 + len(targets) - 64
    print(f"  Rendez-vous créés par ce test : {created} (attendu {expected_ok} : 1 gagnant par créneau disputé + les solitaires)")
    print(f"  Créneaux avec plus d'un rendez-vous : {len(multi)} ; chevauchements dans toute la base : {overlaps}")
    if multi or overlaps != "0":
        print("  ✗ DOUBLE RÉSERVATION DÉTECTÉE")
        failures += 1
    if outcome.get("ok", 0) != expected_ok or created != expected_ok:
        print(f"  ✗ nombre de réservations inattendu (ok={outcome.get('ok', 0)}, créés={created}, attendu={expected_ok})")
        failures += 1
    if any(k.startswith("autre") for k in outcome):
        print("  ✗ issues inattendues :", {k: v for k, v in outcome.items() if k.startswith("autre")})
        failures += 1

    # ---------------------------------------------------------------- C. mixte familles + agents
    reset()
    clients = [Client(args.base, 2000 + i) for i in range(args.users)]
    t0 = time.perf_counter()
    with cf.ThreadPoolExecutor(args.users + args.agents) as pool:
        fam = [pool.submit(browse, c, slots, args.rounds) for c in clients]
        ags = [
            pool.submit(agent_session, args.base, i, emails[i % len(emails)], args.rounds, password, totp_secret)
            for i in range(args.agents)
        ]
        for f in fam + ags:
            f.result()
    failures += report(f"C. {args.users} familles + {args.agents} agents connectés, en même temps", time.perf_counter() - t0)
    if ERRORS:
        print("  Erreurs :", Counter(ERRORS).most_common(5))

    print("\nRÉSULTAT :", "AUCUN PROBLÈME" if failures == 0 else f"{failures} PROBLÈME(S)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
