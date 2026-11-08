import requests
from django.conf import settings


class MpesaError(Exception):
    """Something went wrong talking to Safaricom."""


def get_access_token():
    """Trade the Consumer Key and Secret for a short-lived access token."""
    if not settings.MPESA_CONSUMER_KEY or not settings.MPESA_CONSUMER_SECRET:
        raise MpesaError(
            "MPESA_CONSUMER_KEY or MPESA_CONSUMER_SECRET is not set in .env"
        )

    url = f"{settings.MPESA_BASE_URL}/oauth/v1/generate"
    try:
        response = requests.get(
            url,
            params={"grant_type": "client_credentials"},
            auth=(settings.MPESA_CONSUMER_KEY, settings.MPESA_CONSUMER_SECRET),
            timeout=20,
        )
    except requests.RequestException as error:
        raise MpesaError(f"Could not reach Safaricom: {error}") from error

    if response.status_code != 200:
        raise MpesaError(
            f"Safaricom did not accept the keys (HTTP {response.status_code})."
        )

    data = response.json()
    return data["access_token"], int(data.get("expires_in", 3599))