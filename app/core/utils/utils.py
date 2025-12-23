# utils.py - Utility Functions
from datetime import datetime, date
from uuid import UUID


def convert_datetime_to_str(rows):
    """
    Convert datetime and UUID objects to strings for JSON serialization
    
    Args:
        rows (list): List of dictionaries containing database rows
        
    Returns:
        list: Same list with datetime/UUID objects converted to strings
    """
    if not isinstance(rows, list):
        rows = [rows]
    
    for row in rows:
        for key, value in row.items():
            if isinstance(value, (datetime, date)):
                row[key] = value.isoformat()
            elif isinstance(value, UUID):
                row[key] = str(value)
    
    return rows


def format_phone_number(phone: str) -> str:
    """
    Format phone number to standard format
    
    Args:
        phone (str): Phone number in any format
        
    Returns:
        str: Formatted phone number
    """
    # Remove all non-digit characters
    digits = ''.join(filter(str.isdigit, phone))
    
    # Format as +1-XXX-XXX-XXXX for US numbers
    if len(digits) == 10:
        return f"+1-{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    elif len(digits) == 11 and digits[0] == '1':
        return f"+1-{digits[1:4]}-{digits[4:7]}-{digits[7:]}"
    else:
        return phone  # Return as-is if not standard format


def sanitize_input(text: str, max_length: int = 1000) -> str:
    """
    Sanitize user input for security
    
    Args:
        text (str): Input text
        max_length (int): Maximum allowed length
        
    Returns:
        str: Sanitized text
    """
    if not text:
        return ""
    
    # Trim whitespace
    text = text.strip()
    
    # Limit length
    if len(text) > max_length:
        text = text[:max_length]
    
    # Remove any potential SQL injection attempts (basic)
    dangerous_patterns = ['--', ';--', '/*', '*/', 'xp_', 'sp_', 'exec', 'execute']
    for pattern in dangerous_patterns:
        text = text.replace(pattern, '')
    
    return text


def mask_sensitive_data(data: dict, fields: list = None) -> dict:
    """
    Mask sensitive fields in a dictionary
    
    Args:
        data (dict): Dictionary containing data
        fields (list): List of field names to mask (default: common sensitive fields)
        
    Returns:
        dict: Dictionary with masked fields
    """
    if fields is None:
        fields = ['password', 'mpin', 'ssn', 'account_number', 'credit_card']
    
    masked_data = data.copy()
    
    for field in fields:
        if field in masked_data and masked_data[field]:
            value = str(masked_data[field])
            if len(value) > 4:
                masked_data[field] = '*' * (len(value) - 4) + value[-4:]
            else:
                masked_data[field] = '****'
    
    return masked_data


def format_currency(amount: float, currency: str = 'USD') -> str:
    """
    Format amount as currency
    
    Args:
        amount (float): Amount to format
        currency (str): Currency code (default: USD)
        
    Returns:
        str: Formatted currency string
    """
    if currency == 'USD':
        return f"${amount:,.2f}"
    elif currency == 'EUR':
        return f"€{amount:,.2f}"
    elif currency == 'GBP':
        return f"£{amount:,.2f}"
    elif currency == 'INR':
        return f"₹{amount:,.2f}"
    else:
        return f"{currency} {amount:,.2f}"


def calculate_time_difference(start_time: datetime, end_time: datetime = None) -> dict:
    """
    Calculate time difference between two datetime objects
    
    Args:
        start_time (datetime): Start time
        end_time (datetime): End time (default: now)
        
    Returns:
        dict: Time difference in various units
    """
    if end_time is None:
        end_time = datetime.now()
    
    diff = end_time - start_time
    
    return {
        'days': diff.days,
        'hours': diff.seconds // 3600,
        'minutes': (diff.seconds % 3600) // 60,
        'seconds': diff.seconds % 60,
        'total_seconds': diff.total_seconds()
    }


def validate_email(email: str) -> bool:
    """
    Validate email format
    
    Args:
        email (str): Email address
        
    Returns:
        bool: True if valid, False otherwise
    """
    import re
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(pattern, email))


def validate_phone(phone: str) -> bool:
    """
    Validate phone number format
    
    Args:
        phone (str): Phone number
        
    Returns:
        bool: True if valid, False otherwise
    """
    import re
    # Remove all non-digit characters
    digits = ''.join(filter(str.isdigit, phone))
    
    # Check if it's a valid length (10-15 digits)
    return 10 <= len(digits) <= 15


def truncate_text(text: str, max_length: int = 100, suffix: str = "...") -> str:
    """
    Truncate text to a maximum length
    
    Args:
        text (str): Text to truncate
        max_length (int): Maximum length
        suffix (str): Suffix to add if truncated
        
    Returns:
        str: Truncated text
    """
    if not text or len(text) <= max_length:
        return text
    
    return text[:max_length - len(suffix)] + suffix

