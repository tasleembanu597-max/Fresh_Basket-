import os, re, secrets, logging
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from functools import wraps
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import oracledb
from config import Config

app = Flask(__name__)
app.config.from_object(Config)
logging.basicConfig(level=logging.INFO)
pool = None

MODULES = {
 'customers': {'table':'CUSTOMERS c JOIN USERS u ON u.USER_ID=c.USER_ID','pk':'CUSTOMER_ID','title':'Customers','fields':['FIRST_NAME','LAST_NAME','PHONE','EMAIL','STATUS'], 'statuses':['ACTIVE','INACTIVE','BLOCKED','PENDING']},
 'admins': {'table':'ADMINS a JOIN USERS u ON u.USER_ID=a.USER_ID','pk':'ADMIN_ID','title':'Admins','fields':['NAME','PHONE','EMAIL','ROLE','STATUS'], 'statuses':['ACTIVE','INACTIVE','BLOCKED']},
 'categories': {'table':'CATEGORIES','pk':'CATEGORY_ID','title':'Grocery Categories','fields':['CATEGORY_NAME_ENGLISH','DESCRIPTION','STATUS'], 'statuses':['ACTIVE','INACTIVE']},
 'products': {'table':'PRODUCTS','pk':'PRODUCT_ID','title':'Products','fields':['PRODUCT_NAME_ENGLISH','UNIT','PRICE','DISCOUNT_PERCENT','GST_PERCENT','STATUS'], 'statuses':['AVAILABLE','OUT_OF_STOCK','INACTIVE']},
 'inventory': {'table':'INVENTORY i JOIN PRODUCTS p ON p.PRODUCT_ID=i.PRODUCT_ID','pk':'INVENTORY_ID','title':'Inventory','fields':['PRODUCT_NAME_ENGLISH','AVAILABLE_QUANTITY','MINIMUM_STOCK_LEVEL','LAST_UPDATED'], 'statuses':[]},
 'orders': {'table':'ORDERS o JOIN CUSTOMERS c ON c.CUSTOMER_ID=o.CUSTOMER_ID','pk':'ORDER_ID','title':'Orders','fields':['ORDER_DATE','GRAND_TOTAL','ORDER_STATUS'], 'statuses':['PENDING','CONFIRMED','PROCESSING','PACKED','SHIPPED','OUT_FOR_DELIVERY','DELIVERED','CANCELLED']},
 'payments': {'table':'PAYMENTS','pk':'PAYMENT_ID','title':'Payments','fields':['ORDER_ID','AMOUNT','PAYMENT_METHOD','PAYMENT_STATUS','TRANSACTION_ID','PAYMENT_DATE'], 'statuses':['PENDING','SUCCESSFUL','FAILED','REFUNDED','CANCELLED']},
 'reviews': {'table':'REVIEWS','pk':'REVIEW_ID','title':'Reviews','fields':['PRODUCT_ID','CUSTOMER_ID','RATING','REVIEW_COMMENT','STATUS'], 'statuses':['ACTIVE','HIDDEN','DELETED']},
 'feedback': {'table':'FEEDBACK','pk':'FEEDBACK_ID','title':'Feedback','fields':['CUSTOMER_ID','ORDER_ID','NAME','RATING','MESSAGE','STATUS'], 'statuses':['NEW','REVIEWED','RESOLVED']},
 'addresses': {'table':'DELIVERY_ADDRESSES','pk':'ADDRESS_ID','title':'Delivery Addresses','fields':['CUSTOMER_ID','NAME','PHONE','CITY','STATE','PINCODE','IS_DEFAULT'], 'statuses':[]},
 'activity': {'table':'DATA_ACTIVITY_LOG','pk':'ACTIVITY_ID','title':'Activity Log','fields':['TABLE_NAME','RECORD_ID','ACTION_TYPE','OLD_STATUS','NEW_STATUS','CHANGED_AT','CHANGED_BY'], 'statuses':[]},
}

def init_pool():
 global pool
 if pool is None:
  if not all([app.config['ORACLE_USER'], app.config['ORACLE_PASSWORD'], app.config['ORACLE_DSN']]):
   raise RuntimeError('Oracle configuration is missing. Copy .env.example to .env and set credentials.')
  pool=oracledb.create_pool(user=app.config['ORACLE_USER'], password=app.config['ORACLE_PASSWORD'], dsn=app.config['ORACLE_DSN'], min=1, max=5, increment=1)

@contextmanager
def db():
 init_pool(); conn=pool.acquire()
 try: yield conn
 except Exception: conn.rollback(); raise
 finally: pool.release(conn)

def rows(cur):
 cols=[d[0].lower() for d in cur.description]
 return [dict(zip(cols,r)) for r in cur.fetchall()]
def one(sql, binds={}):
 with db() as conn:
  cur=conn.cursor(); cur.execute(sql, binds); r=rows(cur); return r[0] if r else None
def many(sql, binds={}):
 with db() as conn:
  cur=conn.cursor(); cur.execute(sql, binds); return rows(cur)
def execute(sql, binds={}):
 with db() as conn:
  cur=conn.cursor(); cur.execute(sql, binds); conn.commit()
def scalar(sql, binds={}):
 r=one(sql,binds); return next(iter(r.values())) if r else 0
def returned_id(variable):
 value = variable.getvalue()
 return int(value[0] if isinstance(value, (list, tuple)) else value)

def ensure_demo_dashboard_data():
 """Create one linked Oracle demo order so every management module has real data."""
 with db() as conn:
  c=conn.cursor(); c.execute("SELECT CUSTOMER_ID FROM CUSTOMERS WHERE EMAIL='demo.customer@freshbasket.local'"); row=c.fetchone()
  if row: cid=int(row[0])
  else:
   u=c.var(oracledb.NUMBER); c.execute("INSERT INTO USERS(USERNAME,EMAIL,PASSWORD_HASH,USER_TYPE,STATUS) VALUES('demo.customer','demo.customer@freshbasket.local',:h,'CUSTOMER','ACTIVE') RETURNING USER_ID INTO :i",{'h':generate_password_hash('DemoCustomer123!'),'i':u}); user_id=returned_id(u)
   x=c.var(oracledb.NUMBER); c.execute("INSERT INTO CUSTOMERS(USER_ID,FIRST_NAME,LAST_NAME,PHONE,EMAIL,STATUS) VALUES(:u,'Demo','Customer','9876543210','demo.customer@freshbasket.local','ACTIVE') RETURNING CUSTOMER_ID INTO :i",{'u':user_id,'i':x}); cid=returned_id(x)
  c.execute('SELECT ADDRESS_ID FROM DELIVERY_ADDRESSES WHERE CUSTOMER_ID=:c FETCH FIRST 1 ROWS ONLY',{'c':cid}); row=c.fetchone()
  if row: aid=int(row[0])
  else:
   a=c.var(oracledb.NUMBER); c.execute("INSERT INTO DELIVERY_ADDRESSES(CUSTOMER_ID,NAME,PHONE,ADDRESS,CITY,STATE,PINCODE,IS_DEFAULT) VALUES(:c,'Demo Customer','9876543210','12 Market Road','Bengaluru','Karnataka','560001','Y') RETURNING ADDRESS_ID INTO :i",{'c':cid,'i':a}); aid=returned_id(a)
  c.execute('SELECT ORDER_ID FROM ORDERS WHERE CUSTOMER_ID=:c FETCH FIRST 1 ROWS ONLY',{'c':cid})
  if not c.fetchone():
   c.execute("SELECT p.PRODUCT_ID,p.PRODUCT_NAME_ENGLISH,p.PRICE,p.DISCOUNT_PERCENT,p.GST_PERCENT FROM PRODUCTS p JOIN INVENTORY i ON i.PRODUCT_ID=p.PRODUCT_ID WHERE i.AVAILABLE_QUANTITY>0 FETCH FIRST 1 ROWS ONLY"); p=c.fetchone()
   if not p: raise RuntimeError('No in-stock product exists for demo order.')
   pid,pname,price,disc,gstp=p; price=Decimal(str(price)); disc=price*Decimal(str(disc))/100; gst=(price-disc)*Decimal(str(gstp))/100; total=price-disc+gst+Decimal('40')
   o=c.var(oracledb.NUMBER); c.execute("INSERT INTO ORDERS(CUSTOMER_ID,DELIVERY_ADDRESS_ID,SUBTOTAL,DISCOUNT_AMOUNT,GST_AMOUNT,DELIVERY_CHARGE,GRAND_TOTAL,ORDER_STATUS) VALUES(:c,:a,:s,:d,:g,40,:t,'PENDING') RETURNING ORDER_ID INTO :i",{'c':cid,'a':aid,'s':price,'d':disc,'g':gst,'t':total,'i':o}); oid=returned_id(o)
   c.execute('INSERT INTO ORDER_ITEMS(ORDER_ID,PRODUCT_ID,PRODUCT_NAME,QUANTITY,UNIT_PRICE,DISCOUNT_AMOUNT,GST_AMOUNT,ITEM_TOTAL) VALUES(:o,:p,:n,1,:u,:d,:g,:t)',{'o':oid,'p':pid,'n':pname,'u':price,'d':disc,'g':gst,'t':price-disc+gst}); c.execute("INSERT INTO PAYMENTS(ORDER_ID,CUSTOMER_ID,AMOUNT,PAYMENT_METHOD,PAYMENT_STATUS,TRANSACTION_ID) VALUES(:o,:c,:a,'GOOGLE_PAY','PENDING','DEMO-SEED-001')",{'o':oid,'c':cid,'a':total}); c.execute('UPDATE INVENTORY SET AVAILABLE_QUANTITY=AVAILABLE_QUANTITY-1,LAST_UPDATED=SYSTIMESTAMP WHERE PRODUCT_ID=:p',{'p':pid}); c.execute("INSERT INTO REVIEWS(PRODUCT_ID,CUSTOMER_ID,RATING,REVIEW_COMMENT,STATUS) VALUES(:p,:c,5,'Fresh demo product','ACTIVE')",{'p':pid,'c':cid}); c.execute("INSERT INTO FEEDBACK(CUSTOMER_ID,ORDER_ID,NAME,RATING,MESSAGE,STATUS) VALUES(:c,:o,'Demo Customer',5,'Demo feedback record','NEW')",{'c':cid,'o':oid})
  # Keep meaningful live inventory examples for the dashboard filters.
  c.execute("SELECT COUNT(*) FROM INVENTORY WHERE AVAILABLE_QUANTITY=0"); has_out=c.fetchone()[0]
  if not has_out: c.execute("UPDATE INVENTORY SET AVAILABLE_QUANTITY=0,LAST_UPDATED=SYSTIMESTAMP WHERE INVENTORY_ID=(SELECT MIN(INVENTORY_ID) FROM INVENTORY)")
  c.execute("SELECT COUNT(*) FROM INVENTORY WHERE AVAILABLE_QUANTITY>0 AND AVAILABLE_QUANTITY<=MINIMUM_STOCK_LEVEL"); has_low=c.fetchone()[0]
  if not has_low: c.execute("UPDATE INVENTORY SET AVAILABLE_QUANTITY=MINIMUM_STOCK_LEVEL,LAST_UPDATED=SYSTIMESTAMP WHERE INVENTORY_ID=(SELECT MIN(INVENTORY_ID) FROM INVENTORY WHERE AVAILABLE_QUANTITY>0)")
  conn.commit()

@app.template_filter('inr')
def inr(v): return f'₹{Decimal(v or 0):,.2f}'
@app.before_request
def csrf_guard():
 if request.method=='POST' and request.endpoint not in ('login','register'):
  if request.form.get('csrf_token') != session.get('csrf_token'): abort(400)
@app.context_processor
def helpers():
 session.setdefault('csrf_token', secrets.token_urlsafe(24))
 return {'csrf_token':session['csrf_token'], 'now':datetime.now()}

def login_required(role=None):
 def decorator(fn):
  @wraps(fn)
  def wrapped(*a,**k):
   if app.config['DIRECT_DASHBOARD']:
    return fn(*a,**k)
   if not session.get('user_id'): return redirect(url_for('login'))
   if role and session.get('user_type') != role: abort(403)
   return fn(*a,**k)
  return wrapped
 return decorator

@app.route('/')
def index():
 if app.config['DIRECT_DASHBOARD']:
  return redirect(url_for('admin_dashboard'))
 try: products=many("SELECT p.PRODUCT_ID,p.PRODUCT_NAME_ENGLISH,p.PRODUCT_NAME_KANNADA,p.PRICE,p.DISCOUNT_PERCENT,p.IMAGE_PATH,c.CATEGORY_NAME_ENGLISH FROM PRODUCTS p JOIN CATEGORIES c ON c.CATEGORY_ID=p.CATEGORY_ID WHERE p.STATUS='AVAILABLE' FETCH FIRST 12 ROWS ONLY")
 except Exception as e: products=[]; app.logger.warning('Database unavailable: %s',e)
 return render_template('index.html',products=products)

@app.route('/register',methods=['GET','POST'])
def register():
 if request.method=='POST':
  name=request.form.get('name','').strip(); email=request.form.get('email','').strip().lower(); phone=request.form.get('phone','').strip(); pw=request.form.get('password','')
  if not name or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email) or not re.fullmatch(r'\d{10}',phone) or len(pw)<8 or pw!=request.form.get('confirm_password'): flash('Enter valid details; password must be 8+ characters and match.','error'); return render_template('register.html')
  try:
   with db() as conn:
    c=conn.cursor(); uid=c.var(oracledb.NUMBER); c.execute("INSERT INTO USERS(USERNAME,EMAIL,PASSWORD_HASH,USER_TYPE,STATUS) VALUES(:n,:e,:p,'CUSTOMER','ACTIVE') RETURNING USER_ID INTO :id",{'n':email,'e':email,'p':generate_password_hash(pw),'id':uid}); user_id=returned_id(uid); first,*rest=name.split(maxsplit=1); c.execute('INSERT INTO CUSTOMERS(USER_ID,FIRST_NAME,LAST_NAME,PHONE,EMAIL,STATUS) VALUES(:u,:f,:l,:p,:e,\'ACTIVE\')',{'u':user_id,'f':first,'l':rest[0] if rest else '','p':phone,'e':email}); conn.commit()
   flash('Registration successful! Please sign in.','success'); return redirect(url_for('login'))
  except oracledb.IntegrityError: flash('Email already exists.','error')
  except Exception as exc:
   app.logger.exception('Registration failed')
   # Development-only diagnostic: Oracle errors contain no password, and this
   # makes missing table/column/schema problems actionable during setup.
   flash(f'Registration database error: {str(exc)[:250]}','error')
 return render_template('register.html')

@app.route('/login',methods=['GET','POST'])
def login():
 if request.method=='POST':
  identity=request.form.get('identity','').strip(); user=one('SELECT USER_ID,USERNAME,EMAIL,PASSWORD_HASH,USER_TYPE,STATUS FROM USERS WHERE (EMAIL=:x OR USERNAME=:x)',{'x':identity})
  if user and user['status']=='ACTIVE' and check_password_hash(user['password_hash'],request.form.get('password','')):
   session.clear(); session.update(user_id=int(user['user_id']),user_type=user['user_type'],user_name=user['username'],csrf_token=secrets.token_urlsafe(24)); flash('Login successful!','success'); return redirect(url_for('admin_dashboard' if user['user_type']=='ADMIN' else 'customer_dashboard'))
  flash('Invalid credentials or inactive account.','error')
 return render_template('login.html')
@app.route('/logout')
def logout(): session.clear(); flash('You have been logged out.','success'); return redirect(url_for('index'))

@app.route('/admin')
@login_required('ADMIN')
def admin_dashboard():
 stats={}
 try:
  for key,sql in {'customers':'SELECT COUNT(*) FROM CUSTOMERS','admins':'SELECT COUNT(*) FROM ADMINS','categories':'SELECT COUNT(*) FROM CATEGORIES','products':'SELECT COUNT(*) FROM PRODUCTS','low_stock':"SELECT COUNT(*) FROM INVENTORY WHERE AVAILABLE_QUANTITY>0 AND AVAILABLE_QUANTITY<=MINIMUM_STOCK_LEVEL",'out_stock':'SELECT COUNT(*) FROM INVENTORY WHERE AVAILABLE_QUANTITY=0','pending_orders':"SELECT COUNT(*) FROM ORDERS WHERE ORDER_STATUS='PENDING'",'revenue':"SELECT NVL(SUM(GRAND_TOTAL),0) FROM ORDERS WHERE ORDER_STATUS='DELIVERED'"}.items(): stats[key]=scalar(sql)
 except Exception as exc:
  stats={'customers':0,'admins':0,'categories':0,'products':0,'low_stock':0,'out_stock':0,'pending_orders':0,'revenue':0}
  flash(f'Dashboard database error: {str(exc)[:250]}','error')
 return render_template('dashboard_stock.html',stats=stats)

@app.route('/admin/<module>',methods=['GET','POST'])
@login_required('ADMIN')
def admin_module(module):
 if module not in MODULES: abort(404)
 m=MODULES[module]; search=request.args.get('q','').strip(); status=request.args.get('status','').strip()
 sql=f"SELECT * FROM {m['table']}"; clauses=[]; binds={}
 if search: clauses.append("UPPER(TO_CHAR("+m['pk']+")) LIKE :q OR UPPER(TO_CHAR("+m['fields'][0]+")) LIKE :q"); binds['q']='%'+search.upper()+'%'
 if status and m['statuses']: clauses.append(('ORDER_STATUS' if module=='orders' else 'PAYMENT_STATUS' if module=='payments' else 'STATUS')+'=:status'); binds['status']=status
 if clauses: sql+=' WHERE '+' AND '.join(clauses)
 sql+=f' ORDER BY {m["pk"]} DESC FETCH FIRST 100 ROWS ONLY'
 try:
  records=many(sql,binds)
 except Exception as exc:
  records=[]
  flash(f'Module database error: {str(exc)[:250]}','error')
 return render_template('management.html',module=module,m=m,records=records,search=search,status=status)

@app.route('/admin/products/stock/<state>')
@login_required('ADMIN')
def product_stock_view(state):
 if state == 'low': title='Low Stock Products'; condition='i.AVAILABLE_QUANTITY>0 AND i.AVAILABLE_QUANTITY<=i.MINIMUM_STOCK_LEVEL'
 elif state == 'out': title='Out of Stock Products'; condition='i.AVAILABLE_QUANTITY=0'
 else: abort(404)
 records=many(f'''SELECT p.PRODUCT_ID,p.PRODUCT_NAME_ENGLISH,p.UNIT,p.PRICE,i.AVAILABLE_QUANTITY,i.MINIMUM_STOCK_LEVEL,CASE WHEN i.AVAILABLE_QUANTITY=0 THEN 'OUT OF STOCK' ELSE 'LOW STOCK' END AS STOCK_STATUS FROM PRODUCTS p JOIN INVENTORY i ON i.PRODUCT_ID=p.PRODUCT_ID WHERE {condition} ORDER BY p.PRODUCT_NAME_ENGLISH''')
 return render_template('stock_controls.html',title=title,records=records)

@app.route('/admin/inventory/product/<int:product_id>', methods=['POST'])
@login_required('ADMIN')
def update_product_stock(product_id):
 try:
  quantity=Decimal(request.form['quantity']); minimum=Decimal(request.form['minimum_stock'])
  if quantity < 0 or minimum < 0: raise ValueError('Quantities cannot be negative.')
  execute('UPDATE INVENTORY SET AVAILABLE_QUANTITY=:q,MINIMUM_STOCK_LEVEL=:m,LAST_UPDATED=SYSTIMESTAMP WHERE PRODUCT_ID=:p',{'q':quantity,'m':minimum,'p':product_id})
  flash('Inventory updated successfully.','success')
 except Exception as exc: flash(f'Inventory update failed: {str(exc)[:120]}','error')
 return redirect(request.referrer or url_for('admin_module',module='inventory'))

@app.route('/admin/<kind>/add', methods=['GET','POST'])
@login_required('ADMIN')
def add_person(kind):
 if kind not in ('customers','admins'): abort(404)
 if request.method=='POST':
  name=request.form.get('name','').strip(); email=request.form.get('email','').strip().lower(); phone=request.form.get('phone','').strip(); password=request.form.get('password','')
  if not name or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email) or not re.fullmatch(r'\d{10}',phone) or len(password)<8:
   flash('Enter a name, valid email, 10-digit phone, and password of at least 8 characters.','error'); return render_template('person_form.html',kind=kind)
  try:
   with db() as conn:
    c=conn.cursor(); u=c.var(oracledb.NUMBER); user_type='ADMIN' if kind=='admins' else 'CUSTOMER'
    c.execute("INSERT INTO USERS(USERNAME,EMAIL,PASSWORD_HASH,USER_TYPE,STATUS) VALUES(:n,:e,:h,:t,'ACTIVE') RETURNING USER_ID INTO :i",{'n':email,'e':email,'h':generate_password_hash(password),'t':user_type,'i':u}); user_id=returned_id(u)
    if kind=='admins': c.execute("INSERT INTO ADMINS(USER_ID,NAME,PHONE,EMAIL,ROLE,STATUS) VALUES(:u,:n,:p,:e,:r,'ACTIVE')",{'u':user_id,'n':name,'p':phone,'e':email,'r':request.form.get('role','ADMIN')})
    else:
     first,*last=name.split(maxsplit=1); c.execute("INSERT INTO CUSTOMERS(USER_ID,FIRST_NAME,LAST_NAME,PHONE,EMAIL,STATUS) VALUES(:u,:f,:l,:p,:e,'ACTIVE')",{'u':user_id,'f':first,'l':last[0] if last else '','p':phone,'e':email})
    conn.commit()
   flash(f'{kind[:-1].title()} added successfully. Dashboard data refreshed.','success'); return redirect(url_for('admin_module',module=kind))
  except oracledb.IntegrityError: flash('Email or phone already exists.','error')
  except Exception as exc: flash(f'Could not add record: {str(exc)[:150]}','error')
 return render_template('person_form.html',kind=kind)

@app.route('/admin/categories/add', methods=['GET','POST'])
@login_required('ADMIN')
def add_category():
 if request.method=='POST':
  try:
   execute("INSERT INTO CATEGORIES(CATEGORY_NAME_ENGLISH,CATEGORY_NAME_KANNADA,DESCRIPTION,STATUS) VALUES(:n,:n,:d,:s)",{'n':request.form['name'].strip(),'d':request.form.get('description','').strip(),'s':request.form['status']})
   flash('Category added successfully.','success'); return redirect(url_for('admin_module',module='categories'))
  except oracledb.IntegrityError: flash('This category already exists.','error')
  except Exception as exc: flash(f'Could not add category: {str(exc)[:120]}','error')
 return render_template('category_form.html')

@app.route('/admin/products/add', methods=['GET','POST'])
@login_required('ADMIN')
def add_product():
 categories=many("SELECT CATEGORY_ID,CATEGORY_NAME_ENGLISH FROM CATEGORIES WHERE STATUS='ACTIVE' ORDER BY CATEGORY_NAME_ENGLISH")
 if request.method=='POST':
  try:
   with db() as conn:
    c=conn.cursor(); p=c.var(oracledb.NUMBER)
    c.execute("INSERT INTO PRODUCTS(CATEGORY_ID,PRODUCT_NAME_ENGLISH,PRODUCT_NAME_KANNADA,DESCRIPTION,UNIT,PRICE,DISCOUNT_PERCENT,GST_PERCENT,STATUS) VALUES(:c,:n,:n,:d,:u,:p,:di,:g,:s) RETURNING PRODUCT_ID INTO :i",{'c':request.form['category_id'],'n':request.form['name'].strip(),'d':request.form.get('description',''),'u':request.form['unit'],'p':Decimal(request.form['price']),'di':Decimal(request.form.get('discount',0)),'g':Decimal(request.form.get('gst',0)),'s':request.form['status'],'i':p}); c.execute('INSERT INTO INVENTORY(PRODUCT_ID,AVAILABLE_QUANTITY,MINIMUM_STOCK_LEVEL) VALUES(:p,:q,:m)',{'p':returned_id(p),'q':Decimal(request.form['quantity']),'m':5}); conn.commit()
   flash('Product added successfully.','success'); return redirect(url_for('admin_module',module='products'))
  except Exception as exc: flash(f'Could not add product: {str(exc)[:120]}','error')
 return render_template('product_add.html',categories=categories)

@app.route('/admin/<module>/<int:record_id>/status',methods=['POST'])
@login_required('ADMIN')
def change_status(module,record_id):
 if module not in MODULES or not MODULES[module]['statuses']: abort(404)
 col='ORDER_STATUS' if module=='orders' else 'PAYMENT_STATUS' if module=='payments' else 'STATUS'; value=request.form.get('status')
 if value not in MODULES[module]['statuses']: abort(400)
 execute(f'UPDATE {MODULES[module]["table"].split()[0]} SET {col}=:v, UPDATED_AT=SYSTIMESTAMP WHERE {MODULES[module]["pk"]}=:id',{'v':value,'id':record_id}); flash(f'{MODULES[module]["title"]} status changed successfully.','success'); return redirect(url_for('admin_module',module=module))

@app.route('/admin/<module>/<int:record_id>/delete',methods=['POST'])
@login_required('ADMIN')
def delete_record(module,record_id):
 if module not in MODULES or module == 'activity': abort(404)
 try: execute(f'DELETE FROM {MODULES[module]["table"].split()[0]} WHERE {MODULES[module]["pk"]}=:id',{'id':record_id}); flash('Record deleted successfully.','success')
 except oracledb.DatabaseError: flash('Cannot delete this record because it is referenced by other data.','warning')
 return redirect(url_for('admin_module',module=module))

def customer_id(): return int(scalar('SELECT CUSTOMER_ID FROM CUSTOMERS WHERE USER_ID=:u',{'u':session['user_id']}))
@app.route('/shop')
def shop(): return render_template('shop.html',products=many("SELECT p.*,c.CATEGORY_NAME_ENGLISH FROM PRODUCTS p JOIN CATEGORIES c ON c.CATEGORY_ID=p.CATEGORY_ID WHERE p.STATUS='AVAILABLE' ORDER BY p.PRODUCT_NAME_ENGLISH"),categories=many("SELECT * FROM CATEGORIES WHERE STATUS='ACTIVE'"))
@app.route('/customer')
@login_required('CUSTOMER')
def customer_dashboard():
 cid=customer_id(); return render_template('customer_dashboard.html', orders=many('SELECT * FROM ORDERS WHERE CUSTOMER_ID=:id ORDER BY ORDER_ID DESC FETCH FIRST 5 ROWS ONLY',{'id':cid}), cart_count=scalar('SELECT COUNT(*) FROM CART_ITEMS ci JOIN CART c ON c.CART_ID=ci.CART_ID WHERE c.CUSTOMER_ID=:id',{'id':cid}))
@app.route('/cart/add/<int:product_id>',methods=['POST'])
@login_required('CUSTOMER')
def add_cart(product_id):
 cid=customer_id()
 with db() as conn:
  c=conn.cursor(); c.execute('SELECT CART_ID FROM CART WHERE CUSTOMER_ID=:id',{'id':cid}); r=c.fetchone()
  if r: cart=int(r[0])
  else:
   v=c.var(oracledb.NUMBER); c.execute('INSERT INTO CART(CUSTOMER_ID) VALUES(:id) RETURNING CART_ID INTO :v',{'id':cid,'v':v}); cart=returned_id(v)
  c.execute('SELECT PRICE,DISCOUNT_PERCENT,GST_PERCENT FROM PRODUCTS WHERE PRODUCT_ID=:p AND STATUS=\'AVAILABLE\'',{'p':product_id}); p=c.fetchone()
  if not p: flash('Product is unavailable.','error'); return redirect(url_for('shop'))
  price=Decimal(str(p[0])); disc=price*Decimal(str(p[1]))/100; gst=(price-disc)*Decimal(str(p[2]))/100
  c.execute('MERGE INTO CART_ITEMS t USING (SELECT :cart CART_ID,:prod PRODUCT_ID FROM DUAL) s ON (t.CART_ID=s.CART_ID AND t.PRODUCT_ID=s.PRODUCT_ID) WHEN MATCHED THEN UPDATE SET QUANTITY=t.QUANTITY+1, ITEM_TOTAL=(t.QUANTITY+1)*(t.UNIT_PRICE-t.DISCOUNT_AMOUNT+t.GST_AMOUNT) WHEN NOT MATCHED THEN INSERT(CART_ID,PRODUCT_ID,QUANTITY,UNIT_PRICE,DISCOUNT_AMOUNT,GST_AMOUNT,ITEM_TOTAL) VALUES(:cart,:prod,1,:price,:disc,:gst,:total)',{'cart':cart,'prod':product_id,'price':price,'disc':disc,'gst':gst,'total':price-disc+gst}); conn.commit()
 flash('Product added to cart.','success'); return redirect(request.referrer or url_for('shop'))
@app.route('/cart')
@login_required('CUSTOMER')
def cart():
 cid=customer_id(); items=many('SELECT ci.*,p.PRODUCT_NAME_ENGLISH,p.PRODUCT_NAME_KANNADA FROM CART c JOIN CART_ITEMS ci ON ci.CART_ID=c.CART_ID JOIN PRODUCTS p ON p.PRODUCT_ID=ci.PRODUCT_ID WHERE c.CUSTOMER_ID=:id',{'id':cid}); total=sum(Decimal(str(x['item_total'])) for x in items); return render_template('cart.html',items=items,total=total,delivery=Decimal('40') if total else 0)
@app.route('/cart/<int:item_id>',methods=['POST'])
@login_required('CUSTOMER')
def update_cart(item_id):
 q=int(request.form.get('quantity',0)); cid=customer_id()
 if q<1: execute('DELETE FROM CART_ITEMS WHERE CART_ITEM_ID=:i AND CART_ID IN (SELECT CART_ID FROM CART WHERE CUSTOMER_ID=:c)',{'i':item_id,'c':cid})
 else: execute('UPDATE CART_ITEMS SET QUANTITY=:q,ITEM_TOTAL=:q*(UNIT_PRICE-DISCOUNT_AMOUNT+GST_AMOUNT) WHERE CART_ITEM_ID=:i AND CART_ID IN (SELECT CART_ID FROM CART WHERE CUSTOMER_ID=:c)',{'q':q,'i':item_id,'c':cid})
 return redirect(url_for('cart'))

@app.route('/order-copy/<int:product_id>')
def order_copy(product_id):
 product=one('SELECT PRODUCT_ID,PRODUCT_NAME_ENGLISH,UNIT,PRICE,DISCOUNT_PERCENT,GST_PERCENT,STATUS FROM PRODUCTS WHERE PRODUCT_ID=:id',{'id':product_id})
 if not product: abort(404)
 return render_template('order_copy.html',product=product)

@app.route('/payment-preview/<int:product_id>', methods=['POST'])
def payment_preview(product_id):
 product=one('SELECT PRODUCT_ID,PRODUCT_NAME_ENGLISH,PRICE,DISCOUNT_PERCENT,GST_PERCENT FROM PRODUCTS WHERE PRODUCT_ID=:id',{'id':product_id})
 if not product: abort(404)
 quantity=Decimal(request.form.get('quantity','1'))
 if quantity < 1: abort(400)
 name=request.form.get('name','').strip(); phone=request.form.get('phone','').strip(); address=request.form.get('address','').strip()
 if not name or not address or not re.fullmatch(r'\d{10}', phone):
  flash('Enter valid delivery details.','error'); return redirect(url_for('order_copy',product_id=product_id))
 subtotal=Decimal(str(product['price']))*quantity
 discount=subtotal*Decimal(str(product['discount_percent']))/100
 gst=(subtotal-discount)*Decimal(str(product['gst_percent']))/100
 total=subtotal-discount+gst+Decimal('40')
 try:
  with db() as conn:
   c=conn.cursor(); c.execute('SELECT CUSTOMER_ID FROM CUSTOMERS WHERE PHONE=:p',{'p':phone}); row=c.fetchone()
   if row: cid=int(row[0])
   else:
    u=c.var(oracledb.NUMBER); email=f'{phone}@freshbasket.local'; c.execute("INSERT INTO USERS(USERNAME,EMAIL,PASSWORD_HASH,USER_TYPE,STATUS) VALUES(:u,:e,:h,'CUSTOMER','ACTIVE') RETURNING USER_ID INTO :i",{'u':email,'e':email,'h':generate_password_hash(secrets.token_urlsafe(16)),'i':u}); user_id=returned_id(u); z=c.var(oracledb.NUMBER); first,*last=name.split(maxsplit=1); c.execute("INSERT INTO CUSTOMERS(USER_ID,FIRST_NAME,LAST_NAME,PHONE,EMAIL,STATUS) VALUES(:u,:f,:l,:p,:e,'ACTIVE') RETURNING CUSTOMER_ID INTO :i",{'u':user_id,'f':first,'l':last[0] if last else '','p':phone,'e':email,'i':z}); cid=returned_id(z)
   a=c.var(oracledb.NUMBER); c.execute("INSERT INTO DELIVERY_ADDRESSES(CUSTOMER_ID,NAME,PHONE,ADDRESS,CITY,STATE,PINCODE,IS_DEFAULT) VALUES(:c,:n,:p,:a,'Bengaluru','Karnataka','560001','Y') RETURNING ADDRESS_ID INTO :i",{'c':cid,'n':name,'p':phone,'a':address,'i':a}); aid=returned_id(a)
   o=c.var(oracledb.NUMBER); c.execute("INSERT INTO ORDERS(CUSTOMER_ID,DELIVERY_ADDRESS_ID,SUBTOTAL,DISCOUNT_AMOUNT,GST_AMOUNT,DELIVERY_CHARGE,GRAND_TOTAL,ORDER_STATUS) VALUES(:c,:a,:s,:d,:g,40,:t,'PENDING') RETURNING ORDER_ID INTO :i",{'c':cid,'a':aid,'s':subtotal,'d':discount,'g':gst,'t':total,'i':o}); order_id=returned_id(o)
   c.execute('INSERT INTO ORDER_ITEMS(ORDER_ID,PRODUCT_ID,PRODUCT_NAME,QUANTITY,UNIT_PRICE,DISCOUNT_AMOUNT,GST_AMOUNT,ITEM_TOTAL) VALUES(:o,:p,:n,:q,:u,:d,:g,:t)',{'o':order_id,'p':product_id,'n':product['product_name_english'],'q':quantity,'u':product['price'],'d':discount,'g':gst,'t':total-40}); c.execute("INSERT INTO PAYMENTS(ORDER_ID,CUSTOMER_ID,AMOUNT,PAYMENT_METHOD,PAYMENT_STATUS) VALUES(:o,:c,:a,'CASH_ON_DELIVERY','PENDING')",{'o':order_id,'c':cid,'a':total}); c.execute('UPDATE INVENTORY SET AVAILABLE_QUANTITY=AVAILABLE_QUANTITY-:q,LAST_UPDATED=SYSTIMESTAMP WHERE PRODUCT_ID=:p',{'q':quantity,'p':product_id}); conn.commit()
  return redirect(url_for('demo_payment',order_id=order_id))
 except Exception as exc: flash(f'Order error: {str(exc)[:140]}','error'); return redirect(url_for('order_copy',product_id=product_id))

@app.route('/checkout')
@login_required('CUSTOMER')
def checkout():
 cid=customer_id(); addresses=many('SELECT * FROM DELIVERY_ADDRESSES WHERE CUSTOMER_ID=:c ORDER BY IS_DEFAULT DESC',{'c':cid})
 return render_template('checkout.html',addresses=addresses)

@app.route('/payment/demo/<int:order_id>',methods=['GET','POST'])
@login_required('CUSTOMER')
def demo_payment(order_id):
 order=one('SELECT * FROM ORDERS WHERE ORDER_ID=:i',{'i':order_id})
 if not order: abort(404)
 if request.method=='POST':
  method=request.form.get('method')
  if method not in ('GOOGLE_PAY','PHONEPE','CREDIT_CARD','DEBIT_CARD','CASH_ON_DELIVERY'): abort(400)
  # Never accept or persist card number/CVV; this only records a clearly labelled demo reference.
  execute("UPDATE PAYMENTS SET PAYMENT_METHOD=:m,PAYMENT_STATUS='PENDING',TRANSACTION_ID=:t,UPDATED_AT=SYSTIMESTAMP WHERE ORDER_ID=:o",{'m':method,'t':'DEMO-'+secrets.token_hex(6).upper(),'o':order_id})
  flash('Demo payment request recorded. No money has been transferred.','warning'); return redirect(url_for('payment_complete',order_id=order_id))
 return render_template('payment_demo.html',order=order)

@app.route('/payment/complete/<int:order_id>')
def payment_complete(order_id):
 order=one('SELECT ORDER_ID,GRAND_TOTAL FROM ORDERS WHERE ORDER_ID=:o',{'o':order_id})
 if not order: abort(404)
 return render_template('payment_complete.html',order=order)

@app.route('/invoice/<int:order_id>')
@login_required()
def invoice(order_id):
 order=one('SELECT o.*,c.FIRST_NAME,c.LAST_NAME,c.EMAIL,c.PHONE FROM ORDERS o JOIN CUSTOMERS c ON c.CUSTOMER_ID=o.CUSTOMER_ID WHERE o.ORDER_ID=:i',{'i':order_id})
 if not order or (session.get('user_type')=='CUSTOMER' and int(order['customer_id']) != customer_id()): abort(404)
 filename=f'invoice_{order_id}.pdf'; path=app.config['INVOICE_DIR']/filename
 if not path.exists():
  from reportlab.lib.pagesizes import A4
  from reportlab.pdfgen import canvas
  app.config['INVOICE_DIR'].mkdir(exist_ok=True); pdf=canvas.Canvas(str(path),pagesize=A4); y=800; pdf.setFont('Helvetica-Bold',16); pdf.drawString(50,y,'FreshBasket Grocery Store — Invoice'); y-=30; pdf.setFont('Helvetica',10); pdf.drawString(50,y,f'Invoice / Order: #{order_id}'); y-=16; pdf.drawString(50,y,f"Customer: {order['first_name']} {order['last_name']}"); y-=28
  for item in many('SELECT PRODUCT_NAME,QUANTITY,UNIT_PRICE,DISCOUNT_AMOUNT,GST_AMOUNT,ITEM_TOTAL FROM ORDER_ITEMS WHERE ORDER_ID=:i',{'i':order_id}): pdf.drawString(50,y,f"{item['product_name']}  x{item['quantity']}  ₹{item['item_total']}"); y-=16
  y-=15; pdf.drawString(50,y,f"Grand Total: ₹{order['grand_total']}"); pdf.save()
 return send_from_directory(app.config['INVOICE_DIR'],filename,as_attachment=True)

@app.errorhandler(Exception)
def safe_error(e):
 if isinstance(e, (oracledb.DatabaseError,RuntimeError)):
  app.logger.exception('Application database error'); return render_template('error.html',message='The database is unavailable. Check Oracle configuration and schema.'),503
 raise e
if __name__=='__main__': app.run(debug=os.getenv('FLASK_DEBUG','false').lower()=='true')
