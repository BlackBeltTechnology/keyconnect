# no-backup

Use this when the host's volumes are backed up from outside (VM snapshots, storage replication) and you do not want KeyConnect's nightly dumps. Without a backup module, `deploy.sh upgrade` refuses until you confirm with `--no-backup`, after your own backup.

```mermaid
flowchart LR
  user([Users]) --> edge[edge-caddy]
  edge --> api[keyconnect-api] & litellm[litellm] & keycloak[keycloak]
  api & litellm & keycloak --> pg[(postgres)]
```

`deploy.sh upgrade setup.toml --no-backup`
