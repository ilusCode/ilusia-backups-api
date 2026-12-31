# Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.1.3] - 2026-12-31

### Changed

- **The four APIs form one group in Kiri.** They share the Compose project `apis`; this one is its
  `backups` service, with its own network on the Mac. The container keeps the name
  `ilusia-backups-api`. The start scripts build the image, remove the container of the old project
  once, and start it ignoring the other APIs as orphans. Never use `--remove-orphans`: it would
  remove the others.

## [1.1.2] - 2026-12-24

### Changed

- **Dependencies:** FastAPI 0.168.4; for development, httpx2 2.18.2. `requirements.lock` is written
  again with `scripts/lock.sh`.

## [1.1.1] - 2026-12-21

### Changed

- **Dependencies updated.** FastAPI 0.168.0 → 0.168.3, Uvicorn 0.57.0 → 0.58.0 and, for
  development, Ruff 0.17.7 → 0.17.8; `requirements.lock` regenerated with `scripts/lock.sh`.
- **CI actions updated.** `actions/checkout` v5 → v7 and `actions/setup-python` v6 → v7.

## [1.1.0] - 2026-12-21

### Security

- **Only the Ilusia service is answered.** Every request but `/health` must carry the
  `INTERNAL_API_KEY` secret of Infisical in `X-Internal-Key`, which Ilusia sends from its version
  1.9.0; any other gets `403 {"error": "Only the Ilusia service may call this API."}`, so another
  program on the server cannot list, make or restore backups by calling the API directly. The key
  is compared in constant time and never logged. The API reads it from Infisical with the database
  address, in the same sign-in, or from `INTERNAL_API_KEY`, and does not start without it. Update
  Ilusia to 1.9.0 first.

### Fixed

- **Dependabot proposes updates again.** Its proposals went to `develop`, a branch this repository
  no longer has, so none arrived; they now go to `main`, and CI runs on pushes to `main` only.
  CONTRIBUTING says `main` is the only long-lived branch, as it is, and explains that
  Dependabot's pip pull requests need `scripts/lock.sh` on their branch before CI passes, since
  Dependabot does not update the lock.

## [1.0.4] - 2026-12-21

### Security

- **Every package is locked and audited.** `requirements.lock` lists every package the API needs,
  the packages they need included, at an exact version and with the hashes of their files; the
  container installs only those, and refuses a file whose hash does not match. CI looks for known
  vulnerabilities in them on every change and every Monday (`pip-audit`). After changing
  `requirements.txt`, `scripts/lock.sh` writes the lock again.

### Added

- **Requests and responses in the README.** An example of what each route receives and answers,
  errors included, so the API can be understood and checked by hand without reading the code.

- **Tests of reading and restoring the data.** They run the code that talks to MongoDB on one in
  memory: restoring a backup, finishing a restore cut off halfway, trying again when the app saves
  at the same moment, and putting back only the missing photos.

## [1.0.3] - 2026-12-14

### Changed

- **The container is called `ilusia-backups-api`.** It was `ilusia-backups-api-api-1`, the name
  Compose makes from the project and the service.

## [1.0.2] - 2026-12-14

### Added

- **Categories in the release notes.** `.github/release.yml` sorts the pull requests by label
  (breaking changes, security, added, fixed, documentation, dependencies, maintenance), and the
  contributing guide says which label each pull request gets.

## [1.0.1] - 2026-12-14

### Fixed

- **Starting without `TIME_ZONE`.** Compose passes it empty when it is not set, as on the server,
  and the API stopped on start instead of using the container's time zone.

## [1.0.0] - 2026-12-14

### Added

- `GET /api/backups`, `POST /api/backups` and `POST /api/restore`, with the same answers as the
  Ilusia service, which forwards them here when its `BACKUPS_API_URL` is set.
- Backups on start and every 10 minutes, only when the data changed, in the same files and folder
  as the Ilusia service, with the photos saved once, and the same choice of which to keep.
- Restoring as a single save through the `state` revision, backing up first and putting back the
  missing photos.
- Reads `MONGODB_URI` from Infisical, with its keys as Docker secrets.
- `GET /health` (MongoDB and the folder), trusted host names, security headers and the API docs
  off by default.
- Containers for Kiri on the Mac (`scripts/up.sh`) and for the server, next to Ilusia
  (`scripts/up-server.sh`).
- GPL-3.0 license, CI workflow, contributing guide, security policy, code of conduct, issue and
  pull request templates, and monthly dependency updates (Dependabot).

[Unreleased]: https://github.com/ilusCode/ilusia-backups-api/compare/v1.1.3...HEAD
[1.1.3]: https://github.com/ilusCode/ilusia-backups-api/compare/v1.1.2...v1.1.3
[1.1.2]: https://github.com/ilusCode/ilusia-backups-api/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/ilusCode/ilusia-backups-api/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/ilusCode/ilusia-backups-api/compare/v1.0.4...v1.1.0
[1.0.4]: https://github.com/ilusCode/ilusia-backups-api/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/ilusCode/ilusia-backups-api/releases/tag/v1.0.3
[1.0.2]: https://github.com/ilusCode/ilusia-backups-api/releases/tag/v1.0.2
[1.0.1]: https://github.com/ilusCode/ilusia-backups-api/releases/tag/v1.0.1
[1.0.0]: https://github.com/ilusCode/ilusia-backups-api/releases/tag/v1.0.0
