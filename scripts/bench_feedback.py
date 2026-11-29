"""Mesure de la boucle de retour : latence de bout en bout sous charge (§8.4.2, §16.1.1).

Contre l'API qui tourne (`make api`), en HTTP réel :

1. crée `--users` comptes de test (profil déclaré minimal, matching réel : 100
   recommandations préindexées chacun) ;
2. chaque utilisateur ouvre le flux SSE puis envoie `--feedbacks` retours à la
   suite (avis ou note, motifs au hasard), **les utilisateurs en parallèle** ;
3. latence mesurée côté client : envoi du `POST /feedback` -> réception de
   l'événement SSE de ce retour (nouveau classement persisté et notifié) ;
4. délais Kafka : `outbox_events.published_at - created_at` (relais lancé pendant
   la mesure) ;
5. écrit `ai/evaluation/reports/feedback_latency.md`, puis supprime les comptes.

    make kafka-topics && make api   # puis, dans un autre terminal :
    uv run --env-file .env python -m scripts.bench_feedback --users 10 --feedbacks 25
"""

from __future__ import annotations

import argparse
import contextlib
import json
import platform
import queue
import random
import secrets
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np
from sqlalchemy import delete, func, select

from storage.database.models import Organization, OutboxEvent, User
from storage.database.session import session_scope

PREFIX = "bench-feedback-"
REPORT = Path(__file__).parents[1] / "ai/evaluation/reports/feedback_latency.md"
REASONS = ["services", "skills", "sector", "location", "budget", "other"]


def onboard(base: str) -> tuple[httpx.Client, str]:
    client = httpx.Client(base_url=base, timeout=60)
    email = f"{PREFIX}{uuid.uuid4()}@example.test"
    me = client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": secrets.token_urlsafe(16),
            "organization_name": f"{PREFIX}{uuid.uuid4()}",
        },
    ).json()
    cid = me["company_id"]
    steps = (
        ("domains", {"sectors": ["Informatique (prestations de services)", "Site internet"]}),
        ("services", {"services": [{"name": "Développement et maintenance d'applications web"}]}),
        ("locations", {"locations": [], "nationwide": True}),
    )
    for step, data in steps:
        client.patch(
            f"/api/v1/companies/{cid}/onboarding", json={"patch": {"step": step, "data": data}}
        )
    job = client.post(f"/api/v1/companies/{cid}/onboarding/complete").json()["match_job_id"]
    for _ in range(120):
        if client.get(f"/api/v1/matches/{job}").json()["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.5)
    return client, me["organization_id"]


def user_run(base: str, client: httpx.Client, n: int, seed: int, out: list, errors: list) -> None:
    rng = random.Random(seed)  # noqa: S311 — tirage de charge, pas de cryptographie
    items = client.get("/api/v1/recommendations?limit=100").json()["items"]
    events: queue.Queue = queue.Queue()
    stop = threading.Event()

    def listen() -> None:
        with httpx.stream(
            "GET",
            f"{base.rstrip('/')}/api/v1/recommendations/events",
            cookies=client.cookies,
            timeout=httpx.Timeout(10.0, read=None),  # flux long : pas de délai de lecture
        ) as stream:
            for line in stream.iter_lines():
                if stop.is_set():
                    return
                if line.startswith("data: "):
                    events.put((time.perf_counter(), json.loads(line[6:])))

    threading.Thread(target=listen, daemon=True).start()
    time.sleep(0.5)
    for _ in range(n):
        item = rng.choice(items)
        body: dict = {"recommendation_id": item["id"], "idempotency_key": uuid.uuid4().hex}
        if rng.random() < 0.5:
            body["label"] = rng.choice(["relevant", "not_relevant"])
        else:
            body["desired_score"] = rng.choice([5, 20, 35, 70, 85, 95])
        body["reason_codes"] = rng.sample(REASONS, rng.randint(0, 2))
        sent = time.perf_counter()
        r = client.post("/api/v1/feedback", json=body)
        if r.status_code != 202:
            errors.append(f"HTTP {r.status_code}: {r.text[:200]}")
            continue
        fid = r.json()["id"]
        deadline = sent + 10
        while True:
            try:
                at, payload = events.get(timeout=max(0.01, deadline - time.perf_counter()))
            except queue.Empty:
                errors.append(f"pas d'événement SSE pour {fid}")
                break
            if payload.get("feedback_id") == fid:
                out.append(
                    {
                        "e2e_ms": (at - sent) * 1000,
                        "server_ms": payload.get("latency_ms"),
                        "status": payload.get("status"),
                    }
                )
                break
    stop.set()


def pct(values, q):
    return round(float(np.percentile(values, q)), 1) if values else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--users", type=int, default=10)
    parser.add_argument("--feedbacks", type=int, default=25)
    parser.add_argument("--no-relay", action="store_true")
    args = parser.parse_args(argv)

    print(f"Préparation de {args.users} comptes (matching réel)…")
    started_setup = time.monotonic()
    clients = [onboard(args.base) for _ in range(args.users)]
    setup_s = time.monotonic() - started_setup
    orgs = [org for _, org in clients]

    relay = None
    if not args.no_relay:
        relay = subprocess.Popen(
            [sys.executable, "-m", "streaming.kafka.outbox_relay", "--interval", "0.2"],
        )
    bench_started = datetime.now(UTC)
    samples: list[dict] = []
    errors: list[str] = []
    threads = [
        threading.Thread(target=user_run, args=(args.base, c, args.feedbacks, i, samples, errors))
        for i, (c, _) in enumerate(clients)
    ]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    time.sleep(3)  # laisse le relais publier les derniers événements
    if relay is not None:
        relay.terminate()
        relay.wait(10)

    with session_scope() as s:
        rows = s.execute(
            select(OutboxEvent.topic, OutboxEvent.created_at, OutboxEvent.published_at).where(
                OutboxEvent.created_at >= bench_started,
                func.split_part(OutboxEvent.key, ":", 1).in_(orgs),
            )
        ).all()
    kafka = [(p - c).total_seconds() * 1000 for _, c, p in rows if p is not None]
    unpublished = sum(1 for _, _, p in rows if p is None)

    e2e = [x["e2e_ms"] for x in samples]
    server = [x["server_ms"] for x in samples if x["server_ms"] is not None]
    statuses: dict[str, int] = {}
    for x in samples:
        statuses[x["status"]] = statuses.get(x["status"], 0) + 1
    result = {
        "users": args.users,
        "feedbacks_per_user": args.feedbacks,
        "measured": len(samples),
        "errors": len(errors),
        "statuses": statuses,
        "e2e_ms": {
            "p50": pct(e2e, 50),
            "p95": pct(e2e, 95),
            "p99": pct(e2e, 99),
            "max": pct(e2e, 100),
        },
        "server_ms": {"p50": pct(server, 50), "p95": pct(server, 95), "p99": pct(server, 99)},
        "throughput_per_s": round(len(samples) / wall, 1),
        "kafka_publish_ms": {"p50": pct(kafka, 50), "p95": pct(kafka, 95), "p99": pct(kafka, 99)},
        "kafka_events": len(rows),
        "kafka_unpublished": unpublished,
        "setup_s": round(setup_s, 1),
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if errors:
        print("Erreurs (5 premières) :", *errors[:5], sep="\n  ")
    write_report(result, errors)

    with session_scope() as s:
        for org in orgs:
            s.execute(delete(OutboxEvent).where(OutboxEvent.key.like(f"{org}:%")))
        s.execute(delete(Organization).where(Organization.name.like(f"{PREFIX}%")))
        s.execute(delete(User).where(User.email.like(f"{PREFIX}%")))
    return 0 if result["e2e_ms"]["p95"] is not None and not errors else 1


def write_report(r: dict, errors: list[str]) -> None:
    machine = f"{platform.system()} {platform.release()}, {platform.machine()}"
    with contextlib.suppress(OSError):
        cpu = subprocess.run(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        machine += f", {cpu}" if cpu else ""
    target = (
        "atteint"
        if r["e2e_ms"]["p95"] is not None and r["e2e_ms"]["p95"] <= 2000
        else "NON atteint"
    )
    lines = [
        "# Latence de la boucle de retour (mesurée)",
        "",
        "> Généré par `python -m scripts.bench_feedback`. Ne pas éditer à la main.",
        "",
        f"Mesure du {datetime.now(UTC):%d/%m/%Y %H:%M} UTC.",
        "",
        "## Environnement",
        "",
        f"- Machine : {machine}",
        "- API : un seul processus uvicorn (`make api`), PostgreSQL 17 et Kafka "
        "dans docker compose, même machine",
        f"- {r['users']} utilisateurs simultanés, chacun avec sa propre organisation et "
        "100 recommandations préindexées (matching réel avec le modèle actif)",
        f"- {r['feedbacks_per_user']} retours par utilisateur, envoyés à la suite ; avis ou note "
        "et motifs tirés au hasard",
        "",
        "## Résultats",
        "",
        "| Mesure | p50 | p95 | p99 |",
        "|---|---|---|---|",
        f"| Bout en bout : envoi du retour -> événement SSE reçu (ms) | {r['e2e_ms']['p50']} | "
        f"{r['e2e_ms']['p95']} | {r['e2e_ms']['p99']} |",
        f"| Serveur : validation -> classement persisté (ms) | {r['server_ms']['p50']} | "
        f"{r['server_ms']['p95']} | {r['server_ms']['p99']} |",
        f"| Kafka : écriture outbox -> publication (ms) | {r['kafka_publish_ms']['p50']} | "
        f"{r['kafka_publish_ms']['p95']} | {r['kafka_publish_ms']['p99']} |",
        "",
        f"- Objectif p95 ≤ 2 000 ms de bout en bout : **{target}** (max {r['e2e_ms']['max']} ms).",
        f"- Retours mesurés : {r['measured']} ; erreurs : {r['errors']} ; "
        f"statuts : {r['statuses']}.",
        f"- Débit : {r['throughput_per_s']} retours traités par seconde.",
        f"- Événements Kafka : {r['kafka_events']} écrits, "
        f"{r['kafka_unpublished']} non publiés à la fin.",
        "",
        "Le chemin interactif n'attend ni Kafka ni Spark : la publication Kafka est "
        "asynchrone (relais de l'outbox, intervalle 0,2 s pendant la mesure).",
        "",
        "## Limites",
        "",
        "- Une seule machine, un seul processus d'API : pas de mesure multi-instances.",
        "- Les comptes et les retours sont des données de test créées pour la mesure, "
        "puis supprimées ; les avis et le modèle sont réels.",
        "",
    ]
    if errors:
        lines += ["## Erreurs observées", "", *[f"- {e}" for e in errors[:10]], ""]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(REPORT)


if __name__ == "__main__":
    sys.exit(main())
