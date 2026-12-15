CREATE TABLE dbo.users (
    id INT NOT NULL,
    name NVARCHAR(255) NOT NULL,
    email NVARCHAR(255) NULL,
    active BIT DEFAULT 1
);

INSERT INTO dbo.users VALUES
    (1, 'Alice', 'alice@example.com', 1),
    (2, 'Bob', NULL, 0),
    (3, 'Charlie', 'charlie@example.com', 1);

CREATE TABLE dbo.orders (
    id INT NOT NULL,
    user_id INT NOT NULL,
    amount FLOAT NOT NULL
);

INSERT INTO dbo.orders VALUES
    (1, 1, 99.99),
    (2, 1, 24.50);

CREATE SCHEMA another;

CREATE TABLE another.whatever (
    id INT NOT NULL,
    price FLOAT NOT NULL
);

CREATE FUNCTION dbo.add_tax(@amount DECIMAL(10,2)) RETURNS DECIMAL(10,2) AS BEGIN RETURN @amount * 1.2 END;

EXEC sys.sp_addextendedproperty @name = N'MS_Description', @value = N'Adds tax to an amount',
    @level0type = N'SCHEMA', @level0name = N'dbo', @level1type = N'FUNCTION', @level1name = N'add_tax';

CREATE PROCEDURE dbo.archive_orders @max_id INT, @label NVARCHAR(20), @deleted INT OUTPUT AS DELETE FROM dbo.orders WHERE id < @max_id;

CREATE FUNCTION dbo.recent_orders() RETURNS TABLE AS RETURN SELECT id FROM dbo.orders;

-- A helper a Microsoft tool installed, marked as SQL Server marks its diagram procedures
CREATE PROCEDURE dbo.tool_helper AS SELECT 1;

EXEC sys.sp_addextendedproperty @name = N'microsoft_database_tools_support', @value = 1,
    @level0type = N'SCHEMA', @level0name = N'dbo', @level1type = N'PROCEDURE', @level1name = N'tool_helper';
