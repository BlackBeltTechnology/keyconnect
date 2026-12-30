Throwaway sweep behind the table in `../design.md` (task 4.3 turns it into the release gate). `run.sh` runs inside the
LiteLLM image with `--network none` and this folder at `/x`; `defs.jsonl` is the `definition` column of the active rows of
`provider_definitions`, one JSON per line. Replace `sk-1234` by a random key (LiteLLM refuses weak ones). `an.py` prints the
comparison, `own_fields.py` the cases where a client sends its own session field.
