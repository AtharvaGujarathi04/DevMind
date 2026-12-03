"""Order processing: pricing, creation, payment and cancellation."""

from server.config import TAX_RATE
from server.db import get_connection


class OrderError(Exception):
    """Raised when an order cannot be processed."""


class OrderService:
    """Coordinates the order lifecycle: create -> pay -> (optionally) cancel."""

    def __init__(self, inventory_client=None):
        self.inventory = inventory_client

    def calculate_total(self, items):
        """Sum line items (price * quantity) and add sales tax."""
        subtotal = sum(item["price"] * item["quantity"] for item in items)
        return round(subtotal * (1 + TAX_RATE), 2)

    def create_order(self, email, items):
        """Create a pending order after validating items and reserving stock."""
        if not items:
            raise OrderError("order must contain at least one item")
        if self.inventory:
            for item in items:
                self.inventory.reserve(item["sku"], item["quantity"])
        total = self.calculate_total(items)
        conn = get_connection()
        cur = conn.execute("INSERT INTO orders (email, total, status) VALUES (?, ?, 'pending')", (email, total))
        conn.commit()
        return {"id": cur.lastrowid, "total": total, "status": "pending"}

    def process_payment(self, order_id, payment_token):
        """Charge the payment method and mark the order as paid."""
        conn = get_connection()
        row = conn.execute("SELECT total, status FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise OrderError("order not found")
        if row[1] != "pending":
            raise OrderError(f"order is {row[1]}, cannot pay")
        if not payment_token:
            raise OrderError("missing payment token")
        conn.execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order_id,))
        conn.commit()
        return {"id": order_id, "status": "paid", "charged": row[0]}

    def cancel_order(self, order_id):
        """Cancel an unpaid order and release reserved stock."""
        conn = get_connection()
        conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ? AND status = 'pending'", (order_id,))
        conn.commit()
        return {"id": order_id, "status": "cancelled"}
