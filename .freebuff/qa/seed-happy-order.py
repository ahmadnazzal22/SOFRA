import os, uuid, decimal, datetime as dt, hashlib, json
os.environ.setdefault('DATABASE_URL','postgresql+psycopg://sofra_test_user:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic')
os.environ.setdefault('SOFRA_DB_SCHEMA','sofra_core')
os.environ.setdefault('SOFRA_ENVIRONMENT','test')
from sqlalchemy import create_engine, text
engine=create_engine(os.environ['DATABASE_URL'])
now=dt.datetime.now(dt.timezone.utc)
def _test_phone():
    # Seed the account the E2E suite signs in with, never a hardcoded number.
    import pathlib, re
    env_file = pathlib.Path(__file__).resolve().parents[2] / '.env.test.local'
    for line in env_file.read_text(encoding='utf-8').splitlines():
        m = re.match(r'^SOFRA_TEST_PHONE=(.*)$', line.strip())
        if m:
            return m.group(1).strip()
    raise SystemExit('SOFRA_TEST_PHONE missing from .env.test.local')

with engine.begin() as c:
    user=c.execute(text("select id from sofra_core.users where phone_e164=:ph limit 1"), {'ph': _test_phone()}).scalar()
    branch=c.execute(text("select id, store_id, name from sofra_core.branches where is_test_data=true and test_data_retired=false limit 1")).first()
    item=c.execute(text("select i.id, i.name, bi.price from sofra_core.branch_items bi join sofra_core.items i on i.id=bi.item_id where bi.branch_id=:b and bi.is_available=true limit 1"),{'b':branch.id}).first()
    assert user and branch and item
    existing=c.execute(text("select id from sofra_core.orders where customer_id=:u and status='ready' and idempotency_key like 'qa-ready-%' order by created_at desc limit 1"),{'u':user}).scalar()
    if existing:
        # Later simulation orders bury the fixture outside the assistant
        # tool's newest-first window; refresh it to newest (no SystemExit:
        # the surrounding transaction must commit the update).
        c.execute(text("update sofra_core.orders set created_at=:now, updated_at=:now where id=:id"),{'now':now,'id':existing})
        c.commit()
        print('REFRESHED', existing)
        raise SystemExit(0)
    oid=str(uuid.uuid4())
    total=decimal.Decimal(str(item.price))
    idem=f"qa-ready-{uuid.uuid4()}"
    req_hash=hashlib.sha256(json.dumps({'qa':'ready','oid':oid},sort_keys=True).encode()).hexdigest()
    c.execute(text("""
      insert into sofra_core.orders
      (id,customer_id,branch_id,store_id,status,payment_status,currency,
       subtotal,delivery_fee,total,delivery_address,latitude,longitude,delivery_location,
       delivery_fee_source,is_test_order,idempotency_key,request_hash,
       created_at,updated_at)
      values (:id,:u,:b,:s,'ready','pending','JOD',:total,0,:total,'QA test address',
              31.9539,35.9106, ST_SetSRID(ST_MakePoint(35.9106,31.9539),4326),
              'test',true,:idem,:rhash,:now,:now)
    """),{'id':oid,'u':user,'b':branch.id,'s':branch.store_id,'total':total,'now':now,'idem':idem,'rhash':req_hash})
    c.execute(text("""
      insert into sofra_core.order_items (id,order_id,item_id,item_name,item_description,quantity,unit_price,currency,line_total,discount_amount)
      values (:iid,:oid,:item,:name,'QA seeded item',1,:p,'JOD',:p,0)
    """),{'iid':str(uuid.uuid4()),'oid':oid,'item':item.id,'name':item.name,'p':total})
    c.execute(text("""
      insert into sofra_core.order_events (id,order_id,actor_user_id,actor_type,event_type,previous_status,new_status,reason,created_at)
      values (:eid,:oid,:u,'customer','status_transition','pending','ready','QA seeded ready order for UI closure test',:now)
    """),{'eid':str(uuid.uuid4()),'oid':oid,'u':user,'now':now})
    print('SEEDED', oid, 'branch', branch.name)
