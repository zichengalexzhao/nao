CREATE SCHEMA IF NOT EXISTS public;

CREATE TABLE public.users (
id INTEGER NOT NULL,
name VARCHAR NOT NULL,
email VARCHAR,
active BOOLEAN DEFAULT TRUE
);

INSERT INTO public.users VALUES
(1, 'Alice', 'alice@example.com', true),
(2, 'Bob', NULL, false),
(3, 'Charlie', 'charlie@example.com', true);

COMMENT ON TABLE public.users IS 'Registered user accounts';
COMMENT ON COLUMN public.users.email IS 'User email address';

CREATE TABLE public.orders (
id INTEGER NOT NULL,
user_id INTEGER NOT NULL,
amount DOUBLE PRECISION NOT NULL
);

INSERT INTO public.orders VALUES
(1, 1, 99.99),
(2, 1, 24.50);

CREATE SCHEMA another;

CREATE TABLE another.whatever (
id INTEGER NOT NULL,
price DOUBLE PRECISION NOT NULL
);

CREATE FUNCTION public.add_tax(amount NUMERIC) RETURNS NUMERIC LANGUAGE sql AS 'SELECT amount * 1.2';
CREATE FUNCTION public.add_tax(amount NUMERIC, rate NUMERIC) RETURNS NUMERIC LANGUAGE sql AS 'SELECT amount * (1 + rate)';
COMMENT ON FUNCTION public.add_tax(NUMERIC) IS 'Adds tax to an amount';
CREATE PROCEDURE public.archive_orders(max_id INTEGER) LANGUAGE sql AS 'DELETE FROM public.orders WHERE id < max_id';

-- Neither an aggregate nor an extension's functions are routines the project wrote
CREATE AGGREGATE public.total(NUMERIC) (SFUNC = numeric_add, STYPE = NUMERIC);
CREATE EXTENSION pgcrypto;
