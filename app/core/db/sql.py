# db.py - Unified Database Module
# Merged from Repository 1 (pyodbc) and Repository 2 (pymssql + SQLAlchemy)

import os
import pyodbc
import pymssql
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

# ========================================
# CONFIGURATION
# ========================================

# Primary SQL Server Configuration (Repository 1 style)
SQL_SERVER = os.getenv("SQL_SERVER")          # e.g. "10.0.0.5,1433"
SQL_DATABASE = os.getenv("SQL_DATABASE")      # e.g. "BankData"
SQL_USERNAME = os.getenv("SQL_USERNAME")
SQL_PASSWORD = os.getenv("SQL_PASSWORD")

# Alternative Configuration (Repository 2 style)
DB_HOST = os.getenv("DB_HOST", SQL_SERVER.split(',')[0] if SQL_SERVER and ',' in SQL_SERVER else SQL_SERVER)
DB_PORT = os.getenv("DB_PORT", SQL_SERVER.split(',')[1] if SQL_SERVER and ',' in SQL_SERVER else "1433")
SQL_USER = os.getenv("SQL_USER", SQL_USERNAME)
SQL_DB = os.getenv("SQL_DB", SQL_DATABASE)

# Driver
SQL_DRIVER = "ODBC Driver 17 for SQL Server"

# ========================================
# SQL QUERY TEMPLATES
# ========================================

# Call log query template (from Repository 2)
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
    INNER JOIN CCIssueToken ON CCCallLog.TokenID = CCIssueToken.TokenID 
    INNER JOIN user_identity 
    ON CCIssueToken.user_id = user_identity.user_id
    WHERE CCIssueToken.user_id = %s
      AND CCIssueToken.Status IN ('Open','InProgress') 
      AND CCCallLog.CallStatus IN ('Connected','Transferred')
      AND CAST(CCCallLog.InteractionDate AS DATE) = CAST(GETDATE() AS DATE)
)
SELECT * 
FROM CTE 
WHERE rn = 1 
ORDER BY InteractionDate DESC, CallStartTime DESC
'''

# ========================================
# CONNECTION FUNCTIONS
# ========================================

def build_connection_string():
    """Build pyodbc connection string (Repository 1 style)"""
    return (
        f"DRIVER={{{SQL_DRIVER}}};"
        f"SERVER={SQL_SERVER};"
        f"DATABASE={SQL_DATABASE};"
        f"UID={SQL_USERNAME};"
        f"PWD={SQL_PASSWORD};"
    )


def get_connection():
    """
    Get pyodbc connection (Repository 1 style)
    Used by: auth.py, tools/database_tools.py
    Returns: pyodbc.Connection
    """
    try:
        return pyodbc.connect(build_connection_string(), autocommit=False)
    except Exception as e:
        print(f"❌ pyodbc connection error: {e}")
        raise


def get_db_connection():
    """
    Get pymssql connection (Repository 2 style)
    Used by: main.py (voice interface), routes.py
    Returns: pymssql.Connection with as_dict=True
    """
    try:
        return pymssql.connect(
            server=DB_HOST,
            port=DB_PORT,
            user=SQL_USER,
            password=SQL_PASSWORD,
            database=SQL_DB,
            as_dict=True
        )
    except Exception as e:
        print(f"❌ pymssql connection error: {e}")
        raise


def create_db_engine():
    """
    Create SQLAlchemy engine (Repository 2 style)
    Used by: Advanced queries, ORM operations
    Returns: sqlalchemy.engine.Engine
    """
    try:
        connection_string = (
            f"mssql+pyodbc://{SQL_USER}:{SQL_PASSWORD}"
            f"@{DB_HOST},{DB_PORT}/{SQL_DB}?driver=ODBC+Driver+17+for+SQL+Server"
        )
        return create_engine(
            connection_string,
            echo=False,
            pool_pre_ping=True
        )
    except Exception as e:
        print(f"❌ SQLAlchemy engine creation error: {e}")
        raise


# ========================================
# HELPER FUNCTIONS
# ========================================

def get_user_by_phone(phone_number: str) -> dict:
    """
    Get user details from user_identity table by phone number
    
    Args:
        phone_number (str): Phone number (with or without formatting)
    
    Returns:
        dict: User details or None if not found
        
    Example:
        user = get_user_by_phone("+15551234567")
        # Returns: {'user_id': 1, 'phone': '+15551234567', 'full_name': 'John Doe', ...}
    """
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(as_dict=True)
        
        # Process phone number (get last 10 digits)
        processed_phone = phone_number[-10:] if len(phone_number) >= 10 else phone_number

        query = """
            SELECT user_id, phone, full_name, email, date_of_birth,
                   address_street, address_city, address_state, address_zip,
                   address_country, created_at, updated_at
            FROM BankData_v2.dbo.user_identity
            WHERE REPLACE(REPLACE(phone, '-', ''), ' ', '') = %s;
        """
        cursor.execute(query, (processed_phone,))
        row = cursor.fetchone()
        return row if row else None
        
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
        cursor.execute("SELECT 1")
        cursor.fetchone()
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
        cursor.fetchone()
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
            result = conn.execute(text("SELECT 1"))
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
# CONNECTION POOL (Optional)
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
        print(f"⚠️ Missing database configuration: {', '.join(missing)}")
        print("⚠️ Please check your .env file")
        return False
    
    return True


# Check configuration on import
if __name__ != "__main__":
    if _check_configuration():
        print("✅ Database configuration loaded")
    else:
        print("❌ Database configuration incomplete")