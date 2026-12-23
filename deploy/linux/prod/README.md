# Campus production deployment (Nginx 8444 -> dual loopback Waitress)

Prepared in DATA-08-R2-NGINX-PROD. **Nothing in this directory has been applied to
the campus server.** These files are templates and gated scripts for the approved
maintenance window (P5). Do not run `--apply` without explicit approval.

## Target topology

| Component | Listen address | Notes |
| --- | --- | --- |
| Nginx | `192.168.25.252:8444` | Public campus HTTP entry (no HTTPS forced) |
| `accounting-web@8001.service` | `127.0.0.1:8001` | Waitress, 4 threads, `serve_linux` |
| `accounting-web@8002.service` | `127.0.0.1:8002` | Waitress, 4 threads, `serve_linux` |
| MySQL | `127.0.0.1:13326` | Existing shared instance |
| Kafka | `127.0.0.1:9092/9093` | Existing shared broker; consumer count unchanged |
| Legacy 8443 / 8000 | untouched | Not owned by this deployment |

Both Waitress instances share the same MySQL database, Kafka topics and the
database-backed Django session table. `ACCOUNTING_PUBLIC_ORIGIN` must stay
`http://192.168.25.252:8444`.

## Files

| File | Purpose |
| --- | --- |
| `preflight.sh` | Read-only preflight: ports, nginx, user units, legacy processes, env keys (redacted), file hashes, MySQL/Kafka read-only probes, current 8444 probe |
| `accounting-web@.service` | User unit template for `accounting-web@8001` / `@8002` (runs `platform_config.serve_linux --port %i --threads 4`) |
| `nginx-campus.conf` | `/etc/nginx/conf.d/accounting-v030.conf` drop-in (upstream 8001/8002, `proxy_next_upstream error timeout`, no `non_idempotent`) |
| `deploy-nginx-dual-waitress.sh` | Gated switch script; dry-run by default; requires `--apply --old-unit UNIT --backup-dir DIR` with a `BACKUP-VERIFIED` marker |
| `rollback-to-single-waitress.sh` | Gated rollback; restores the original single Waitress unit on 8444; dry-run by default |

## Order in the maintenance window

1. `bash preflight.sh > preflight-$(date +%Y%m%d-%H%M%S).txt` — confirm:
   - 8001/8002 are free;
   - which user unit actually owns 8444 (use it as `--old-unit`; the
     2026-12-22 13:05 UTC live check identified `accounting-web.service`,
     while `accounting-campus.service` owns the legacy 8443 listener);
   - nginx is installed (or is to be installed in the same approved window);
   - `ACCOUNTING_PUBLIC_ORIGIN` is `http://192.168.25.252:8444`;
   - the app tree matches the hashes in the P4 source snapshot;
   - legacy 8443/8000 processes are left alone.
2. Complete the P4 backup (`docs/DATA-08-R1-backup-plan.md` plus the P4 checklist
   in the deployment prep report) and write `BACKUP-VERIFIED` into the backup
   directory only after checksums verify.
3. `bash deploy-nginx-dual-waitress.sh --apply --old-unit accounting-web.service --backup-dir ~/accounting-backups/<backup>`
   The script snapshots units/env hash/nginx config, starts 8001+8002, stops only
   the 8444 owner after checking its MainPID owns 8444 and neither protected legacy
   listener (8443/8000), installs the drop-in, reloads/starts nginx, verifies
   `http://192.168.25.252:8444/login/` returns 200, and calls the rollback script
   automatically on any failure.
4. Run P6 campus acceptance.

## Rollback

```
bash rollback-to-single-waitress.sh --apply \
    --old-unit accounting-web.service \
    --nginx-conf /etc/nginx/conf.d/accounting-v030.conf \
    [--stop-nginx]
```

`--stop-nginx` is only for the case where Nginx was not active before the
deployment (the deploy script records `NGINX_WAS_ACTIVE` in its snapshot
`state.txt` and passes the flag automatically when rolling back). Code rollback
is a separate step in the P4 plan; this script restores service topology only
and never touches the legacy 8443/8000 processes.

## Backend options and health probes (2026-12-23)

`platform_config.serve_linux` keeps the existing defaults used by
`accounting-web@.service` and adds two backward-compatible options:

| Option | Default | Purpose |
| --- | --- | --- |
| `--host` | `127.0.0.1` | Bind address. Use `0.0.0.0` only inside a container; the host topology stays on loopback. |
| `--trusted-proxy` | `127.0.0.1` | Comma-separated proxy IPs or CIDR networks whose `X-Forwarded-Proto` header is trusted (for example `127.0.0.1,10.42.0.0/16`). Other proxy headers and all proxy headers from untrusted peers are stripped. |

Health endpoints (unauthenticated, no business data, no session):

| Path | Behaviour |
| --- | --- |
| `/healthz` | Liveness: always `200 ok` while the worker can serve HTTP; never touches the database. |
| `/readyz` | Readiness: runs `SELECT 1`; `200 ready` when the database answers, `503 unavailable` otherwise. |

For local verification without touching production, run
`python tools/local_nginx_proxy_smoke.py --nginx <path-to-nginx>`; it starts two
Waitress backends, a real Nginx instance mirroring `nginx-campus.conf`, and the
real `serve_linux` CLI against an unreachable MySQL port, then checks
round-robin, failover, recovery and the health endpoints.

## Safety notes

- `nginx-campus.conf` hardcodes `192.168.25.252`; the deploy script refuses to
  run if `PUBLIC_IP` does not match the `listen` line.
- `proxy_next_upstream error timeout;` deliberately omits `non_idempotent`, so
  Nginx never replays a POST/PATCH/DELETE that may already have reached a backend
  (validated in R2 scenario S12).
- Reconfirm the real 8444 owner at the approved maintenance window. The
  2026-12-22 live check identified accounting-web.service on 8444 and
  accounting-campus.service on legacy 8443. Specify the actual owner in both
  deploy and rollback; never stop the 8443/8000 legacy services.
- Automatic rollback restores the pre-switch drop-in from the deployment
  snapshot when it existed. For a manual rollback in that case, supply
  `--restore-config <deploy-snapshot>/nginx-campus.conf.before` along with the
  actual original unit and configuration path.
