//! Keycloak sign-in as the public desktop client: authorization code + PKCE (S256) with `offline_access`,
//! refresh and revoke. No client secret (desktop-client "Own sign-in with Keycloak PKCE").

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::time::Duration;
use url::Url;

pub const SCOPE: &str = "openid offline_access";

#[derive(Debug, Clone, Deserialize)]
pub struct TokenResponse {
    pub access_token: String,
    pub expires_in: i64,
    pub refresh_token: Option<String>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum OidcError {
    /// `invalid_grant`: the session is gone (signed out, revoked, expired, rotated token replayed). The only
    /// answer that signs the app out (desktop-client "When the app asks to sign in again").
    Refused,
    Network(String),
}

/// Random URL-safe string (43 chars from 32 bytes).
pub fn random_token() -> String {
    let mut b = [0u8; 32];
    getrandom::getrandom(&mut b).expect("OS random");
    URL_SAFE_NO_PAD.encode(b)
}

pub struct Pkce {
    pub verifier: String,
    pub challenge: String,
}

pub fn pkce() -> Pkce {
    let verifier = random_token();
    let challenge = URL_SAFE_NO_PAD.encode(Sha256::digest(verifier.as_bytes()));
    Pkce {
        verifier,
        challenge,
    }
}

#[derive(Clone)]
pub struct Oidc {
    pub issuer: String,
    pub client_id: String,
    http: reqwest::Client,
}

impl Oidc {
    pub fn new(issuer: &str, client_id: &str) -> Self {
        Oidc {
            issuer: issuer.trim_end_matches('/').to_string(),
            client_id: client_id.to_string(),
            http: crate::api::http_client(Some(Duration::from_secs(30))),
        }
    }

    fn endpoint(&self, name: &str) -> String {
        format!("{}/protocol/openid-connect/{name}", self.issuer)
    }

    /// `fresh`: ask for a login even when the browser has a Keycloak session ("Sign in as someone else",
    /// OIDC `prompt=login`).
    pub fn authorize_url(
        &self,
        redirect_uri: &str,
        state: &str,
        challenge: &str,
        fresh: bool,
    ) -> String {
        let mut u = Url::parse(&self.endpoint("auth")).expect("issuer url");
        if fresh {
            u.query_pairs_mut().append_pair("prompt", "login");
        }
        u.query_pairs_mut()
            .append_pair("response_type", "code")
            .append_pair("client_id", &self.client_id)
            .append_pair("redirect_uri", redirect_uri)
            .append_pair("scope", SCOPE)
            .append_pair("state", state)
            .append_pair("code_challenge", challenge)
            .append_pair("code_challenge_method", "S256");
        u.into()
    }

    async fn token(&self, form: &[(&str, &str)]) -> Result<TokenResponse, OidcError> {
        let resp = self
            .http
            .post(self.endpoint("token"))
            .form(form)
            .send()
            .await
            .map_err(|e| OidcError::Network(e.to_string()))?;
        let status = resp.status().as_u16();
        if status == 200 {
            return resp
                .json()
                .await
                .map_err(|e| OidcError::Network(e.to_string()));
        }
        // Only Keycloak's own `invalid_grant` is definitive; `invalid_client`, a proxy's page or a 5xx is transient.
        let error = resp
            .json::<serde_json::Value>()
            .await
            .ok()
            .and_then(|b| b.get("error").and_then(|e| e.as_str()).map(str::to_string));
        match (status, error.as_deref()) {
            (400 | 401, Some("invalid_grant")) => Err(OidcError::Refused),
            (s, e) => Err(OidcError::Network(format!(
                "token endpoint HTTP {s}{}",
                e.map(|e| format!(" {e}")).unwrap_or_default()
            ))),
        }
    }

    pub async fn exchange(
        &self,
        code: &str,
        redirect_uri: &str,
        verifier: &str,
    ) -> Result<TokenResponse, OidcError> {
        self.token(&[
            ("grant_type", "authorization_code"),
            ("code", code),
            ("redirect_uri", redirect_uri),
            ("client_id", &self.client_id),
            ("code_verifier", verifier),
        ])
        .await
    }

    pub async fn refresh(&self, refresh_token: &str) -> Result<TokenResponse, OidcError> {
        self.token(&[
            ("grant_type", "refresh_token"),
            ("refresh_token", refresh_token),
            ("client_id", &self.client_id),
        ])
        .await
    }

    /// Revoking the offline refresh token deletes the offline session in Keycloak.
    pub async fn revoke(&self, refresh_token: &str) -> Result<(), OidcError> {
        let resp = self
            .http
            .post(self.endpoint("revoke"))
            .form(&[
                ("token", refresh_token),
                ("token_type_hint", "refresh_token"),
                ("client_id", &self.client_id),
            ])
            .send()
            .await
            .map_err(|e| OidcError::Network(e.to_string()))?;
        if resp.status().is_success() || resp.status().is_client_error() {
            Ok(())
        } else {
            Err(OidcError::Network(format!("revoke HTTP {}", resp.status())))
        }
    }
}
