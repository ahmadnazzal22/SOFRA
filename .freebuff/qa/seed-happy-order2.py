import os, uuid, decimal, datetime as dt, hashlib, json
os.environ.setdefault('DATABASE_URL','postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test')
from sqlalchemy import create_engine, text
engine=create_engine(os.environ['DATABASE_URL'])
now=dt.datetime.now(dt.timezone.utc)
with engine.begin() as c:
    user=c.execute(text("select id from users where phone_e164='+9627900000123' limit 1")).scalar()
    branch=c.execute(text("select id, store_id, name from branches limit 1")).first()
    item=c.execute(text("select bmi.menu_item_id as id, mi.name, bmi.price_fils/100.0 as price from branch_menu_items bmi join menu_items mi on mi.id=bmi.menu_item_id where bmi.branch_id=:b limit 1"),{'b':branch.id}).first()
    assert user and branch and item, (user, branch, item)
    existing=c.execute(text("select id from orders where customer_id=:u and status='ready' and idempotency_key like 'qa-ready-%' order by created_at desc limit 1"),{'u':user}).scalar()
    if existing:
        print('EXISTING', existing); raise SystemExit(0)
    oid=str(uuid.uuid4())
    total=decimal.Decimal(str(item.price))
    idem=f"qa-ready-{uuid.uuid4()}"
    req_hash=hashlib.sha256(json.dumps({'qa':'ready','oid':oid},sort_keys=True).encode()).hexdigest()
    c.execute(text("""
      insert into orders
      (id,customer_id,branch_id,store_id,status,payment_status,currency,
       subtotal,delivery_fee,total,delivery_address,latitude,longitude,delivery_location,
       delivery_fee_source,is_test_order,idempotency_key,request_hash,
       created_at,updated_at)
      values (:id,:u,:b,:s,'ready','pending','JOD',:total,0,:total,'QA test address',
              31.9539,35.9106, ST_SetSRID(ST_MakePoint(35.9106,31.9539),4326),
              'test',true,:idem,:rhash,:now,:now)
    """),{'id':oid,'u':user,'b':branch.id,'s':branch.store_id,'total':total,'now':now,'idem':idem,'rhash':req_hash})
    c.execute(text("""
      insert into order_items (id,order_id,item_id,item_name,item_description,quantity,unit_price,currency,line_total,discount_amount)
      values (:iid,:oid,:item,:name,'QA seeded item',1,:p,'JOD',:p,0)
    """),{'iid':str(uuid.uuid4()),'oid':oid,'item':item.id,'name':item.name,'p':total})
    c.execute(text("""
      insert into order_events (id,order_id,actor_user_id,actor_type,event_type,previous_status,new_status,reason,created_at)
      values (:eid,:oid,:u,'customer','status_transition','pending','ready','QA seeded ready order for UI closure test',:now)
    """),{'eid':str(uuid.uuid4()),'oid':oid,'u':user,'now':now})
    print('SEEDED', oid, 'branch', branch.name)
