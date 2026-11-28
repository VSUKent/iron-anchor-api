from flask import jsonify
from .codes import CODES
MESSAGES={"OK":"Request completed.","CREATED":"Resource created.","UPDATED":"Resource updated.","DELETED":"Resource deleted.","VALIDATION":"The request is invalid.","UNAUTHORIZED":"Sign-in is required.","FORBIDDEN":"You do not have permission to perform this action.","NOT_FOUND":"The requested resource was not found.","CONFLICT":"The request conflicts with an existing resource.","UPSTREAM_ERROR":"The data service is temporarily unavailable.","SERVER_ERROR":"An unexpected error occurred.","SYNCED":"Rows synchronized.","SYNC_ORPHAN":"A row was skipped because a parent has not arrived.","SYNC_PARTIAL":"Some rows were skipped; see the item results."}
def respond(kind="OK",data=None,status=200,message=None):
 return jsonify({"data":data,"feedback":{"opCode":CODES[kind],"message":message or MESSAGES[kind]}}),status
