package shop;

import java.util.HashMap;
import java.util.Map;

/** Tracks stock levels and reserves inventory for orders. */
public class InventoryService {
    private final Map<String, Integer> stock = new HashMap<>();

    /** Add stock for a SKU. */
    public void restock(String sku, int quantity) {
        stock.merge(sku, quantity, Integer::sum);
    }

    /** Reserve inventory, throwing when there is not enough stock. */
    public void reserve(String sku, int quantity) {
        int available = stock.getOrDefault(sku, 0);
        if (available < quantity) {
            throw new IllegalStateException("insufficient stock for " + sku);
        }
        stock.put(sku, available - quantity);
    }
}
