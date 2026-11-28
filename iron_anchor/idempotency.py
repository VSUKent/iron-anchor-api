import uuid
from flask import request
NAMESPACE=uuid.UUID("a2be7f25-657b-45ad-aa2e-6fb0e53b47ea")
def resource_uuid(actor,operation,field):
 key=request.headers.get("Idempotency-Key","").strip()
 return str(uuid.uuid5(NAMESPACE,f"{actor}:{operation}:{key}:{field}")) if key and len(key)<=128 else None
