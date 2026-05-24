CREATE TABLE IF NOT EXISTS customers (
    customer_id BIGINT PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT,
    city TEXT,
    tier TEXT,
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS sellers (
    seller_id BIGINT PRIMARY KEY,
    seller_name TEXT NOT NULL,
    region TEXT,
    rating NUMERIC(3,2)
);

CREATE TABLE IF NOT EXISTS categories (
    category_id BIGINT PRIMARY KEY,
    category_name TEXT NOT NULL,
    parent_category TEXT
);

CREATE TABLE IF NOT EXISTS products (
    product_id BIGINT PRIMARY KEY,
    category_id BIGINT REFERENCES categories(category_id),
    product_name TEXT NOT NULL,
    brand TEXT,
    unit_price NUMERIC(12,2) NOT NULL,
    cost_price NUMERIC(12,2) NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS channels (
    channel_id BIGINT PRIMARY KEY,
    channel_name TEXT NOT NULL,
    device_type TEXT
);

CREATE TABLE IF NOT EXISTS orders (
    order_id BIGINT PRIMARY KEY,
    customer_id BIGINT REFERENCES customers(customer_id),
    seller_id BIGINT REFERENCES sellers(seller_id),
    channel_id BIGINT REFERENCES channels(channel_id),
    order_status TEXT,
    payment_method TEXT,
    order_ts TIMESTAMP NOT NULL,
    shipped_ts TIMESTAMP,
    delivered_ts TIMESTAMP
);

CREATE TABLE IF NOT EXISTS order_items (
    order_item_id BIGINT PRIMARY KEY,
    order_id BIGINT REFERENCES orders(order_id),
    product_id BIGINT REFERENCES products(product_id),
    qty INTEGER NOT NULL,
    gross_amount NUMERIC(14,2) NOT NULL,
    discount_amount NUMERIC(14,2) NOT NULL,
    tax_amount NUMERIC(14,2) NOT NULL,
    net_amount NUMERIC(14,2) NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_snapshots (
    snapshot_id BIGINT PRIMARY KEY,
    product_id BIGINT REFERENCES products(product_id),
    warehouse_code TEXT,
    on_hand_qty INTEGER,
    reserved_qty INTEGER,
    snapshot_date DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS shipments (
    shipment_id BIGINT PRIMARY KEY,
    order_id BIGINT REFERENCES orders(order_id),
    carrier TEXT,
    shipping_fee NUMERIC(12,2),
    distance_km NUMERIC(8,2),
    shipped_ts TIMESTAMP,
    delivered_ts TIMESTAMP,
    delivery_status TEXT
);

CREATE TABLE IF NOT EXISTS returns (
    return_id BIGINT PRIMARY KEY,
    order_item_id BIGINT REFERENCES order_items(order_item_id),
    reason TEXT,
    return_status TEXT,
    refund_amount NUMERIC(14,2),
    requested_ts TIMESTAMP,
    resolved_ts TIMESTAMP
);

INSERT INTO categories (category_id, category_name, parent_category)
SELECT i, 'Category-' || i, CASE WHEN i % 3 = 0 THEN 'Premium' ELSE 'General' END
FROM generate_series(1, 100) AS s(i)
ON CONFLICT (category_id) DO NOTHING;

INSERT INTO channels (channel_id, channel_name, device_type)
VALUES
  (1, 'Web', 'desktop'),
  (2, 'Mobile App', 'mobile'),
  (3, 'Marketplace', 'mixed'),
  (4, 'Social Commerce', 'mobile')
ON CONFLICT (channel_id) DO NOTHING;

INSERT INTO sellers (seller_id, seller_name, region, rating)
SELECT i, 'Seller-' || i,
       (ARRAY['North','South','Central'])[1 + (i % 3)],
       ROUND((3.5 + random() * 1.5)::numeric, 2)
FROM generate_series(1, 500) AS s(i)
ON CONFLICT (seller_id) DO NOTHING;

INSERT INTO customers (customer_id, full_name, email, city, tier, created_at)
SELECT i,
       'Customer-' || i,
       'customer' || i || '@kurd.local',
       (ARRAY['Hanoi','HCMC','Danang','CanTho','Haiphong'])[1 + (i % 5)],
       (ARRAY['standard','premium','vip'])[1 + (i % 3)],
       NOW() - ((i % 730) || ' days')::interval
FROM generate_series(1, 100000) AS s(i)
ON CONFLICT (customer_id) DO NOTHING;

INSERT INTO products (product_id, category_id, product_name, brand, unit_price, cost_price, active)
SELECT i,
       1 + (i % 100),
       'Product-' || i,
       (ARRAY['Kurd','Nova','Prime','Orbit','Sigma'])[1 + (i % 5)],
       ROUND((50 + random() * 5000)::numeric, 2),
       ROUND((30 + random() * 3200)::numeric, 2),
       TRUE
FROM generate_series(1, 100000) AS s(i)
ON CONFLICT (product_id) DO NOTHING;

INSERT INTO orders (order_id, customer_id, seller_id, channel_id, order_status, payment_method, order_ts, shipped_ts, delivered_ts)
SELECT i,
       1 + (i % 100000),
       1 + (i % 500),
       1 + (i % 4),
       (ARRAY['pending','paid','shipped','completed','cancelled'])[1 + (i % 5)],
       (ARRAY['cod','card','bank_transfer','ewallet'])[1 + (i % 4)],
       NOW() - ((i % 365) || ' days')::interval - ((i % 24) || ' hours')::interval,
       NOW() - ((i % 360) || ' days')::interval,
       NOW() - ((i % 355) || ' days')::interval
FROM generate_series(1, 100000) AS s(i)
ON CONFLICT (order_id) DO NOTHING;

INSERT INTO order_items (order_item_id, order_id, product_id, qty, gross_amount, discount_amount, tax_amount, net_amount)
SELECT i,
       1 + (i % 100000),
       1 + (i % 100000),
       1 + (i % 5),
       ROUND((100 + random() * 10000)::numeric, 2),
       ROUND((random() * 800)::numeric, 2),
       ROUND((random() * 600)::numeric, 2),
       ROUND((120 + random() * 9800)::numeric, 2)
FROM generate_series(1, 100000) AS s(i)
ON CONFLICT (order_item_id) DO NOTHING;

INSERT INTO inventory_snapshots (snapshot_id, product_id, warehouse_code, on_hand_qty, reserved_qty, snapshot_date)
SELECT i,
       1 + (i % 100000),
       'WH-' || (1 + (i % 20)),
       (50 + (i % 1000)),
       (i % 90),
       CURRENT_DATE - (i % 90)
FROM generate_series(1, 100000) AS s(i)
ON CONFLICT (snapshot_id) DO NOTHING;

INSERT INTO shipments (shipment_id, order_id, carrier, shipping_fee, distance_km, shipped_ts, delivered_ts, delivery_status)
SELECT i,
       1 + (i % 100000),
       (ARRAY['VNPost','GHTK','GHN','J&T'])[1 + (i % 4)],
       ROUND((10 + random() * 120)::numeric, 2),
       ROUND((1 + random() * 200)::numeric, 2),
       NOW() - ((i % 350) || ' days')::interval,
       NOW() - ((i % 348) || ' days')::interval,
       (ARRAY['in_transit','delivered','lost','returned'])[1 + (i % 4)]
FROM generate_series(1, 100000) AS s(i)
ON CONFLICT (shipment_id) DO NOTHING;

INSERT INTO returns (return_id, order_item_id, reason, return_status, refund_amount, requested_ts, resolved_ts)
SELECT i,
       1 + (i % 100000),
       (ARRAY['damaged','wrong_item','late_delivery','changed_mind'])[1 + (i % 4)],
       (ARRAY['requested','approved','rejected','refunded'])[1 + (i % 4)],
       ROUND((10 + random() * 1200)::numeric, 2),
       NOW() - ((i % 300) || ' days')::interval,
       NOW() - ((i % 295) || ' days')::interval
FROM generate_series(1, 100000) AS s(i)
ON CONFLICT (return_id) DO NOTHING;

ANALYZE;
