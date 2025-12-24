# routes.py - Call Management Routes (OPTIMIZED - Using pyodbc)
from fastapi import HTTPException, APIRouter
from pydantic import BaseModel
from core.db.sql import get_connection, rows_to_dict, row_to_dict
from core.utils.utils import convert_datetime_to_str

router = APIRouter()


class ConnectCallModel(BaseModel):
    """Model for call connection requests"""
    ActionMode: int
    UserID: int
    TokenID: int = None


async def connect_call(data: ConnectCallModel):
    """
    Connect a call and create token/call record
    
    Args:
        data: ConnectCallModel with ActionMode=11, UserID
        
    Returns:
        dict: {
            "status": "success",
            "token_id": int,
            "callId": int,
            "result": list
        }
    """
    try:
        conn = get_connection()  # ✅ Use pyodbc (proven working)
        cursor = conn.cursor()

        # Execute stored procedure with OUTPUT parameter
        query = """
            DECLARE @TokenOutput INT;
            EXEC dbo.SP_ManageCall
                @ActionMode = ?,
                @UserID = ?,
                @TokenID = @TokenOutput OUTPUT;
            SELECT @TokenOutput AS TokenID;
        """
        
        cursor.execute(query, (data.ActionMode, data.UserID))
        
        # Get main results
        results = rows_to_dict(cursor)
        
        # Get CallID from first result
        callId = results[0]['CallID'] if results and 'CallID' in results[0] else None

        # Move to next result set (OUTPUT parameter)
        cursor.nextset()
        token_row = cursor.fetchone()
        token_output = row_to_dict(cursor, token_row)

        conn.commit()
        cursor.close()
        conn.close()

        return {
            "status": "success",
            "token_id": token_output["TokenID"] if token_output else None,
            "callId": callId,
            "result": results
        }
        
    except Exception as e:
        print(f"❌ Error in connect_call: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


async def disconnect_call(data: ConnectCallModel):
    """
    Disconnect a call and update records
    
    Args:
        data: ConnectCallModel with ActionMode=23, UserID, TokenID
        
    Returns:
        dict: {
            "status": "success",
            "result": list,
            "token_id": int,
            "callId": int
        }
    """
    try:
        conn = get_connection()  # ✅ Use pyodbc
        cursor = conn.cursor()

        query = """
            EXEC dbo.SP_ManageCall
                @ActionMode = ?,
                @UserID = ?,
                @TokenID = ?;
        """
        
        cursor.execute(query, (data.ActionMode, data.UserID, data.TokenID))
        
        # Get results
        results = rows_to_dict(cursor)

        conn.commit()
        cursor.close()
        conn.close()
        
        print(f"✅ Call disconnect result: {results}")

        return {
            "status": "success",
            "result": results,
            "token_id": results[0]['TokenID'] if results and 'TokenID' in results[0] else None,
            "callId": results[0]['CallID'] if results and 'CallID' in results[0] else None
        }
        
    except Exception as e:
        print(f"❌ Error in disconnect_call: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


async def handle_call_disconnect(user_id: int, token_id: int):
    """
    Handle call disconnection - wrapper function
    
    Args:
        user_id (int): User ID
        token_id (int): Token ID
        
    Returns:
        dict: Disconnect result or None if error
    """
    try:
        print(f"🔄 Handling call disconnect for user_id: {user_id}, token_id: {token_id}")

        disconnect_model = ConnectCallModel(
            ActionMode=23,  # Disconnect action mode
            UserID=user_id,
            TokenID=token_id
        )

        result = await disconnect_call(disconnect_model)
        print(f"✅ Call disconnect successful: {result}")
        return result
        
    except Exception as e:
        print(f"❌ Error disconnecting call: {e}")
        import traceback
        traceback.print_exc()
        return None


@router.get("/call-history/{user_id}")
async def get_call_history(user_id: int):
    """
    Fetch previous call logs for a user using SP_ManageCall (ActionMode=51)
    
    Args:
        user_id (int): User ID
        
    Returns:
        dict: {
            "status": "success",
            "history": list,
            "total_records": int
        }
    """
    try:
        conn = get_connection()  # ✅ Use pyodbc
        cursor = conn.cursor()

        query = """
            EXEC dbo.SP_ManageCall
                @ActionMode = 51,
                @UserID = ?,
                @TokenID = NULL;
        """

        cursor.execute(query, (user_id,))
        
        # Get results
        results = rows_to_dict(cursor)

        conn.commit()
        cursor.close()
        conn.close()

        return {
            "status": "success",
            "history": convert_datetime_to_str(results),
            "total_records": len(results)
        }

    except Exception as e:
        print(f"❌ Error fetching call history: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/connect-call")
async def connect_call_endpoint(data: ConnectCallModel):
    """
    API endpoint to connect a call
    
    POST /api/connect-call
    Body: {
        "ActionMode": 11,
        "UserID": 123
    }
    """
    return await connect_call(data)


@router.post("/disconnect-call")
async def disconnect_call_endpoint(data: ConnectCallModel):
    """
    API endpoint to disconnect a call
    
    POST /api/disconnect-call
    Body: {
        "ActionMode": 23,
        "UserID": 123,
        "TokenID": 456
    }
    """
    return await disconnect_call(data)