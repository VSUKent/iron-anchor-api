from flask import request
MAX_BATCH=50
def payload():
 v=request.get_json(silent=True); return v if isinstance(v,dict) else None
def page():
 try:return min(max(int(request.args.get("limit",20)),1),100),max(int(request.args.get("offset",0)),0)
 except (ValueError,TypeError):return None
def items(p):
 v=p.get("items") if p else None
 return v if isinstance(v,list) and 1<=len(v)<=MAX_BATCH and all(isinstance(x,dict) for x in v) else None
