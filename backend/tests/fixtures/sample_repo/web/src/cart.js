/** Shopping cart helpers used by the storefront. */
export function addToCart(cart, product, quantity = 1) {
  const existing = cart.find((line) => line.sku === product.sku);
  if (existing) {
    existing.quantity += quantity;
  } else {
    cart.push({ sku: product.sku, price: product.price, quantity });
  }
  return cart;
}

export const cartTotal = (cart) => cart.reduce((sum, line) => sum + line.price * line.quantity, 0);
