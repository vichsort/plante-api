"""HTTP settings shared by the calls to the identification and health providers."""
import httpx

# httpx gives up reading after 5 s by default, and an identification or a health assessment can take
# longer; the provider has charged by then, so cutting it short loses the answer. Connecting stays
# short: an unreachable provider should fail fast (and count for its circuit breaker).
PROVIDER_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
