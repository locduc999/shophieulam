import streamlit as st
from datetime import datetime, timedelta
import os
import pandas as pd

# Import thư viện Database
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, ForeignKey, Text, func
from sqlalchemy.orm import sessionmaker, declarative_base, relationship, joinedload 

# Import thư viện Cloudinary
import cloudinary
from cloudinary.uploader import upload
from cloudinary.api import delete_resources # Cần cho việc xóa file

# ---------- Database setup - Định nghĩa các Model ----------
Base = declarative_base()

class Product(Base):
    __tablename__ = 'products'
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    price = Column(Float, default=0.0)
    cost_price = Column(Float, default=0.0) 
    stock = Column(Integer, default=0)
    # image_path LÀ URL CỦA CLOUDINARY
    image_path = Column(String, default='') 
    notes = Column(Text, default='')

class Order(Base):
    __tablename__ = 'orders'
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    total = Column(Float, default=0.0)
    items = relationship('OrderItem', back_populates='order', cascade='all, delete-orphan')

class OrderItem(Base):
    __tablename__ = 'order_items'
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey('orders.id'))
    product_id = Column(Integer, ForeignKey('products.id'))
    qty = Column(Integer, default=1)
    price = Column(Float, default=0.0)
    cost_price = Column(Float, default=0.0)
    product = relationship('Product')
    order = relationship('Order', back_populates='items')

class StockMovement(Base):
    __tablename__ = 'stock_movements'
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey('products.id'))
    change = Column(Integer)
    reason = Column(String)
    timestamp = Column(DateTime, default=datetime.utcnow)
    product = relationship('Product')


# ---------- Database connection (PostgreSQL/RENDER) ----------

# Tên key bí mật (sẽ dùng trong Streamlit Secrets)
CONNECTION_SECRET_KEY = "DB_CONNECTION_URL"

# Hàm kết nối và tạo engine, dùng cache để chỉ chạy 1 lần
@st.cache_resource(ttl=3600)
def get_remote_engine():
    if CONNECTION_SECRET_KEY not in st.secrets:
        st.error(f"Lỗi: Không tìm thấy key '{CONNECTION_SECRET_KEY}' trong Streamlit Secrets. Vui lòng kiểm tra lại cấu hình Render.")
        st.stop()
    
    db_url = st.secrets[CONNECTION_SECRET_KEY]
    try:
        if 'sslmode' not in db_url:
            separator = '&' if '?' in db_url else '?'
            db_url += f"{separator}sslmode=require"
            
        engine = create_engine(db_url, pool_pre_ping=True)
        return engine
    except Exception as e:
        st.error(f"Lỗi: Không thể tạo Database Engine. Lỗi chi tiết: {e}")
        st.stop()

def initialize_database(engine):
    with st.spinner("Đang kết nối và kiểm tra Database..."):
        try:
            Base.metadata.create_all(engine)
            st.success("✅ Kết nối Database Render thành công và các bảng đã được tạo.")
        except Exception as e:
            st.error(f"❌ Lỗi khi khởi tạo bảng database: {e}")
            st.stop()

engine = get_remote_engine()
initialize_database(engine)
SessionLocal = sessionmaker(bind=engine)


# ---------- CLOUDINARY CONFIGURATION ----------
@st.cache_resource
def configure_cloudinary():
    # Kiểm tra tất cả các key cần thiết
    required_keys = ['CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET']
    if any(key not in st.secrets for key in required_keys):
        st.warning("⚠️ Thiếu cấu hình Cloudinary trong Secrets. Ảnh sẽ KHÔNG được lưu bền vững.")
        return False
        
    try:
        config = cloudinary.config(
            cloud_name=st.secrets['CLOUDINARY_CLOUD_NAME'],
            api_key=st.secrets['CLOUDINARY_API_KEY'],
            api_secret=st.secrets['CLOUDINARY_API_SECRET'],
            secure=True
        )
        # st.success("✅ Cấu hình Cloudinary thành công.")
        return config
    except Exception as e:
        st.error(f"❌ Lỗi cấu hình Cloudinary: {e}")
        return False

# Khởi tạo Cloudinary Config 
configure_cloudinary()


# ---------- Caching Helpers - Tải dữ liệu ----------
@st.cache_data
def load_products():
    with SessionLocal() as session:
        return session.query(Product).all()
        
@st.cache_data
def load_orders():
    with SessionLocal() as session:
        return session.query(Order).options(
            joinedload(Order.items).joinedload(OrderItem.product) 
        ).order_by(Order.created_at.desc()).all()

@st.cache_data
def load_stock_movements():
    with SessionLocal() as session:
        return session.query(StockMovement).options(joinedload(StockMovement.product)).order_by(StockMovement.timestamp.desc()).all()

def clear_data_cache():
    """Xóa cache sau khi thực hiện thay đổi vào DB."""
    load_products.clear()
    load_orders.clear()
    load_stock_movements.clear()


# ---------- Database Helper Functions - Logic nghiệp vụ ----------

def extract_public_id(url):
    """Hàm hỗ trợ lấy Public ID Cloudinary từ URL."""
    if not url: return None
    try:
        # Tách phần shop_manager_products/filename.ext
        parts = url.split('/shop_manager_products/')
        if len(parts) > 1:
            # Lấy tên file (loại bỏ phần mở rộng .jpg/.png)
            filename = parts[1]
            return f"shop_manager_products/{os.path.splitext(filename)[0]}"
        return None
    except:
        return None


def add_product(name, price, cost_price, stock, notes='', image_file=None):
    img_url = ''
    
    if image_file:
        file_bytes = image_file.getvalue()
        file_extension = os.path.splitext(image_file.name)[1]
        local_filename = f"{name.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d%H%M%S')}{file_extension}"
        local_path = os.path.join("images", local_filename)

        # 1. LƯU ẢNH CỤC BỘ (Backup cho Local PC)
        try:
            os.makedirs("images", exist_ok=True)
            with open(local_path, "wb") as f:
                f.write(file_bytes)
            st.toast(f"✅ Đã lưu ảnh cục bộ: {local_path}")
        except Exception as e:
            st.warning(f"❌ Cảnh báo: Lỗi khi lưu ảnh cục bộ: {e}")
            
        # 2. TẢI ẢNH LÊN CLOUDINARY (Lưu bền vững cho Cloud App)
        if configure_cloudinary():
            try:
                upload_result = upload(file_bytes, folder="shop_manager_products")
                img_url = upload_result['secure_url']
                st.toast("✅ Đã tải ảnh lên Cloudinary!")
            except Exception as e:
                st.error(f"❌ Lỗi: Không thể tải ảnh lên Cloudinary. Ảnh sẽ KHÔNG hiển thị trên Cloud App.")
                img_url = '' 
            
    # 3. LƯU DATABASE (LUÔN LƯU URL Cloudinary)
    with SessionLocal() as session:
        p = Product(name=name, price=price, cost_price=cost_price, stock=stock, notes=notes, image_path=img_url)
        session.add(p)
        session.flush() 
        add_stock_movement(p.id, stock, 'Initial / Import', commit=False, session=session)
        
        product_id = p.id
        product_name = p.name

        session.commit()
        return product_id, product_name


def update_product(product_id, name, price, cost_price, notes, image_file=None, remove_image=False):
    
    with SessionLocal() as session:
        p = session.get(Product, product_id)
        if not p:
            raise ValueError(f"Sản phẩm id={product_id} không tồn tại")
        
        old_image_url = p.image_path
        
        # --- 1. Xử lý Xóa ảnh Cũ ---
        if remove_image and old_image_url and configure_cloudinary():
            public_id_to_delete = extract_public_id(old_image_url)
            if public_id_to_delete:
                try:
                    delete_resources(public_id_to_delete, resource_type="image")
                    st.toast("✅ Đã xóa ảnh cũ trên Cloudinary!")
                except:
                    pass
            p.image_path = '' # Xóa URL trong DB
        
        # --- 2. Xử lý Tải ảnh MỚI ---
        if image_file:
            file_bytes = image_file.getvalue()
            
            # Xóa ảnh Cloudinary cũ nếu chưa bị xóa ở bước 1 (khi upload mới)
            if old_image_url and not remove_image and configure_cloudinary():
                 public_id_to_delete = extract_public_id(old_image_url)
                 if public_id_to_delete:
                    try:
                        delete_resources(public_id_to_delete, resource_type="image")
                    except:
                        pass
            
            # 2a. Lưu cục bộ (Backup)
            try:
                file_extension = os.path.splitext(image_file.name)[1]
                local_filename = f"{name.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d%H%M%S')}{file_extension}"
                local_path = os.path.join("images", local_filename)

                os.makedirs("images", exist_ok=True)
                with open(local_path, "wb") as f:
                    f.write(file_bytes)
                st.toast(f"✅ Đã lưu ảnh cục bộ mới: {local_path}")
            except:
                st.warning(f"❌ Cảnh báo: Lỗi khi lưu ảnh cục bộ mới.")

            # 2b. Tải lên Cloudinary
            if configure_cloudinary():
                try:
                    upload_result = upload(file_bytes, folder="shop_manager_products")
                    p.image_path = upload_result['secure_url'] # Cập nhật URL mới vào DB
                    st.toast("✅ Đã tải ảnh mới lên Cloudinary!")
                except Exception as e:
                    st.error(f"❌ Lỗi: Không thể tải ảnh mới lên Cloudinary.")
                
        # --- 3. Cập nhật các trường dữ liệu ---
        p.name = name
        p.price = price
        p.cost_price = cost_price
        p.notes = notes
                
        session.commit()
        return p.id, p.name

def add_stock_movement(product_id, change, reason='manual', commit=True, session=None):
    if session is None:
        session = SessionLocal()
        close_session = True
    else:
        close_session = False
        
    try:
        m = StockMovement(product_id=product_id, change=change, reason=reason, timestamp=datetime.utcnow())
        p = session.get(Product, product_id)
        if p:
            p.stock = (p.stock or 0) + change
            session.add(m)
        else:
            raise ValueError(f"Sản phẩm id={product_id} không tồn tại")
        
        if commit:
            session.commit()
        return m
    finally:
        if close_session:
            session.close()

def create_order(items):
    with SessionLocal() as session:
        total = 0.0
        
        for it in items:
            p = session.get(Product, it['product_id'])
            if not p:
                raise ValueError(f"Sản phẩm id={it['product_id']} không tồn tại")
            if p.stock < it['qty']:
                raise ValueError(f"Không đủ tồn cho **{p.name}** (còn **{p.stock}**, cần **{it['qty']}**)")

        o = Order(created_at=datetime.utcnow(), total=0.0)
        session.add(o)
        session.flush() 

        for it in items:
            p = session.get(Product, it['product_id'])
            
            oi = OrderItem(
                order_id=o.id, 
                product_id=p.id, 
                qty=it['qty'], 
                price=p.price,
                cost_price=p.cost_price 
            )
            session.add(oi)
            
            p.stock -= it['qty']
            total += p.price * it['qty']
            
            sm = StockMovement(product_id=p.id, change=-it['qty'], reason='Sale', timestamp=datetime.utcnow())
            session.add(sm)
            
        o.total = total 
        order_id = o.id
        order_total = o.total
        
        session.commit()
        return order_id, order_total


# ---------- Streamlit UI ----------
st.set_page_config(page_title='Shop Manager', layout='wide')
st.title('👗 Shop Manager - Final Version')

menu = st.sidebar.selectbox('Chức năng', ['Dashboard', 'Sản phẩm', 'Đơn hàng (POS)', 'Nhập kho', 'Thống kê & Báo cáo', 'Xuất dữ liệu'])

# --- Dashboard ---
if menu == 'Dashboard':
    st.header('📈 Dashboard')
    products = load_products()
    orders = load_orders()
    total_products = len(products)
    total_orders = len(orders)
    total_stock = sum([p.stock for p in products])
    
    col1, col2, col3 = st.columns(3)
    col1.metric('Tổng sản phẩm', total_products)
    col2.metric('Tổng đơn hàng', total_orders)
    col3.metric('Tổng tồn kho', total_stock)
    
    st.caption('Dữ liệu được lưu vĩnh viễn trên PostgreSQL/Render. Ảnh được lưu trên Cloudinary (và backup cục bộ).')

# --- Quản lý Sản phẩm ---
elif menu == 'Sản phẩm':
    st.header('📦 Quản lý sản phẩm')
    
    if 'editing_product_id' not in st.session_state:
        st.session_state.editing_product_id = None
        
    products = load_products()
    products_dict = {p.id: p for p in products}
    
    p_to_edit = products_dict.get(st.session_state.editing_product_id)

    # --- CHỈNH SỬA SẢN PHẨM ---
    if p_to_edit and st.session_state.editing_product_id is not None:
        
        st.subheader(f"✏️ Chỉnh sửa sản phẩm: **{p_to_edit.name}** (ID: {p_to_edit.id})")
        
        with st.form('edit_product_form', clear_on_submit=False):
            name = st.text_input('Tên sản phẩm', value=p_to_edit.name, key='edit_name')
            
            col_p, col_c = st.columns(2)
            with col_p:
                price = st.number_input('Giá Bán', value=float(p_to_edit.price), step=1000.0, key='edit_price')
            with col_c:
                cost_price = st.number_input('Giá Nhập (Cost Price)', value=float(p_to_edit.cost_price), step=1000.0, key='edit_cost_price')
                
            notes = st.text_area('Ghi chú', value=p_to_edit.notes or '', key='edit_notes')
            
            # Image Handling
            st.markdown('**Quản lý Ảnh**')
            current_image = p_to_edit.image_path
            
            if current_image and current_image.startswith('http'):
                st.image(current_image, width=100)
                remove_image = st.checkbox('Xóa ảnh hiện tại?', key='remove_img')
            else:
                remove_image = False
            
            new_image_file = st.file_uploader('Tải lên ảnh MỚI (sẽ thay thế ảnh cũ)', type=['jpg','jpeg','png'], key='new_image_file')

            col_btn1, col_btn2 = st.columns([1, 4])
            with col_btn1:
                submitted = st.form_submit_button('💾 Lưu thay đổi', type='primary')
            with col_btn2:
                if st.form_submit_button('❌ Hủy bỏ'):
                    st.session_state.editing_product_id = None
                    st.rerun() 
            
            if submitted:
                if not name:
                    st.error('Cần tên sản phẩm')
                elif price < cost_price:
                    st.error('Giá bán phải lớn hơn hoặc bằng Giá nhập.')
                else:
                    try:
                        product_id, product_name = update_product(
                            p_to_edit.id, 
                            name, 
                            price, 
                            cost_price, 
                            notes, 
                            new_image_file, 
                            remove_image
                        )
                        st.session_state.editing_product_id = None
                        st.success(f'✅ Đã cập nhật **{product_name}** | ID: **{product_id}**')
                        clear_data_cache()
                        st.rerun() 
                        
                    except Exception as e:
                        st.error(f"Lỗi khi cập nhật sản phẩm: {e}")
        
        st.markdown('---')
    
    # --- THÊM SẢN PHẨM MỚI ---
    with st.expander('➕ Thêm sản phẩm mới'):
        with st.form('add_product'):
            name = st.text_input('Tên sản phẩm')
            col_p, col_c = st.columns(2)
            with col_p:
                price = st.number_input('Giá Bán', value=0.0, step=1000.0)
            with col_c:
                cost_price = st.number_input('Giá Nhập (Cost Price)', value=0.0, step=1000.0)
                
            stock = st.number_input('Tồn ban đầu', min_value=0, value=0)
            notes = st.text_area('Ghi chú')
            image_file = st.file_uploader('Ảnh sản phẩm', type=['jpg','jpeg','png'])
            submitted = st.form_submit_button('Thêm')
            
            if submitted:
                if not name:
                    st.error('Cần tên sản phẩm')
                elif price < cost_price:
                    st.error('Giá bán phải lớn hơn hoặc bằng Giá nhập.')
                else:
                    try:
                        product_id, product_name = add_product(name, price, cost_price, int(stock), notes, image_file)
                        
                        st.success(f'✅ Đã thêm **{product_name}** | ID: **{product_id}**')
                        clear_data_cache()
                        st.rerun() 
                        
                    except Exception as e:
                        st.error(f"Lỗi khi thêm sản phẩm: {e}")

    # --- DANH SÁCH SẢN PHẨM ---
    st.subheader('Danh sách sản phẩm hiện tại')
    
    if products:
        
        header_cols = st.columns([1, 1, 2, 2, 1, 1, 1]) 
        header_cols[0].markdown('**Ảnh**')
        header_cols[1].markdown('**ID**')
        header_cols[2].markdown('**Tên sản phẩm**')
        header_cols[3].markdown('**Giá (Bán/Nhập)**')
        header_cols[4].markdown('**Tồn kho**')
        header_cols[5].markdown('**Ghi chú**')
        header_cols[6].markdown('**Thao tác**')

        st.markdown('---') 
        
        for p in products:
            cols = st.columns([1, 1, 2, 2, 1, 1, 1])
            
            with cols[0]:
                # Hiển thị ảnh từ URL Cloudinary
                if p.image_path and p.image_path.startswith('http'):
                    st.image(p.image_path, width=60)
                else:
                    st.write('🖼️')
                    
            cols[1].write(p.id)
            cols[2].write(p.name)
            
            cols[3].markdown(f"**Bán:** {p.price:,.0f} VND <br> **Nhập:** {p.cost_price:,.0f} VND", unsafe_allow_html=True)
            
            stock_display = f"**{p.stock}**" if p.stock > 10 else f"**:red[{p.stock}]**"
            cols[4].markdown(stock_display)

            cols[5].write(p.notes[:30] + '...' if len(p.notes or '') > 30 else p.notes)
            
            with cols[6]:
                st.button(
                    '✏️ Sửa', 
                    key=f'edit_btn_{p.id}', 
                    on_click=lambda pid=p.id: st.session_state.update(editing_product_id=pid), 
                    disabled=(st.session_state.editing_product_id is not None)
                )

            st.markdown('---') 

    else:
        st.info('Chưa có sản phẩm nào được thêm.')

# --- Các phần khác (Đơn hàng, Nhập kho, Thống kê, Xuất dữ liệu) giữ nguyên logic ---
# ... (Để đảm bảo tính đầy đủ, bạn cần sao chép các phần còn lại từ code trước đó của bạn)
# ...
# --- Đơn hàng (POS) ---
elif menu == 'Đơn hàng (POS)':
    st.header('🛒 POS - Tạo đơn bán')
    # ... (code POS)

# --- Nhập kho ---
elif menu == 'Nhập kho':
    st.header('➕ Nhập/Xuất kho (Stock Movement)')
    # ... (code Nhập kho)

# --- Thống kê & Báo cáo ---
elif menu == 'Thống kê & Báo cáo':
    st.header('📊 Thống kê & Báo cáo Bán hàng')
    # ... (code Thống kê)

# --- Xuất dữ liệu ---
elif menu == 'Xuất dữ liệu':
    st.header('💾 Xuất Log & Báo cáo')
    # ... (code Xuất dữ liệu)