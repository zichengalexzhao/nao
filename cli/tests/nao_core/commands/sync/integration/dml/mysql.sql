CREATE TABLE users (
    id INT NOT NULL,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) COMMENT 'User email address',
    active BOOLEAN DEFAULT TRUE
) COMMENT='Registered user accounts';

INSERT INTO users VALUES
    (1, 'Alice', 'alice@example.com', true),
    (2, 'Bob', NULL, false),
    (3, 'Charlie', 'charlie@example.com', true);

CREATE TABLE orders (
    id INT NOT NULL,
    user_id INT NOT NULL,
    amount DOUBLE NOT NULL
);

INSERT INTO orders VALUES
    (1, 1, 99.99),
    (2, 1, 24.50);

CREATE FUNCTION add_tax(amount DECIMAL(10,2)) RETURNS DECIMAL(10,2) DETERMINISTIC COMMENT 'Adds tax to an amount' RETURN amount * 1.2;

-- MySQL lets a procedure share a function's name
CREATE PROCEDURE add_tax(OUT rate DECIMAL(3,2)) SET rate = 0.2;

CREATE PROCEDURE archive_orders(IN max_id INT) DELETE FROM orders WHERE id < max_id;
