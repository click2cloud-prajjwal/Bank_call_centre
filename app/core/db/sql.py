import os
import pyodbc
import pymssql
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

# ========================================
# CONFIGURATION
# ========================================

# Primary SQL Server Configuration
SQL_SERVER = os.getenv("SQL_SERVER")          # e.g. "192.168.3.4,1433"
SQL_DATABASE = os.getenv("SQL_DATABASE")      # e.g. "BankData"
SQL_USERNAME = os.getenv("SQL_USERNAME")
SQL_PASSWORD = os.getenv("SQL_PASSWORD")

# Alternative Configuration
DB_HOST = os.getenv("DB_HOST", SQL_SERVER.split(',')[0] if SQL_SERVER and ',' in SQL_SERVER else SQL_SERVER)
DB_PORT = os.getenv("DB_PORT", SQL_SERVER.split(',')[1] if SQL_SERVER and ',' in SQL_SERVER else "1433")
SQL_USER = os.getenv("SQL_USER", SQL_USERNAME)
SQL_DB = os.getenv("SQL_DB", SQL_DATABASE)

# Driver
SQL_DRIVER = "ODBC Driver 17 for SQL Server"

# ========================================
# SQL QUERY TEMPLATES
# ========================================

# Call log query template (used by main.py for voice interface)
SQL_QUERY_TEMPLATE = '''
WITH CTE AS (
    SELECT 
        CCIssueToken.TokenID,
        CCIssueToken.TokenNumber,
        CCIssueToken.user_id,
        CCIssueToken.Status AS TokenStatus,
        CCCallLog.CallID,
        CCCallLog.CallUniqueID,
        CCCallLog.InteractionDate,
        CCCallLog.CallStartTime,
        CCCallLog.CallEndTime,
        CCCallLog.CallDuration,
        CCCallLog.CallStatus,
        CCCallLog.Notes,
        user_identity.phone,
        user_identity.full_name,
        user_identity.email,
        user_identity.date_of_birth,
        user_identity.address_street,
        user_identity.address_city,
        user_identity.address_state,
        user_identity.address_zip,
        user_identity.address_country,
        ROW_NUMBER() OVER (ORDER BY CCCallLog.CallStartTime DESC) AS rn
    FROM CCCallLog
    INNER JOIN CCIssueToken 
        ON CCCallLog.TokenID = CCIssueToken.TokenID
    INNER JOIN user_identity 
        ON CCIssueToken.user_id = user_identity.user_id
    WHERE CCIssueToken.user_id = %s
      AND CCIssueToken.Status IN ('Open','InProgress','Closed')
)
SELECT *
FROM CTE
WHERE rn = 1
'''


# ========================================
# HELPER FUNCTIONS
# ========================================

def rows_to_dict(cursor):
    """
    Convert pyodbc cursor rows to list of dictionaries
    
    Args:
        cursor: pyodbc cursor with executed query
        
    Returns:
        list: List of dictionaries with column names as keys
    """
    if not cursor.description:
        return []
    
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def row_to_dict(cursor, row):
    """
    Convert single pyodbc row to dictionary
    
    Args:
        cursor: pyodbc cursor
        row: Single row from fetchone()
        
    Returns:
        dict: Dictionary with column names as keys, or None if row is None
    """
    if not row or not cursor.description:
        return None
    
    columns = [column[0] for column in cursor.description]
    return dict(zip(columns, row))


# ========================================
# CONNECTION FUNCTIONS
# ========================================

def build_connection_string():
    """Build pyodbc connection string"""
    return (
        f"DRIVER={{{SQL_DRIVER}}};"
        f"SERVER={SQL_SERVER};"
        f"DATABASE={SQL_DATABASE};"
        f"UID={SQL_USERNAME};"
        f"PWD={SQL_PASSWORD};"
        f"Connection Timeout=30;"
    )


def get_connection():
    """
    Get pyodbc connection (PRIMARY - PROVEN WORKING)
    Used by: auth.py, tools/database_tools.py, routes.py
    Returns: pyodbc.Connection
    """
    try:
        return pyodbc.connect(build_connection_string(), autocommit=False)
    except Exception as e:
        print(f"❌ pyodbc connection error: {e}")
        raise


def get_db_connection():
    """
    Get pymssql connection (SECONDARY - For compatibility)
    Used by: main.py (voice interface) if needed
    Returns: pymssql.Connection (NOT as_dict to avoid column name issues)
    
    Note: Returns regular tuples. Use rows_to_dict() to convert to dicts.
    """
    try:
        return pymssql.connect(
            server=DB_HOST,
            port=int(DB_PORT),
            user=SQL_USER,
            password=SQL_PASSWORD,
            database=SQL_DB,
            as_dict=False,  # ✅ FIXED: Set to False to avoid unnamed column issues
            timeout=30
        )
    except Exception as e:
        print(f"❌ pymssql connection error: {e}")
        print("⚠️  Falling back to pyodbc connection")
        return get_connection()


def create_db_engine():
    """
    Create SQLAlchemy engine (TERTIARY - For ORM operations)
    Used by: Advanced queries, ORM operations
    Returns: sqlalchemy.engine.Engine
    """
    try:
        from urllib.parse import quote_plus
        
        # Parse server and port
        if ',' in SQL_SERVER:
            host, port = SQL_SERVER.split(',')
        else:
            host = SQL_SERVER
            port = '1433'
        
        # ✅ FIX: Escape the password (handles @ and other special chars)
        escaped_password = quote_plus(SQL_PASSWORD)
        escaped_username = quote_plus(SQL_USERNAME)
        
        # Build connection string with escaped credentials
        connection_string = (
            f"mssql+pyodbc://{escaped_username}:{escaped_password}"
            f"@{host}:{port}/{SQL_DATABASE}"
            f"?driver=ODBC+Driver+17+for+SQL+Server"
            f"&timeout=30"
        )
        
        print(f"📊 SQLAlchemy connecting to: {host}:{port}/{SQL_DATABASE}")
        
        return create_engine(
            connection_string,
            echo=False,
            pool_pre_ping=True,
            pool_recycle=3600,
            pool_size=5,
            max_overflow=10
        )
    except Exception as e:
        print(f"❌ SQLAlchemy engine creation error: {e}")
        raise


# ========================================
# UTILITY FUNCTIONS
# ========================================

def get_user_by_phone(phone_number: str) -> dict:
    """
    Get user details from user_identity table by phone number
    
    Args:
        phone_number (str): Phone number (with or without formatting)
    
    Returns:
        dict: User details or None if not found
    """
    conn = None
    cursor = None
    try:
        conn = get_connection()  # ✅ Use pyodbc (proven working)
        cursor = conn.cursor()
        
        # Process phone number (get last 10 digits)
        processed_phone = phone_number[-10:] if len(phone_number) >= 10 else phone_number

        query = """
            SELECT user_id, phone, full_name, email, date_of_birth,
                   address_street, address_city, address_state, address_zip,
                   address_country, created_at, updated_at
            FROM user_identity
            WHERE REPLACE(REPLACE(phone, '-', ''), ' ', '') = ?;
        """
        cursor.execute(query, (processed_phone,))
        row = cursor.fetchone()
        
        return row_to_dict(cursor, row)
        
    except Exception as e:
        print(f"❌ Error in get_user_by_phone: {e}")
        return None
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def test_connection():
    """
    Test database connectivity using all three connection methods
    
    Returns:
        dict: Status of each connection method
    """
    results = {
        "pyodbc": False,
        "pymssql": False,
        "sqlalchemy": False,
        "errors": []
    }
    
    # Test pyodbc
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1 AS test")
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        results["pyodbc"] = True
        print("✅ pyodbc connection successful")
    except Exception as e:
        results["errors"].append(f"pyodbc: {str(e)}")
        print(f"❌ pyodbc connection failed: {e}")
    
    # Test pymssql
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        results["pymssql"] = True
        print("✅ pymssql connection successful")
    except Exception as e:
        results["errors"].append(f"pymssql: {str(e)}")
        print(f"❌ pymssql connection failed: {e}")
    
    # Test SQLAlchemy
    try:
        engine = create_db_engine()
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1 AS test"))
            result.fetchone()
        results["sqlalchemy"] = True
        print("✅ SQLAlchemy connection successful")
    except Exception as e:
        results["errors"].append(f"sqlalchemy: {str(e)}")
        print(f"❌ SQLAlchemy connection failed: {e}")
    
    return results


def get_database_info():
    """
    Get database configuration information
    
    Returns:
        dict: Database configuration details
    """
    return {
        "server": SQL_SERVER or f"{DB_HOST},{DB_PORT}",
        "database": SQL_DATABASE or SQL_DB,
        "driver": SQL_DRIVER,
        "host": DB_HOST,
        "port": DB_PORT,
        "username": SQL_USERNAME or SQL_USER
    }


# ========================================
# EXECUTION HELPERS
# ========================================

def execute_query(query: str, params: tuple = None, fetch_one: bool = False, as_dict: bool = True):
    """
    Execute a query and return results as dictionaries
    
    Args:
        query (str): SQL query to execute
        params (tuple): Query parameters
        fetch_one (bool): If True, return single row; if False, return all rows
        as_dict (bool): If True, return dict(s); if False, return tuple(s)
    
    Returns:
        dict/list: Query results
    """
    conn = get_connection()
    cursor = conn.cursor()
    
    try:
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)
        
        if fetch_one:
            row = cursor.fetchone()
            if as_dict:
                return row_to_dict(cursor, row)
            return row
        else:
            if as_dict:
                return rows_to_dict(cursor)
            return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def execute_stored_proc(proc_name: str, params: dict = None, has_output: bool = False):
    """
    Execute a stored procedure with optional output parameters
    
    Args:
        proc_name (str): Name of stored procedure
        params (dict): Input parameters {param_name: value}
        has_output (bool): Whether proc has output parameters
    
    Returns:
        dict: Results and output parameters
    """
    conn = get_connection()
    cursor = conn.cursor()
    
    try:
        # Build parameter string
        if params:
            param_str = ", ".join([f"@{k} = ?" for k in params.keys()])
            if has_output:
                param_str += ", @OutputParam OUTPUT"
            
            query = f"EXEC {proc_name} {param_str}"
            cursor.execute(query, tuple(params.values()))
        else:
            cursor.execute(f"EXEC {proc_name}")
        
        # Fetch results
        results = rows_to_dict(cursor)
        
        # Get output parameters if any
        output = None
        if has_output:
            cursor.nextset()
            output_row = cursor.fetchone()
            output = row_to_dict(cursor, output_row)
        
        conn.commit()
        
        return {
            "results": results,
            "output": output
        }
    except Exception as e:
        conn.rollback()
        print(f"❌ Stored procedure error: {e}")
        raise
    finally:
        cursor.close()
        conn.close()


# ========================================
# CONNECTION POOL (Optional - Advanced)
# ========================================

class ConnectionPool:
    """
    Simple connection pool for reusing connections
    Not thread-safe - use in single-threaded contexts only
    """
    
    def __init__(self, max_connections=5):
        self.max_connections = max_connections
        self._pool = []
        self._in_use = []
    
    def get_connection(self):
        """Get a connection from the pool or create a new one"""
        if self._pool:
            conn = self._pool.pop()
            self._in_use.append(conn)
            return conn
        elif len(self._in_use) < self.max_connections:
            conn = get_connection()
            self._in_use.append(conn)
            return conn
        else:
            raise Exception("Connection pool exhausted")
    
    def release_connection(self, conn):
        """Return a connection to the pool"""
        if conn in self._in_use:
            self._in_use.remove(conn)
            self._pool.append(conn)
    
    def close_all(self):
        """Close all connections in the pool"""
        for conn in self._pool + self._in_use:
            try:
                conn.close()
            except:
                pass
        self._pool.clear()
        self._in_use.clear()


# ========================================
# INITIALIZATION CHECK
# ========================================

def _check_configuration():
    """Check if required configuration is set"""
    missing = []
    
    if not SQL_SERVER and not DB_HOST:
        missing.append("SQL_SERVER or DB_HOST")
    
    if not SQL_DATABASE and not SQL_DB:
        missing.append("SQL_DATABASE or SQL_DB")
    
    if not SQL_USERNAME and not SQL_USER:
        missing.append("SQL_USERNAME or SQL_USER")
    
    if not SQL_PASSWORD:
        missing.append("SQL_PASSWORD")
    
    if missing:
        print(f"⚠️  Missing database configuration: {', '.join(missing)}")
        print("⚠️  Please check your .env file")
        return False
    
    return True


# Check configuration on import
if __name__ != "__main__":
    if _check_configuration():
        print("✅ Database configuration loaded")
    else:
        print("❌ Database configuration incomplete")