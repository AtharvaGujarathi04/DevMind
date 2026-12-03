# ShopDemo

A tiny shop backend (Python), web client (TypeScript/JavaScript) and inventory service (Java).

## Authentication

Users register with an email and password. Passwords are hashed with PBKDF2 and a JWT access token
is issued on login by `create_jwt` in `server/auth.py`.

## Orders

Orders are created through `OrderService.create_order`, priced with `calculate_total`, and paid with `process_payment`.
