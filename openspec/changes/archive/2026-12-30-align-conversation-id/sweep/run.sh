cd /x; export PYTHONPATH=/x HOME=/tmp LITELLM_LOCAL_MODEL_COST_MAP=True LITELLM_TELEMETRY=False AWS_EC2_METADATA_DISABLED=true
PY=/app/.venv/bin/python; rm -f wire.jsonl res.jsonl; $PY mk.py 2>&1 | tail -3 || exit 1
/app/.venv/bin/litellm --config /x/cfg.yaml --port 4000 --host 127.0.0.1 > proxy.log 2>&1 &
$PY drive.py; kill %1
