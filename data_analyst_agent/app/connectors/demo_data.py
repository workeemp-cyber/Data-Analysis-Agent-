"""
Deterministic, realistic Demo E-Commerce SQLite database generator.

Tables:
- customers
- products
- orders
- order_items
- payments

All records are synthetic DEMO DATA designed to demonstrate joins,
aggregations, monthly trends, active/churned customer queries,
category comparisons, anomaly detection, and forecasting.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from app.utils.logging import get_logger

logger = get_logger(__name__)

# Rich semantic metadata used by schema discovery and ChromaDB RAG
DEMO_TABLE_DESCRIPTIONS: dict[str, str] = {
    "customers": "Customer master table containing demographics, acquisition channel, segment, and signup date (DEMO DATA).",
    "products": "Product catalog with categories, subcategories, unit cost, selling price, and current inventory (DEMO DATA).",
    "orders": "Customer orders header table with order date, fulfillment status, discounts, shipping cost, and total amount (DEMO DATA).",
    "order_items": "Order line items mapping orders to products with quantities, unit prices, discounts, and line totals (DEMO DATA).",
    "payments": "Payment transactions for orders including payment method, status, amount, and payment timestamp (DEMO DATA).",
}

DEMO_COLUMN_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "customers": {
        "customer_id": "Unique integer identifier for each customer.",
        "full_name": "Customer full name.",
        "email": "Customer email address.",
        "segment": "Business segment: Enterprise, SMB, or Consumer.",
        "city": "Customer city.",
        "country": "Customer country.",
        "acquisition_channel": "Marketing channel (Organic, Paid Search, Referral, Partner, Direct).",
        "signup_date": "ISO date (YYYY-MM-DD) when the customer registered.",
    },
    "products": {
        "product_id": "Unique integer identifier for each product.",
        "sku": "Stock keeping unit code.",
        "product_name": "Human-readable product title.",
        "category": "Top-level product category (Electronics, Cloud & Software, Office Furniture, Accessories, Stationery).",
        "subcategory": "Secondary product classification.",
        "cost_price": "Unit wholesale/production cost in USD.",
        "unit_price": "Catalog selling price per unit in USD.",
        "stock_qty": "Available inventory units.",
    },
    "orders": {
        "order_id": "Unique integer identifier for each order.",
        "customer_id": "Foreign key referencing customers.customer_id.",
        "order_date": "ISO date (YYYY-MM-DD) when the order was placed.",
        "status": "Order lifecycle status: completed, shipped, pending, cancelled, or refunded.",
        "discount_amount": "Total discount applied to the order in USD.",
        "shipping_cost": "Shipping fee charged in USD.",
        "total_amount": "Final order revenue total in USD (subtotal - discount + shipping).",
        "sales_region": "Sales region (North America, India, Europe, APAC).",
    },
    "order_items": {
        "order_item_id": "Unique line-item primary key.",
        "order_id": "Foreign key referencing orders.order_id.",
        "product_id": "Foreign key referencing products.product_id.",
        "quantity": "Units purchased on this line.",
        "unit_price": "Unit price at time of purchase in USD.",
        "discount_pct": "Line-level discount percentage (0 to 25).",
        "line_total": "Net line revenue: quantity * unit_price * (1 - discount_pct / 100).",
    },
    "payments": {
        "payment_id": "Unique payment transaction identifier.",
        "order_id": "Foreign key referencing orders.order_id.",
        "payment_method": "Payment rail: Credit Card, UPI, Bank Transfer, Debit Card, Corporate Invoice.",
        "payment_status": "Payment status: completed, pending, failed, or refunded.",
        "amount": "Payment amount in USD.",
        "payment_date": "ISO date (YYYY-MM-DD) when payment was processed.",
    },
}


def _create_demo_tables(cur: sqlite3.Cursor) -> None:
    """Create the five normalized e-commerce tables and lookup indexes."""
    cur.executescript(
        """
        PRAGMA foreign_keys = ON;

        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            segment TEXT NOT NULL,
            city TEXT NOT NULL,
            country TEXT NOT NULL,
            acquisition_channel TEXT NOT NULL,
            signup_date TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL UNIQUE,
            product_name TEXT NOT NULL,
            category TEXT NOT NULL,
            subcategory TEXT NOT NULL,
            cost_price REAL NOT NULL,
            unit_price REAL NOT NULL,
            stock_qty INTEGER NOT NULL
        );

        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL,
            discount_amount REAL NOT NULL,
            shipping_cost REAL NOT NULL,
            total_amount REAL NOT NULL,
            sales_region TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
        );

        CREATE TABLE order_items (
            order_item_id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            discount_pct REAL NOT NULL,
            line_total REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(order_id),
            FOREIGN KEY (product_id) REFERENCES products(product_id)
        );

        CREATE TABLE payments (
            payment_id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL,
            payment_method TEXT NOT NULL,
            payment_status TEXT NOT NULL,
            amount REAL NOT NULL,
            payment_date TEXT NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(order_id)
        );

        CREATE INDEX idx_orders_date ON orders(order_date);
        CREATE INDEX idx_orders_customer ON orders(customer_id);
        CREATE INDEX idx_order_items_order ON order_items(order_id);
        CREATE INDEX idx_order_items_product ON order_items(product_id);
        CREATE INDEX idx_payments_order ON payments(order_id);
        """
    )


def _seed_customers(
    cur: sqlite3.Cursor,
    rng: random.Random,
    start_date: date,
) -> tuple[dict[int, str], dict[int, str]]:
    """Populate 120 synthetic customers and return region/segment lookup maps."""
    first_names = [
        "Aarav", "Priya", "Rohan", "Ananya", "Vikram", "Neha", "Kabir", "Ishita",
        "Liam", "Emma", "Noah", "Olivia", "Sophia", "Ethan", "Maya", "Arjun",
        "Meera", "Siddharth", "Chloe", "Lucas", "Diya", "Karan", "Aria", "Dev",
    ]
    last_names = [
        "Sharma", "Patel", "Mehta", "Verma", "Nair", "Iyer", "Kapoor", "Rao",
        "Smith", "Johnson", "Williams", "Brown", "Taylor", "Miller", "Wilson", "Das",
    ]
    cities = [
        ("Mumbai", "India", "India"),
        ("Bengaluru", "India", "India"),
        ("Pune", "India", "India"),
        ("Hyderabad", "India", "India"),
        ("New Delhi", "India", "India"),
        ("New York", "USA", "North America"),
        ("Austin", "USA", "North America"),
        ("San Francisco", "USA", "North America"),
        ("London", "UK", "Europe"),
        ("Berlin", "Germany", "Europe"),
        ("Singapore", "Singapore", "APAC"),
    ]
    segments = ["Enterprise", "SMB", "Consumer"]
    segment_weights = [0.22, 0.38, 0.40]
    channels = ["Organic", "Paid Search", "Referral", "Partner", "Direct"]

    customer_rows = []
    customer_regions: dict[int, str] = {}
    customer_segments: dict[int, str] = {}
    for cid in range(1, 121):
        fname = rng.choice(first_names)
        lname = rng.choice(last_names)
        full_name = f"{fname} {lname}"
        email = f"{fname.lower()}.{lname.lower()}.{cid}@demo-corp.example"
        segment = rng.choices(segments, weights=segment_weights, k=1)[0]
        city, country, region = rng.choice(cities)
        channel = rng.choice(channels)
        signup = (start_date + timedelta(days=rng.randint(0, 420))).isoformat()
        customer_rows.append((cid, full_name, email, segment, city, country, channel, signup))
        customer_regions[cid] = region
        customer_segments[cid] = segment

    cur.executemany(
        """
        INSERT INTO customers (
            customer_id, full_name, email, segment, city, country, acquisition_channel, signup_date
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        customer_rows,
    )
    return customer_regions, customer_segments


def _seed_products(cur: sqlite3.Cursor) -> dict[int, float]:
    """Populate the 24-item product catalog and return a product_id -> unit_price map."""
    catalog = [
        ("ELEC-101", "ProBook Ultra 15 Laptop", "Electronics", "Laptops", 780.0, 1199.0, 48),
        ("ELEC-102", "WorkStation Dock 4K", "Electronics", "Peripherals", 110.0, 219.0, 120),
        ("ELEC-103", "UltraWide 34 Monitor", "Electronics", "Monitors", 320.0, 549.0, 65),
        ("ELEC-104", "NoiseCancel Studio Headset", "Electronics", "Audio", 95.0, 189.0, 150),
        ("ELEC-105", "4K Conference Webcam", "Electronics", "Video", 65.0, 139.0, 110),
        ("ELEC-106", "Thunderbolt NVMe SSD 2TB", "Electronics", "Storage", 125.0, 229.0, 95),
        ("SOFT-201", "DataPulse BI Suite (Annual)", "Cloud & Software", "Analytics", 80.0, 480.0, 999),
        ("SOFT-202", "CloudVault Backup Pro", "Cloud & Software", "Security", 35.0, 180.0, 999),
        ("SOFT-203", "TeamFlow Project Seat", "Cloud & Software", "Productivity", 20.0, 120.0, 999),
        ("SOFT-204", "AI Copilot Enterprise License", "Cloud & Software", "AI Tools", 110.0, 650.0, 999),
        ("SOFT-205", "SecureSSO Identity Pack", "Cloud & Software", "Security", 55.0, 290.0, 999),
        ("FURN-301", "ErgoFlex Mesh Chair", "Office Furniture", "Seating", 190.0, 399.0, 42),
        ("FURN-302", "Apex Standing Desk 60in", "Office Furniture", "Desks", 260.0, 549.0, 34),
        ("FURN-303", "Dual Monitor Arm Pro", "Office Furniture", "Mounts", 52.0, 129.0, 88),
        ("FURN-304", "Acoustic Desk Partition", "Office Furniture", "Accessories", 45.0, 109.0, 74),
        ("ACCS-401", "Mechanical Tactile Keyboard", "Accessories", "Input", 48.0, 119.0, 175),
        ("ACCS-402", "Precision Wireless Mouse", "Accessories", "Input", 28.0, 79.0, 210),
        ("ACCS-403", "Aluminum Laptop Riser", "Accessories", "Stands", 18.0, 49.0, 190),
        ("ACCS-404", "GaN 100W Multi-Port Charger", "Accessories", "Power", 25.0, 69.0, 230),
        ("ACCS-405", "Travel Tech Organizer", "Accessories", "Bags", 16.0, 44.0, 160),
        ("STAT-501", "Executive Hardcover Notebook", "Stationery", "Paper", 5.0, 19.0, 500),
        ("STAT-502", "Magnetic Whiteboard 48x36", "Stationery", "Boards", 40.0, 99.0, 60),
        ("STAT-503", "Archival Gel Pen Set (12pk)", "Stationery", "Writing", 4.0, 16.0, 420),
        ("STAT-504", "Modular Desk Organizer Tray", "Stationery", "Organization", 11.0, 32.0, 240),
    ]
    product_rows = [
        (idx, sku, name, cat, subcat, cost, price, stock)
        for idx, (sku, name, cat, subcat, cost, price, stock) in enumerate(catalog, start=1)
    ]
    cur.executemany(
        """
        INSERT INTO products (
            product_id, sku, product_name, category, subcategory, cost_price, unit_price, stock_qty
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        product_rows,
    )
    return {row[0]: row[6] for row in product_rows}


def _seed_orders_and_payments(
    cur: sqlite3.Cursor,
    rng: random.Random,
    start_date: date,
    end_date: date,
    customer_regions: dict[int, str],
    customer_segments: dict[int, str],
    product_prices: dict[int, float],
) -> tuple[int, int]:
    """Generate 560 orders, line items, and payments with realistic churn & anomaly signals."""
    recent_cutoff = end_date - timedelta(days=90)
    churned_cids = set(range(1, 26))  # Kept inactive in last 90 days for churn queries
    active_cids = list(range(26, 121))

    statuses = ["completed", "shipped", "pending", "cancelled", "refunded"]
    status_weights = [0.76, 0.10, 0.04, 0.06, 0.04]
    payment_methods = ["Credit Card", "UPI", "Bank Transfer", "Debit Card", "Corporate Invoice"]
    payment_weights = [0.38, 0.24, 0.16, 0.12, 0.10]

    order_rows = []
    order_item_rows = []
    payment_rows = []
    item_id = 1

    for oid in range(1, 561):
        if oid <= 95:
            cid = rng.choice(list(churned_cids))
            max_days = (recent_cutoff - timedelta(days=5) - start_date).days
            order_dt = start_date + timedelta(days=rng.randint(15, max(20, max_days)))
        else:
            cid = rng.choice(active_cids)
            day_span = (end_date - start_date).days
            bias = int((rng.random() ** 0.72) * day_span)
            order_dt = start_date + timedelta(days=bias)

        # Guarantee current-month activity for "this month" queries
        if oid > 530:
            order_dt = date(2026, 11, rng.randint(1, 25))

        status = rng.choices(statuses, weights=status_weights, k=1)[0]
        # Two high-value enterprise orders act as real statistical anomalies
        is_anomaly = oid in (412, 518)
        if is_anomaly:
            status = "completed"
            cid = rng.choice([c for c in active_cids if customer_segments[c] == "Enterprise"] or active_cids)

        num_items = 3 if is_anomaly else rng.choices([1, 2, 3, 4], weights=[0.42, 0.33, 0.17, 0.08], k=1)[0]
        chosen_pids = rng.sample(list(product_prices.keys()), k=num_items)

        subtotal = 0.0
        discount_total = 0.0
        for pid in chosen_pids:
            base_price = product_prices[pid]
            if is_anomaly:
                qty = rng.randint(10, 16)
            elif customer_segments[cid] == "Enterprise":
                qty = rng.randint(1, 5)
            else:
                qty = rng.randint(1, 3)

            disc_pct = rng.choice([0.0, 0.0, 5.0, 10.0, 15.0])
            gross_line = qty * base_price
            disc_amt = round(gross_line * (disc_pct / 100.0), 2)
            line_total = round(gross_line - disc_amt, 2)

            order_item_rows.append((item_id, oid, pid, qty, base_price, disc_pct, line_total))
            item_id += 1
            subtotal += gross_line
            discount_total += disc_amt

        shipping = 0.0 if subtotal >= 500 else round(rng.choice([9.99, 14.99, 19.99]), 2)
        total_amount = round(subtotal - discount_total + shipping, 2)
        order_rows.append(
            (oid, cid, order_dt.isoformat(), status, round(discount_total, 2), shipping, total_amount, customer_regions[cid])
        )

        pmethod = rng.choices(payment_methods, weights=payment_weights, k=1)[0]
        if status in ("completed", "shipped"):
            pstatus = "completed"
        elif status == "pending":
            pstatus = rng.choice(["pending", "completed"])
        elif status == "refunded":
            pstatus = "refunded"
        else:
            pstatus = rng.choice(["failed", "refunded"])

        pay_dt = min(end_date, order_dt + timedelta(days=rng.randint(0, 2)))
        payment_rows.append((oid, oid, pmethod, pstatus, total_amount, pay_dt.isoformat()))

    cur.executemany(
        """
        INSERT INTO orders (
            order_id, customer_id, order_date, status, discount_amount, shipping_cost, total_amount, sales_region
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        order_rows,
    )
    cur.executemany(
        """
        INSERT INTO order_items (
            order_item_id, order_id, product_id, quantity, unit_price, discount_pct, line_total
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        order_item_rows,
    )
    cur.executemany(
        """
        INSERT INTO payments (
            payment_id, order_id, payment_method, payment_status, amount, payment_date
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        payment_rows,
    )
    return len(order_rows), len(order_item_rows)


def ensure_demo_database(db_path: Path, force_rebuild: bool = False) -> Path:
    """Create and populate the demo SQLite database if it does not yet exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists() and not force_rebuild:
        return db_path

    if db_path.exists() and force_rebuild:
        db_path.unlink()

    rng = random.Random(42)
    end_date = date(2026, 11, 25)
    start_date = end_date - timedelta(days=540)

    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        _create_demo_tables(cur)
        customer_regions, customer_segments = _seed_customers(cur, rng, start_date)
        product_prices = _seed_products(cur)
        n_orders, n_items = _seed_orders_and_payments(
            cur, rng, start_date, end_date, customer_regions, customer_segments, product_prices
        )
        conn.commit()
    finally:
        conn.close()

    logger.info("Seeded DEMO e-commerce database at %s (%d orders, %d items)", db_path, n_orders, n_items)
    return db_path
