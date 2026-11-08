
import hmac
import json

from django.conf import settings
from django.http import Http404, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .services import apply_callback

ACK = {"ResultCode": 0, "ResultDesc": "Accepted"}


@csrf_exempt
@require_POST
def callback(request, secret):
    expected = settings.MPESA_CALLBACK_SECRET
    if not expected or not hmac.compare_digest(secret.encode(), expected.encode()):
        raise Http404  # wrong secret: pretend this address doesn't exist

    try:
        data = json.loads(request.body)
    except ValueError:
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Bad JSON"}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Bad JSON"}, status=400)

    apply_callback(data)
    return JsonResponse(ACK)