import base64

import requests
from django.conf import settings
from django.utils import timezone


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


def _post(path, payload, token):
    url = f"{settings.MPESA_BASE_URL}{path}"
    try:
        response = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
    except requests.RequestException as error:
        raise MpesaError(f"Could not reach Safaricom: {error}") from error

    try:
        data = response.json()
    except ValueError:
        data = {}

    if response.status_code != 200:
        message = (
            data.get("errorMessage")
            or data.get("ResponseDescription")
            or f"HTTP {response.status_code}"
        )
        raise MpesaError(f"Safaricom rejected the request: {message}")
    return data


def stk_push(*, phone, amount, reference, description, callback_url):
    """Ask Safaricom to show a payment prompt on the customer's phone."""
    if not settings.MPESA_SHORTCODE or not settings.MPESA_PASSKEY:
        raise MpesaError("MPESA_SHORTCODE or MPESA_PASSKEY is not set in .env")

    token, _ = get_access_token()

    timestamp = timezone.localtime().strftime("%Y%m%d%H%M%S")
    raw_password = f"{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{timestamp}"
    password = base64.b64encode(raw_password.encode()).decode()

    payload = {
        "BusinessShortCode": settings.MPESA_SHORTCODE,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": settings.MPESA_TRANSACTION_TYPE,
        "Amount": int(amount),
        "PartyA": phone,
        "PartyB": settings.MPESA_PARTY_B,
        "PhoneNumber": phone,
        "CallBackURL": callback_url,
        "AccountReference": reference,
        "TransactionDesc": description,
    }
    return _post("/mpesa/stkpush/v1/processrequest", payload, token)