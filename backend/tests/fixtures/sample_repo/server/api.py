"""HTTP route handlers and centralized API error handling."""

from server import auth
from server.orders import OrderError, OrderService

orders = OrderService()


def handle_api_error(exc):
    """Convert domain exceptions to an HTTP status and JSON body."""
    if isinstance(exc, auth.AuthError):
        return 401, {"error": str(exc)}
    if isinstance(exc, OrderError):
        return 422, {"error": str(exc)}
    return 500, {"error": "internal server error"}


def register_route(request):
    """POST /register - the user registration endpoint."""
    try:
        return 201, auth.register_user(request["email"], request["password"])
    except Exception as exc:
        return handle_api_error(exc)


def login_route(request):
    """POST /login - exchange credentials for a JWT."""
    try:
        return 200, {"token": auth.login(request["email"], request["password"])}
    except Exception as exc:
        return handle_api_error(exc)


def create_order_route(request):
    """POST /orders - authenticated order creation."""
    try:
        email = auth.verify_token(request["token"])
        return 201, orders.create_order(email, request["items"])
    except Exception as exc:
        return handle_api_error(exc)
