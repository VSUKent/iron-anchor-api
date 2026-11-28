import json
import pytest
from app import create_app

class FakeDB:
 def __init__(self):self.calls=[];self.tables={}
 def select(self,table,filters=None,columns="*",limit=20,offset=0,order=None):
  self.calls.append(("select",table,filters,limit,offset))
  if table=="public_listing_search":return [{"listing_uuid":"abc","title":"Farm","verification_status":"unverified"}]
  rows=self.tables.get(table,[])
  if filters:
   for key,value in filters.items():
    if key=="archived_at":continue
    expected=value[3:] if value.startswith("eq.") else value
    rows=[r for r in rows if str(r.get(key))==expected]
  return rows[:limit]
 def insert(self,table,rows,conflict=None):
  self.calls.append(("insert",table,rows,conflict))
  values=rows if isinstance(rows,list) else [rows]
  existing=self.tables.setdefault(table,[])
  fresh=[]
  for row in values:
   if conflict and any(old.get(conflict)==row.get(conflict) for old in existing):continue
   existing.append(row);fresh.append(row)
  return fresh
 def update(self,*args,**kwargs):self.calls.append(("update",args,kwargs));return []
 def delete(self,*args,**kwargs):self.calls.append(("delete",args,kwargs));return []

@pytest.fixture
def client(monkeypatch):
 monkeypatch.setenv("SESSION_TOKENS_JSON",json.dumps({"test-token":"user-uuid"}))
 app=create_app(); app.config.update(TESTING=True,DB=FakeDB())
 return app.test_client(),app.config["DB"]

def test_health_has_standard_envelope(client):
 c,db=client; r=c.get("/api/health")
 assert r.status_code==200
 assert set(r.json)=={"data","feedback"}
 assert r.json["feedback"]["opCode"]=="IA-000"
 assert db.calls[0][:2]==("select","barangays")

def test_public_list_is_paginated_and_uses_public_view(client):
 c,db=client; r=c.get("/api/listings?limit=15&offset=10")
 assert r.status_code==200 and r.json["data"][0]["title"]=="Farm"
 assert db.calls[0][3:]==(15,10)
 assert db.calls[0][2]=={}

def test_guest_can_read_public_detail(client):
 c,_=client; r=c.get("/api/listings/abc")
 assert r.status_code==200 and "details" not in r.json["data"]
 assert "public_latitude" not in r.json["data"]

def test_mutations_require_stub_bearer_and_idempotency_key(client):
 c,_=client
 r=c.post("/api/listings",json={"title":"Land","transaction_type":"sale"})
 assert r.status_code==401 and set(r.json)=={"data","feedback"}
 r=c.post("/api/listings",headers={"Authorization":"Bearer test-token"},json={"title":"Land","transaction_type":"sale"})
 assert r.status_code==400

def test_listing_create_persists_location_once_on_replay(client):
 c,db=client
 payload={"title":"Land","transaction_type":"sale","price":10,"area_value":2,"area_unit":"hectare","exact_latitude":11.2,"exact_longitude":124.9}
 headers={"Authorization":"Bearer test-token","Idempotency-Key":"same-request"}
 first=c.post("/api/listings",headers=headers,json=payload)
 second=c.post("/api/listings",headers=headers,json=payload)
 assert first.status_code==201 and second.status_code==200
 assert len(db.tables["listings"])==1
 assert len(db.tables["listing_locations"])==1

def test_cors_is_only_granted_for_allow_list(monkeypatch,client):
 c,_=client
 monkeypatch.setenv("CORS_ORIGINS","https://client.example")
 allowed=c.get("/api/health",headers={"Origin":"https://client.example"})
 denied=c.get("/api/health",headers={"Origin":"https://other.example"})
 assert allowed.headers["Access-Control-Allow-Origin"]=="https://client.example"
 assert "Access-Control-Allow-Origin" not in denied.headers
