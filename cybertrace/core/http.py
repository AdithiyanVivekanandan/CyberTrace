import httpx


def create_http_client() -> httpx.AsyncClient:
    """Ignores proxy variables and redirects, so data goes only to the configured address."""
    return httpx.AsyncClient(trust_env=False, follow_redirects=False)
