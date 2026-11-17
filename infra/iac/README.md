# Staging and production infrastructure

Waiting on the pilot dependency decisions (Implementation Guide §1.1, §6.1): hosting provider and
region, managed PostgreSQL, object storage, and provider accounts.

Once chosen, this directory holds the infrastructure-as-code (e.g. OpenTofu/Terraform) for each
environment, with **separate** state, data, buckets and OAuth credentials for staging and production:

| Resource | Requirement |
| --- | --- |
| Application host | One private host running the scheduler and agent workers from the app image digest |
| Render process | Separate service from `Dockerfile.render` with its own CPU and scratch-disk limits |
| Publisher | Separate service and identity; the only holder of YouTube OAuth credentials |
| PostgreSQL | Managed, private network only, automated backups, point-in-time recovery |
| Object storage | Private bucket per environment (name contains `staging` / `production`), versioning on, public access blocked |
| Identities | Separate migration, worker, editor and publisher roles with scoped grants |
| Secrets | Provider secret manager; nothing in images, source control, notes or logs |
| Monitoring | Readiness, scheduler heartbeat, queue age, blocked jobs, render failures, disk growth |
