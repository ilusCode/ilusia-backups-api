# Ilusia backups API

Backs up the data of the Ilusia sales manager every 10 minutes, lists the backups and restores
them, with FastAPI and MongoDB.

The Ilusia service (Node) forwards `/api/backups` and `/api/restore` here when its
`BACKUPS_API_URL` is set, and then makes no backups of its own; the «Respaldos» (backups) screen
keeps calling the same routes. This API writes the same files, in the same folder, with the same
rules as the Node service (`server/backups.mjs` and `server/database.mjs` in Ilusia), so the
backups made before can be restored here, and the ones made here can be restored there.

```mermaid
flowchart LR
  B["Browser"] --> N["Ilusia service (Node)<br/>127.0.0.1:4300"]
  N -- "/api/backups, /api/restore" --> A["Backups API (this)<br/>127.0.0.1:4320, in Kiri"]
  N -- "everything else" --> M[("MongoDB")]
  A -- "reads, and restores" --> M
  A --> F[("Backup folder")]
  A -. "MONGODB_URI, INTERNAL_API_KEY" .-> I["Infisical"]
```

## Routes

| Route               | Answer                                                                                                    |
| ------------------- | --------------------------------------------------------------------------------------------------------- |
| `GET /api/backups`  | `{folder, failed, backups: [{id, date, products, sales, customers}]}`, newest first.                      |
| `POST /api/backups` | Makes one now: `{created}`, `false` when nothing changed since the last one.                              |
| `POST /api/restore` | `{id}` → `{revision}`. Leaves the data as it was in that backup; `400` if it does not exist, `409` if the app kept saving. |
| `GET /health`       | `{status: "ok"}` when MongoDB and the folder can be used; the container's health check.                  |

Errors answer `{"error": "..."}`, like the Node service: `400`, `403` without the internal key,
`409`, and `503` when MongoDB or the folder cannot be used.

## Requests and responses

The API answers only on this computer, so these are for checking it by hand there; in normal use
the «Respaldos» screen calls the Ilusia service, which forwards these routes here. Every request
but `/health` carries the `INTERNAL_API_KEY` secret of Infisical in `X-Internal-Key`;
`<INTERNAL_API_KEY>` stands for it.

**List the backups,** newest first:

```http
GET /api/backups HTTP/1.1
Host: 127.0.0.1:4320
X-Internal-Key: <INTERNAL_API_KEY>
```

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "folder": "/data/backups",
  "failed": false,
  "backups": [
    {"id": "2026-12-21T16-40-00-000Z", "date": "2026-12-21T16:40:00.000Z", "products": 128, "sales": 2045, "customers": 310},
    {"id": "2026-12-21T16-30-00-000Z", "date": "2026-12-21T16:30:00.000Z", "products": 128, "sales": 2044, "customers": 310}
  ]
}
```

`folder` is `BACKUP_FOLDER_LABEL` when it is set, and `failed` says whether the last attempt to make
one failed.

**Back up now:**

```http
POST /api/backups HTTP/1.1
Host: 127.0.0.1:4320
X-Internal-Key: <INTERNAL_API_KEY>
Content-Length: 0
```

```http
HTTP/1.1 200 OK
Content-Type: application/json

{"created": true}
```

`{"created": false}` when nothing changed since the newest backup.

**Restore one,** by its `id`:

```http
POST /api/restore HTTP/1.1
Host: 127.0.0.1:4320
X-Internal-Key: <INTERNAL_API_KEY>
Content-Type: application/json

{"id": "2026-12-21T16-30-00-000Z"}
```

```http
HTTP/1.1 200 OK
Content-Type: application/json

{"revision": 4182}
```

`revision` is the data's new revision, after the restore.

**Health:**

```http
GET /health HTTP/1.1
Host: 127.0.0.1:4320
```

```http
HTTP/1.1 200 OK
Content-Type: application/json

{"status": "ok"}
```

**Errors:**

| Status | Body                                                     | When                                   |
| ------ | -------------------------------------------------------- | -------------------------------------- |
| `400`  | `{"error": "The backup does not exist."}`                | No backup with that `id`.              |
| `400`  | `{"error": "The request is not valid."}`                 | The body has no `id`, an `id` longer than 64 characters, or is not JSON. |
| `403`  | `{"error": "Only the Ilusia service may call this API."}` | Without `X-Internal-Key`, or with another key. |
| `409`  | `{"error": "The data changed."}`                         | The app kept saving during the restore. |
| `409`  | `{"error": "The data kept changing while it was read."}` | The app kept saving while the data was read to back it up, when backing up now or before a restore. |
| `503`  | `{"error": "The database could not be used."}`           | MongoDB did not answer.                |
| `503`  | `{"error": "The backup folder could not be used."}`      | The folder cannot be read or written.  |

## Rules

- **When:** on start and then every 10 minutes, and with «Respaldar ahora» (back up now), only if
  the revision changed since the newest backup.
- **Files:** `YYYY-MM-DDTHH-MM-SS-mmmZ.json.gz`, gzip of `{"version":1,"revision":…,"data":…}`
  written as JavaScript writes it, with each collection's documents as MongoDB has them. The
  photos go to `images/<id>.<type>`, each one once. Files are written as `.part` first and then
  renamed, readable only by their owner.
- **Which are kept:** the 20 newest, the last one of each of the 30 most recent days with backups,
  and the last one of each of the 12 most recent months. Photos no kept backup uses are deleted,
  unless a backup is damaged. The days are counted in `TIME_ZONE`.
- **Consistent copies:** it reads the `state` revision before and after reading the collections,
  and reads again if the app saved meanwhile.
- **Restoring:** backs up what is there first, puts back the missing photos with their ids, and
  saves only the documents that differ, as a single save through the `state` revision, the same
  way the Node service saves. Open tabs update because the Node service notifies them.
- **One at a time:** a backup is never made halfway through a restore.
- Only requests addressed to `localhost` or `127.0.0.1` are served (`ALLOWED_HOSTS`), and the API
  docs are off (`ENABLE_DOCS`).
- **Only the Ilusia service is answered:** every request but `/health` must carry the
  `INTERNAL_API_KEY` secret in `X-Internal-Key`, compared in constant time; any other gets `403`
  and a log line that never shows what was sent. It does not start without the key, and needs
  Ilusia 1.9.0 or later, which sends it: update Ilusia first.

## Settings

Environment variables, or Docker secrets in `/run/secrets` for the keys.

| Variable                  | Default                      | Purpose                                               |
| ------------------------- | ---------------------------- | ----------------------------------------------------- |
| `MONGODB_URI`             | (from Infisical)             | The database, if given directly.                      |
| `INTERNAL_API_KEY`        | (from Infisical)             | The key Ilusia sends, if given directly.              |
| `INFISICAL_DOMAIN`        |                              | The Infisical server where both secrets live.         |
| `INFISICAL_PROJECT_ID`    |                              | Ilusia's project, as in its `.infisical.yaml`.        |
| `INFISICAL_ENV`           | `dev`                        | The environment.                                      |
| `INFISICAL_CLIENT_ID`     |                              | Machine identity (secret).                            |
| `INFISICAL_CLIENT_SECRET` |                              | Machine identity (secret).                            |
| `BACKUP_FOLDER`           | `/data/backups`              | Where the backups are kept.                           |
| `BACKUP_FOLDER_LABEL`     | the folder                   | The folder name the backups screen shows.             |
| `AUTO_BACKUPS`            | `true`                       | Whether it backs up on its own.                       |
| `BACKUP_INTERVAL_SECONDS` | `600`                        | How often.                                            |
| `TIME_ZONE`               | the container's (UTC)        | Decides the day of each backup, for which to keep.    |
| `ALLOWED_HOSTS`           | `["localhost","127.0.0.1"]`  | Names it answers to.                                  |
| `STARTUP_RETRY_SECONDS`   | `60`                         | Wait before stopping when Infisical fails.            |
| `ENABLE_DOCS`             | `false`                      | Interactive docs at `/docs`.                          |

## Running it in Kiri, on the Mac

1. Copy `.env.example` to `.env`. Set `INFISICAL_PROJECT_ID` and `BACKUP_FOLDER`, the folder where
   Ilusia keeps its backups on this computer (its `BACKUP_FOLDER` in Infisical, or
   `ilusia_sales_manager/backups/auto`).
2. Run `./scripts/up.sh`. It reads the Infisical keys from the Keychain entries the Ilusia app
   uses (`ilusia-infisical`), passes them as compose secrets, mounts the folder in the container
   and uses this Mac's time zone, as the Ilusia service does when it runs here.
3. `docker ps` shows `ilusia-backups-api` as `(healthy)`, listening on `127.0.0.1:4320`.
4. In Ilusia, add `BACKUPS_API_URL=http://127.0.0.1:4320` to `local.env` and restart `npm start`.

## Running it on the server

Next to the Ilusia container, in `~/ilusia/backups-api`:

```sh
git clone -b main https://github.com/ilusCode/ilusia-backups-api.git ~/ilusia/backups-api
cd ~/ilusia/backups-api
printf 'INFISICAL_PROJECT_ID=...\nINFISICAL_ENV=dev\n' > .env
./scripts/up-server.sh
```

`scripts/up-server.sh` takes the keys from `~/ilusia/infisical.env`, the file of the Ilusia
container, and the backups from `~/ilusia/backups`, its folder. `compose.server.yaml` uses the
server's network and listens only on `127.0.0.1:4320`. It runs as user 1000, the same as the
Ilusia container, so each can read what the other writes. Then set
`BACKUPS_API_URL: http://127.0.0.1:4320` in Ilusia's `compose.yaml`.

The four APIs share the Compose project `apis`, so Kiri shows them as one group; this one is the
`backups` service. The start scripts ignore the other three as orphans. Never run
`compose up` or `compose down` with `--remove-orphans`: it would remove the other APIs.

## Development

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
MONGODB_URI=... INTERNAL_API_KEY=... BACKUP_FOLDER=/tmp/backups .venv/bin/uvicorn app.main:app --port 4320 --reload
```

`requirements.txt` names the packages the API uses; `requirements.lock`, which the container
installs, pins them and every package they need, with their hashes. After changing
`requirements.txt`, run `scripts/lock.sh` and commit both. CI audits the lock with `pip-audit` on
every change and every Monday.

The tests use a database in memory, a temporary folder and a fake Infisical, so they need neither
MongoDB nor keys.

## Layout

```
app/
  main.py                   app factory, startup, the backups every 10 minutes, error answers
  api/backups.py            /api/backups and /api/restore
  api/health.py             /health
  core/config.py            settings (environment and Docker secrets)
  core/infisical.py         reads MONGODB_URI and INTERNAL_API_KEY from Infisical
  core/jsonjs.py            JSON as JavaScript writes it
  services/backups.py       rules: when, which to keep, restoring
  repositories/database.py  MongoDB, with the Node service's save rules
  repositories/folder.py    the backup files
tests/
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [CHANGELOG](CHANGELOG.md). Report security problems
privately, as [SECURITY.md](SECURITY.md) explains. Everyone follows the
[Code of Conduct](CODE_OF_CONDUCT.md).

## License

[GPL-3.0](LICENSE), the same as Ilusia.
