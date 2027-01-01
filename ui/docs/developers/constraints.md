---
title: Constraints
---

# Constraints

## Platform

- One user per account. There are no teams or shared access.
- No separate environments such as staging or production; create a separate deployment with another hostname instead.
- Web applications only: one HTTP port per deployment, no inbound TCP or UDP.
- One container and one replica per deployment. No worker processes, scheduled jobs or sidecars.
- No persistent disk. PostgreSQL and object storage are the only persistent stores.
- No built-in integration with Git hosts. See [CI deploys](ci-deploys.md).
- `linux/amd64` images only.

## Reference

| Area | Limit | Details |
| --- | --- | --- |
| Hostnames per deployment | 1 | [Hostnames](hostnames-and-custom-domains.md) |
| Custom domains | `CNAME` to `freepod.app`; domains themselves only with `ALIAS`, `ANAME` or `CNAME` flattening; proxied only through Cloudflare, with a `TXT` record | [Custom domains](hostnames-and-custom-domains.md#custom-domains) |
| Request body upload | 60 seconds | [Runtime contract](runtime.mdx#timeouts-and-size-limits) |
| Readiness | Accepts connections on `$PORT` | [Runtime contract](runtime.mdx#readiness) |
| Release | Passes the readiness check within 5 minutes | [Deployments and releases](deployments-and-releases.md#failed-releases) |
| Upload for a build | 200 MiB, compressed | [Builds](builds/index.md#limits) |
| Build | 1 hour, 6 vCPU, 8 GiB memory | [Builds](builds/index.md#limits) |
| Variables | 256 per deployment, 8 KiB each, 128 KiB total | [Variables and secrets](variables-and-secrets.md#rules-and-limits) |
| PostgreSQL | 1 GiB, can be raised to 10 GiB; 50 connections | [PostgreSQL](storage/postgresql.mdx) |
| Object storage | 10 GiB, can be raised to 100 GiB; 1,000,000 objects; presigned URLs up to 7 days | [Object storage](storage/object-storage.mdx) |
| Logs | 14 days | [Logs and debugging](logs-and-debugging.md) |
