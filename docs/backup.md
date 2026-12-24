# Backup and restore

What has to be kept: the **database**, and the **uploaded import files** if imports may be waiting. The generated
secrets need no backup: a new installation makes new ones, and everyone signs in again.

CI does this on every push: it places an order, makes a backup, deletes every volume, restores, and checks that the
order is there and that new orders work.

## Make a backup

The files are written inside the containers and then copied out. Redirecting with `>` would damage them in Windows
PowerShell.

```
docker compose exec -T db pg_dump -U stockflow --format=custom --file=/tmp/stockflow.dump stockflow
docker compose cp db:/tmp/stockflow.dump stockflow.dump
docker compose cp api:/data/imports imports-backup
```

`pg_dump` reads one consistent moment while the application keeps working. The files are copied a moment later, so an
import uploaded in between has its file but no row: harmless.

The dump holds password hashes, email addresses and orders. Keep it as safe as the database, never in Git.

## Restore

Into an empty installation (`docker compose down --volumes` **deletes the present data**):

```
docker compose up --detach --wait db
docker compose cp stockflow.dump db:/tmp/stockflow.dump
docker compose exec -T db pg_restore -U stockflow --dbname=stockflow --exit-on-error --no-owner /tmp/stockflow.dump
docker compose up --detach --wait
```

The last command also applies any migration newer than the backup. The import files go back with
`docker compose cp imports-backup/. api:/data/imports`.

## Not covered

No schedule, no copy to another machine, no point-in-time recovery: all depend on where it runs. What was written
after the last backup is lost.
