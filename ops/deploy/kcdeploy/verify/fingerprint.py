"""Who answered a probe, without credentials (design D8):
- `api`: keyconnect-api marks every response with `X-KeyConnect-API` (security/headers.py);
- `litellm`: LiteLLM's own answers (its `auth_error` JSON, `x-litellm-*` headers, its UI);
- `keycloak`: Keycloak pages and JSON;
- `edge`: none of these (an answer the edge generated itself);
- `none`: no HTTP answer at all."""

from kcdeploy.verify.probe import Response


def classify(r: Response) -> str:
    if r.status == 0:
        return "none"
    if "x-keyconnect-api" in r.headers:
        return "api"
    text = r.text().lower()
    head = " ".join(f"{k}: {v}" for k, v in r.headers.items()).lower()
    if any(k.startswith("x-litellm") for k in r.headers) or '"auth_error"' in text or "litellm" in text:
        return "litellm"
    if "keycloak" in text or "keycloak" in head or '"realm"' in text:
        return "keycloak"
    return "edge"
