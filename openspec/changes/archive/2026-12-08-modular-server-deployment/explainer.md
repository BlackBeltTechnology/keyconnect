# Explainer: proxy, Caddy and the modular server

A short learning note for change `modular-server-deployment`. Sections 1–2 show the stack as it is today. Sections 3–6 show the proposed design, not shipped yet.

## 1. What a reverse proxy is

The proxy is the front door. Every request from the internet hits it first, and it decides where the request goes or whether it is refused.

```mermaid
flowchart LR
    U["Users<br/>(internet)"] -->|HTTPS| P["Reverse proxy<br/>TLS · routing · guarding"]
    P -->|HTTP, internal| A["App services"]
    P -.->|refused| X["404 / 400"]
```

- **TLS**: holds the certificates (the padlock).
- **Routing**: picks the internal service from the URL.
- **Guarding**: blocks requests that must never get in.

**Caddy** is one such proxy; Traefik, nginx and cloud load balancers are others. Its config file is the **Caddyfile**.

## 2. Today: Caddy owns the host

```mermaid
flowchart TB
    I(("Internet")) -->|"ports 80/443 (fixed)"| C["Caddy<br/>own ACME certs"]

    subgraph main["kc.example.com"]
        API["keyconnect-api"]
        LL["LiteLLM<br/>3 POST paths only"]
        KC["Keycloak /auth"]
    end
    subgraph admin["admin hosts"]
        LUI["gateway.* → LiteLLM admin UI"]
        KUI["kcadmin.* → Keycloak admin"]
    end

    C --> API
    C --> LL
    C --> KC
    C -->|"forward_auth first"| LUI
    C -->|"forward_auth first"| KUI

    API --> PG[("Postgres<br/>bundled")]
    LL --> PG
    KC --> PG
    LL --> R1[("redis<br/>bundled")]
    LL --> R2[("redis-kc<br/>bundled")]
    API --> R2
```

Caddy is also the security guard:

```mermaid
mindmap
  root((Edge rules))
    LiteLLM gate
      only 3 chat endpoints
      admin API invisible
    Admin hosts
      forward_auth
      fail closed
    /internal/* → 404
    Path cleaning
      double slash
      dot segments
      %2F
    Body caps
      32 MB / 1 MB
    Client IP
      no spoofing
    Log redaction
      no keys or tokens
    TLS
```

### The problem

```mermaid
flowchart LR
    I(("Internet")) --> T["Company Traefik<br/>already on :443"]
    K["KeyConnect Caddy<br/>also wants :443"] -.-x|"port taken<br/>install fails"| T
```

## 3. Proposed: rules separate from the proxy

Two changes: every piece is a **setting**, and the security rules become a **contract** that any proxy can implement.

```mermaid
flowchart TB
    S["Settings (.env)<br/>proxy · TLS · ports · network<br/>hosts · postgres · redis · keycloak<br/>trusted proxies"]
    S --> IN["install.sh<br/>picks compose pieces<br/>checks ports and settings"]
    IN --> ST["Running stack"]
```

```mermaid
flowchart TB
    CT["Edge route contract<br/>(the 8 rules, written once)"]
    B["Bundled Caddy<br/>(default)"] -->|implements| CT
    O["Their Caddy +<br/>import keyconnect.caddy"] -->|implements| CT
    T["Their Traefik<br/>(shipped example)"] -->|implements| CT
    TS["Conformance tests<br/>(any base URL)"] -.->|prove| B
    TS -.->|prove| O
    TS -.->|prove| T
```

Any proxy is acceptable if it passes the tests.

## 4. Three ways to deploy

### A. Empty server (default, same as today)

```mermaid
flowchart LR
    I(("Internet")) -->|":443"| C["KeyConnect Caddy<br/>own certs · rules"] --> S["Services"]
```

### B. Company proxy in front of ours

```mermaid
flowchart LR
    I(("Internet")) -->|":443"| T["Company Traefik / Caddy<br/>their certs"]
    T -->|"shared Docker network<br/>plain HTTP"| C["KeyConnect Caddy<br/>no host ports · TLS off · rules ON"]
    C --> S["Services"]
```

Settings to change: join the edge network, set TLS to `off`, and add their proxy's IP range to trusted proxies.

### C. Company proxy replaces ours

```mermaid
flowchart LR
    I(("Internet")) -->|":443"| O["Company Caddy<br/>+ import keyconnect.caddy<br/>+ required global lines"]
    O --> S["Services"]
    TS["Conformance tests"] -.->|must pass| O
```

Their Caddy must also add the global lines (error-log redaction, `trusted_proxies`) and meet the minimum Caddy version.

## 5. Choosing per setting

```mermaid
flowchart TD
    Q1{"Something already<br/>on :80/:443?"}
    Q1 -->|no| A["A: bundled Caddy at the edge"]
    Q1 -->|yes| Q2{"Want KeyConnect rules<br/>inside your proxy?"}
    Q2 -->|"no, keep it simple"| B["B: your proxy → our Caddy"]
    Q2 -->|yes| C["C: your proxy + contract<br/>run conformance tests"]
```

## 6. Same idea for every component

```mermaid
flowchart LR
    subgraph each["Each component, decided separately"]
        P["Postgres"] --> P1["bundled"] & P2["postgres://db.company…"]
        R["Redis ×2"] --> R1["bundled"] & R2["redis://cache.company…"]
        K["Keycloak"] --> K1["bundled"] & K2["https://sso.company…<br/>+ plugin & theme"]
        E["Edge proxy"] --> E1["bundled Caddy"] & E2["your proxy"]
    end
```

If a component's setting points to an external instance, the bundled container is not started. Defaults reproduce today's stack.

## Five things to remember

1. A proxy is the front door: TLS, routing, guarding.
2. Caddy is one proxy. In KeyConnect it also enforces the security rules.
3. The rules matter more than the proxy. Without them, LiteLLM's admin API is exposed.
4. In the new design every piece is a setting with today's behaviour as the default. There is no global mode.
5. The conformance tests are the safety net: any proxy that passes them is valid.
