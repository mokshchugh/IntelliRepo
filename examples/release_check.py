"""Build and exercise an isolated, disposable Compose demo on loopback."""

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import TemporaryDirectory
import time

import httpx


def check(condition, message):
    if not condition:
        raise RuntimeError(f"Release check failed: {message}")


def exercise(client, tokens):
    route = "/repositories/retry"

    def call(method, suffix, status=200, account="operator", data=None):
        headers = {"Authorization": f"Bearer {tokens[account]}"} if account else {}
        response = client.request(method, route + suffix, headers=headers, json=data)
        check(response.status_code == status, f"{method} {suffix} returned {response.status_code} for {account}")
        return response.json() if response.content else {}

    call("GET", "", 401, None)
    call("GET", "", 404, "reader")
    for _ in range(60):
        detail = call("GET", "")
        if detail["published_snapshot"]:
            break
        time.sleep(1)
    check(detail["published_snapshot"], "worker did not publish")
    call("PUT", "/grants/reader", 204, data={})
    snapshot = detail["published_snapshot"]
    query = {"revision": "v1.0", "question": "Where is should_retry implemented?", "snapshot": snapshot}
    for ref, path in (("v1.0", "client.py"), ("v1.1", "transport/client.py")):
        result = call("POST", "/search", account="reader", data={**query, "revision": ref})
        check(all(item["commit"] == detail["refs"]["refs/tags/" + ref] for item in result["evidence"]),
              "wrong revision")
        check(any(item["path"] == path for item in result["evidence"]), "missing implementation")
    comparison = {**query, "view": "comparison", "other": "v1.1"}
    packet = call("POST", "/search", account="reader", data=comparison)
    diff = next(item for item in packet["evidence"] if item["kind"] == "diff")
    opened = call("POST", "/evidence", account="reader", data={**comparison, "evidence_id": diff["id"]})
    check(opened["evidence"] == diff, "reopened a different diff")
    call("POST", "/search", 422, data={**query, "strategy": "R1"})
    call("POST", "/search", 422, data={**query, "revision": "missing"})
    call("POST", "/ask", 403, data={**query, "mode": "external"})
    saved = call("POST", "/ask", account="reader", data={**query, "mode": "local", "save": True})
    check(saved["status"] == "search_only" and saved["evidence"], "lost search fallback")
    archive = f"/saved/{saved['saved_id']}"
    call("GET", archive + "/evidence/E1", account="reader")
    report = call("GET", "/evaluation", account="reader")
    check(len(report["runs"]) == 300, "missing benchmark")
    call("DELETE", "/grants/reader", 204)
    for suffix in ("", "/evaluation", archive, archive + "/evidence/E1", archive + "/export"):
        call("GET", suffix, 404, "reader")
    call("POST", "/search", 404, "reader", query)
    call("POST", "/evidence", 404, "reader", {**comparison, "evidence_id": diff["id"]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, help="Use the offline Dockerfile target")
    args = parser.parse_args()
    project = "ircheck" + secrets.token_hex(8)
    image = project + ":check"
    tokens = {name: secrets.token_hex(32) for name in ("operator", "reader")}
    env = {**os.environ, "INTELLIREPO_DB_PASSWORD": secrets.token_hex(32),
           "INTELLIREPO_API_TOKENS": json.dumps(tokens), "INTELLIREPO_OPERATORS": "operator",
           "INTELLIREPO_BOOTSTRAP_PRINCIPAL": "operator", "INTELLIREPO_API_PORT": "0",
           "INTELLIREPO_WORKSPACE_PORT": "0"}
    with TemporaryDirectory() as root:
        override = Path(root) / "override.json"
        override.write_text(json.dumps({"services": {name: {"image": image}
                                        for name in ("api", "bootstrap", "worker", "workspace")}}))

        def compose(*args):
            return subprocess.check_output(["docker", "compose", "--env-file", os.devnull, "-p", project,
                                            "-f", "compose.yaml", "-f", str(override), *args], env=env, text=True)

        build = ["docker", "buildx", "build", "--load", "-t", image]
        if args.wheelhouse:
            build.extend(["--target", "offline", "--build-context", f"wheelhouse={args.wheelhouse.resolve()}"])
        subprocess.run([*build, "."], check=True)
        try:
            compose("up", "--no-build", "--wait", "--wait-timeout", "150")
            url = "http://" + compose("port", "api", "8000").strip()
            with httpx.Client(base_url=url, trust_env=False, timeout=15) as client:
                exercise(client, tokens)
                compose("stop", "database")
                check(client.get("/health").status_code == 503, "database outage")
            print("Passed fresh demo, source, diff, access, revocation and unavailable-dependency checks")
        finally:
            compose("down", "--volumes")
            subprocess.run(["docker", "image", "rm", image], check=True)


if __name__ == "__main__":
    main()
