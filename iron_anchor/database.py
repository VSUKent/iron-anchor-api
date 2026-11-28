import os, requests
class SupabaseREST:
 def __init__(self,url=None,key=None,timeout=1.5): self.url=(url or os.getenv("SUPABASE_URL","")).rstrip("/"); self.key=key or os.getenv("SUPABASE_SERVICE_ROLE_KEY",""); self.timeout=timeout
 def call(self,method,table,params=None,body=None,prefer=None):
  if not self.url or not self.key: raise RuntimeError("Supabase configuration missing")
  h={"apikey":self.key,"Authorization":f"Bearer {self.key}","Content-Type":"application/json"}
  if prefer: h["Prefer"]=prefer
  try:
   r=requests.request(method,f"{self.url}/rest/v1/{table}",params=params,json=body,headers=h,timeout=self.timeout); r.raise_for_status()
  except requests.RequestException as e: raise RuntimeError("Database request failed") from e
  return r.json() if r.content else []
 def select(self,table,filters=None,columns="*",limit=20,offset=0,order=None):
  p={"select":columns,"limit":min(max(int(limit),1),100),"offset":max(int(offset),0)}; p.update(filters or {})
  if order:p["order"]=order
  return self.call("GET",table,p)
 def insert(self,table,rows,conflict=None):
  p={"on_conflict":conflict} if conflict else None
  return self.call("POST",table,p,rows,"resolution=ignore-duplicates,return=representation")
 def update(self,table,filters,body): return self.call("PATCH",table,filters,body,"return=representation")
 def delete(self,table,filters): return self.call("DELETE",table,filters,None,"return=representation")
def get_db():
 from flask import current_app
 if current_app.config.get("DB") is not None:return current_app.config["DB"]
 return SupabaseREST()
