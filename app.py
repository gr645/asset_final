from flask import Flask, render_template, request, redirect, url_for, flash, send_file
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_pymongo import PyMongo
from datetime import datetime, timedelta
import pandas as pd
import os
from bson.objectid import ObjectId
import re
import pytz

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-here'

# Set IST timezone
IST = pytz.timezone('Asia/Kolkata')

def get_ist_time():
    """Get current time in IST"""
    return datetime.now(IST)

def get_ist_time_naive():
    """Get current time in IST as naive datetime (for MongoDB storage)"""
    return datetime.now(IST).replace(tzinfo=None)

# MongoDB connection
try:
    app.config['MONGO_URI'] = 'mongodb://127.0.0.1:27017/asset_management'
    mongo = PyMongo(app)
    mongo.db.command('ping')
    print("Successfully connected to MongoDB!")
except Exception as e:
    print(f"Error connecting to MongoDB: {str(e)}")
    raise e

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

class User(UserMixin):
    def __init__(self, user_data):
        self.id = str(user_data['_id'])
        self.username = user_data['username']
        self.password = user_data['password']
        self.email = user_data.get('email', '')
        self.is_admin = user_data.get('is_admin', False)
        self.department = user_data.get('department', '')

@login_manager.user_loader
def load_user(user_id):
    user_data = mongo.db.users.find_one({'_id': ObjectId(user_id)})
    if user_data:
        return User(user_data)
    return None

def validate_email(email):
    pattern = r'^[^\s@]+@[^\s@]+\.[^\s@]+$'
    return re.match(pattern, email) is not None

def validate_password(password):
    if len(password) < 8:
        return False, "Password must be at least 8 characters long"
    if not re.search(r'[A-Z]', password):
        return False, "Password must contain at least one uppercase letter"
    if not re.search(r'[a-z]', password):
        return False, "Password must contain at least one lowercase letter"
    if not re.search(r'[0-9]', password):
        return False, "Password must contain at least one number"
    return True, "Password is valid"

def get_inventory_total(asset_type):
    inventory = mongo.db.inventory.find_one({'asset_type': asset_type})
    return inventory.get('total', 0) if inventory else 0

def get_available_inventory(asset_type):
    inventory = mongo.db.inventory.find_one({'asset_type': asset_type})
    if not inventory:
        return 0
    
    approved_count = mongo.db.asset_requests.count_documents({
        'asset_type': asset_type,
        'status': 'Approved',
        'returned': {'$ne': True}  # Only count non-returned assets
    })
    
    return inventory.get('total', 0) - approved_count

def log_to_excel(request_id, user_id, asset_type, justification, status, admin_comment):
    log_file = 'asset_requests_log.xlsx'
    timestamp = get_ist_time().strftime('%Y-%m-%d %H:%M:%S IST')
    
    new_data = {
        'Request ID': [str(request_id)],
        'User ID': [str(user_id)],
        'Asset Type': [asset_type],
        'Justification': [justification],
        'Status': [status],
        'Admin Comment': [admin_comment],
        'Timestamp': [timestamp]
    }
    
    df_new = pd.DataFrame(new_data)
    
    if os.path.exists(log_file):
        df_existing = pd.read_excel(log_file)
        df_updated = pd.concat([df_existing, df_new], ignore_index=True)
    else:
        df_updated = df_new
    
    df_updated.to_excel(log_file, index=False)

def check_low_inventory_alerts():
    """Check for low inventory and create alerts"""
    inventory_items = list(mongo.db.inventory.find())
    alerts = []
    
    for item in inventory_items:
        available = get_available_inventory(item['asset_type'])
        threshold = 10  # Fixed threshold of 10 as requested
        
        if available <= threshold:
            # Check if alert already exists for this asset type
            existing_alert = mongo.db.inventory_alerts.find_one({
                'asset_type': item['asset_type'],
                'resolved': False
            })
            
            if not existing_alert:
                alert = {
                    'asset_type': item['asset_type'],
                    'available_quantity': available,
                    'threshold': threshold,
                    'created_at': get_ist_time_naive(),
                    'resolved': False,
                    'message': f"RESTOCK {item['asset_type'].upper()}, ONLY {available} LEFT"
                }
                mongo.db.inventory_alerts.insert_one(alert)
                alerts.append(alert)
    
    return alerts

def get_active_alerts():
    """Get all active inventory alerts"""
    return list(mongo.db.inventory_alerts.find({'resolved': False}).sort('created_at', -1))

# Add template filter for IST time formatting
@app.template_filter('ist_format')
def ist_format_filter(dt):
    """Format datetime to IST string"""
    if dt is None:
        return 'N/A'
    
    # If it's a naive datetime, assume it's already in IST
    if dt.tzinfo is None:
        return dt.strftime('%Y-%m-%d %H:%M:%S IST')
    
    # If it has timezone info, convert to IST
    ist_dt = dt.astimezone(IST)
    return ist_dt.strftime('%Y-%m-%d %H:%M:%S IST')

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        is_admin = request.form.get('is_admin') == 'true'
        
        print(f"\nLogin attempt - Username: {username}, Is Admin: {is_admin}")
        
        user_data = mongo.db.users.find_one({'username': username})
        
        if not user_data:
            print(f"No user found with username: {username}")
            flash('Username not found', 'error')
            return render_template('login.html')
        
        print(f"Found user: {user_data}")
        
        if is_admin:
            if not user_data.get('is_admin', False):
                print("User is not an admin")
                flash('Invalid admin credentials', 'error')
                return render_template('login.html')
        else:
            if user_data.get('is_admin', False):
                print("Admin trying to use regular login")
                flash('Please use admin login form', 'error')
                return render_template('login.html')
        
        if user_data['password'] == password:
            print("Password correct, logging in")
            user = User(user_data)
            login_user(user)
            return redirect(url_for('dashboard'))
        
        print("Invalid password")
        flash('Invalid password', 'error')
    return render_template('login.html')

@app.route('/analytics')
@login_required
def analytics():
    print(f"\n=== ANALYTICS DEBUG ===")
    print(f"User: {current_user.username}, Admin: {current_user.is_admin}")
    
    if current_user.is_admin:
        # Admin sees all data
        total_requests = mongo.db.asset_requests.count_documents({})
        pending_requests = mongo.db.asset_requests.count_documents({'status': 'Pending'})
        approved_requests = mongo.db.asset_requests.count_documents({'status': 'Approved'})
        disapproved_requests = mongo.db.asset_requests.count_documents({'status': 'Disapproved'})
        
        print(f"Total: {total_requests}, Pending: {pending_requests}, Approved: {approved_requests}, Disapproved: {disapproved_requests}")
        
        # Get requests by department
        dept_pipeline = [
            {'$group': {'_id': '$department', 'count': {'$sum': 1}}},
            {'$sort': {'count': -1}}
        ]
        dept_data = list(mongo.db.asset_requests.aggregate(dept_pipeline))
        print(f"Department data: {dept_data}")
        
        # Get requests by asset type
        asset_pipeline = [
            {'$group': {'_id': '$asset_type', 'count': {'$sum': 1}}},
            {'$sort': {'count': -1}}
        ]
        asset_type_data = list(mongo.db.asset_requests.aggregate(asset_pipeline))
        print(f"Asset type data: {asset_type_data}")
        
        # Get monthly trends (last 6 months)
        six_months_ago = get_ist_time_naive() - timedelta(days=180)
        monthly_pipeline = [
            {'$match': {'created_at': {'$gte': six_months_ago}}},
            {'$group': {
                '_id': {
                    'year': {'$year': '$created_at'},
                    'month': {'$month': '$created_at'},
                    'status': '$status'
                },
                'count': {'$sum': 1}
            }},
            {'$sort': {'_id.year': 1, '_id.month': 1}}
        ]
        monthly_data = list(mongo.db.asset_requests.aggregate(monthly_pipeline))
        print(f"Monthly data: {monthly_data}")
        
        # Get requests by user (Admin Only)
        user_pipeline = [
            {'$group': {'_id': '$username', 'count': {'$sum': 1}}},
            {'$sort': {'count': -1}},
            {'$limit': 10}
        ]
        user_requests_data = list(mongo.db.asset_requests.aggregate(user_pipeline))
        print(f"User requests data: {user_requests_data}")
        
        # Get inventory chart data (Available vs Approved)
        inventory_items = list(mongo.db.inventory.find())
        inventory_chart_data = []
        for item in inventory_items:
            approved_count = mongo.db.asset_requests.count_documents({
                'asset_type': item['asset_type'],
                'status': 'Approved'
            })
            available = max(0, item['total'] - approved_count)
            inventory_chart_data.append({
                'asset_type': item['asset_type'],
                'available': available,
                'approved': approved_count
            })
        print(f"Inventory chart data: {inventory_chart_data}")
        
    else:
        # User sees only their data
        user_filter = {'user_id': current_user.id}
        total_requests = mongo.db.asset_requests.count_documents(user_filter)
        pending_requests = mongo.db.asset_requests.count_documents({**user_filter, 'status': 'Pending'})
        approved_requests = mongo.db.asset_requests.count_documents({**user_filter, 'status': 'Approved'})
        disapproved_requests = mongo.db.asset_requests.count_documents({**user_filter, 'status': 'Disapproved'})
        
        print(f"User Total: {total_requests}, Pending: {pending_requests}, Approved: {approved_requests}, Disapproved: {disapproved_requests}")
        
        # Get user's requests by asset type
        asset_pipeline = [
            {'$match': user_filter},
            {'$group': {'_id': '$asset_type', 'count': {'$sum': 1}}},
            {'$sort': {'count': -1}}
        ]
        asset_type_data = list(mongo.db.asset_requests.aggregate(asset_pipeline))
        print(f"User asset type data: {asset_type_data}")
        
        # Get user's monthly trends (last 6 months)
        six_months_ago = get_ist_time_naive() - timedelta(days=180)
        monthly_pipeline = [
            {'$match': {**user_filter, 'created_at': {'$gte': six_months_ago}}},
            {'$group': {
                '_id': {
                    'year': {'$year': '$created_at'},
                    'month': {'$month': '$created_at'},
                    'status': '$status'
                },
                'count': {'$sum': 1}
            }},
            {'$sort': {'_id.year': 1, '_id.month': 1}}
        ]
        monthly_data = list(mongo.db.asset_requests.aggregate(monthly_pipeline))
        print(f"User monthly data: {monthly_data}")
        
        dept_data = []
        user_requests_data = []
        inventory_chart_data = []
    
    print("=== END ANALYTICS DEBUG ===\n")
    
    return render_template('analytics.html',
                         total_requests=total_requests,
                         pending_requests=pending_requests,
                         approved_requests=approved_requests,
                         disapproved_requests=disapproved_requests,
                         dept_data=dept_data,
                         asset_type_data=asset_type_data,
                         monthly_data=monthly_data,
                         user_requests_data=user_requests_data,
                         inventory_chart_data=inventory_chart_data)

@app.route('/dashboard')
@login_required
def dashboard():
    if current_user.is_admin:
        # Check for low inventory alerts
        check_low_inventory_alerts()
        active_alerts = get_active_alerts()
        
        requests = list(mongo.db.asset_requests.find().sort('created_at', -1))
        total_requests = mongo.db.asset_requests.count_documents({})
        pending_requests = mongo.db.asset_requests.count_documents({'status': 'Pending'})
        approved_requests = mongo.db.asset_requests.count_documents({'status': 'Approved'})
        disapproved_requests = mongo.db.asset_requests.count_documents({'status': 'Disapproved'})
        recent_requests = list(mongo.db.asset_requests.find().sort('created_at', -1).limit(5))
        
        inventory_status = {}
        asset_types_in_requests = mongo.db.asset_requests.distinct('asset_type')
        asset_types_in_inventory = mongo.db.inventory.distinct('asset_type')
        all_asset_types = list(set(asset_types_in_requests + asset_types_in_inventory))

        for asset_type in all_asset_types:
             inventory_status[asset_type] = get_available_inventory(asset_type)

    else:
        active_alerts = []
        requests = list(mongo.db.asset_requests.find({'user_id': current_user.id}).sort('created_at', -1))
        total_requests = mongo.db.asset_requests.count_documents({'user_id': current_user.id})
        pending_requests = mongo.db.asset_requests.count_documents({'user_id': current_user.id, 'status': 'Pending'})
        approved_requests = mongo.db.asset_requests.count_documents({'user_id': current_user.id, 'status': 'Approved'})
        disapproved_requests = mongo.db.asset_requests.count_documents({'user_id': current_user.id, 'status': 'Disapproved'})
        recent_requests = list(mongo.db.asset_requests.find({'user_id': current_user.id}).sort('created_at', -1).limit(5))
        
        inventory_status = {}
        asset_types_in_user_requests = mongo.db.asset_requests.distinct('asset_type', {'user_id': current_user.id})
        for asset_type in asset_types_in_user_requests:
             inventory_status[asset_type] = get_available_inventory(asset_type)

    return render_template('dashboard.html',
                           requests=requests,
                           inventory_status=inventory_status,
                           total_requests=total_requests,
                           pending_requests=pending_requests,
                           approved_requests=approved_requests,
                           disapproved_requests=disapproved_requests,
                           recent_requests=recent_requests,
                           active_alerts=active_alerts,
                           get_inventory_total=get_inventory_total)

@app.route('/submit_request', methods=['GET', 'POST'])
@login_required
def submit_request():
    if request.method == 'POST':
        asset_type = request.form.get('asset_type')
        justification = request.form.get('justification')
        
        available = get_available_inventory(asset_type)
        if available <= 0:
            flash('Sorry, this asset is currently out of stock')
            return render_template('submit_request.html')
        
        # Store current IST time as naive datetime
        current_time = get_ist_time_naive()
        
        new_request = {
            'user_id': current_user.id,
            'username': current_user.username,
            'department': current_user.department,
            'asset_type': asset_type,
            'justification': justification,
            'status': 'Pending',
            'created_at': current_time,
            'updated_at': current_time,
            'admin_comment': '',
            'returned': False
        }
        
        mongo.db.asset_requests.insert_one(new_request)
        flash('Request submitted successfully')
        return redirect(url_for('dashboard'))
        
    available_asset_types = [item['asset_type'] for item in mongo.db.inventory.find({}, {'asset_type': 1})]
    available_asset_types.sort()

    return render_template('submit_request.html', available_asset_types=available_asset_types)

@app.route('/review_request/<request_id>', methods=['POST'])
@login_required
def review_request(request_id):
    if not current_user.is_admin:
        return redirect(url_for('dashboard'))
    
    request_obj = mongo.db.asset_requests.find_one({'_id': ObjectId(request_id)})
    if not request_obj:
        flash('Request not found')
        return redirect(url_for('dashboard'))
    
    action = request.form.get('action')
    admin_comment = request.form.get('admin_comment', '')
    
    if action == 'approve' and request_obj['status'] == 'Pending':
        available = get_available_inventory(request_obj['asset_type'])
        if available <= 0:
            flash('Cannot approve: No inventory available')
            return redirect(url_for('dashboard'))
    
    status = 'Approved' if action == 'approve' else 'Disapproved'
    
    if request_obj['status'] == 'Pending':
        # Update with current IST time
        current_time = get_ist_time_naive()
        
        mongo.db.asset_requests.update_one(
            {'_id': ObjectId(request_id)},
            {
                '$set': {
                    'status': status,
                    'admin_comment': admin_comment,
                    'updated_at': current_time
                }
            }
        )
    
        log_to_excel(
            request_id,
            request_obj['user_id'],
            request_obj['asset_type'],
            request_obj['justification'],
            status,
            admin_comment
        )
    else:
        flash(f"Request {request_obj['status'].lower()} already. Cannot change status.")
    
    flash(f'Request {action}d successfully')
    return redirect(url_for('dashboard'))

@app.route('/manage_inventory', methods=['GET', 'POST'])
@login_required
def manage_inventory():
    if not current_user.is_admin:
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        asset_type = request.form.get('asset_type')
        additional_quantity = int(request.form.get('total', 0))  # renamed from 'total' to 'additional_quantity'
        low_stock_threshold = int(request.form.get('low_stock_threshold', 5))
        
        if not asset_type or additional_quantity < 0:
            flash('Invalid input')
            return redirect(url_for('manage_inventory'))

        existing_inventory = mongo.db.inventory.find_one({'asset_type': asset_type})
        if existing_inventory:
            new_total = existing_inventory['total'] + additional_quantity
        else:
            new_total = additional_quantity

        mongo.db.inventory.update_one(
            {'asset_type': asset_type},
            {
                '$set': {'total': new_total, 'low_stock_threshold': low_stock_threshold}
            },
            upsert=True
        )
        flash(f'Added {additional_quantity} units to {asset_type}. New total: {new_total}')  # updated flash message
        return redirect(url_for('manage_inventory'))
    
    inventory = list(mongo.db.inventory.find())
    asset_types_in_requests = mongo.db.asset_requests.distinct('asset_type')
    all_asset_types = sorted(list(set([item['asset_type'] for item in inventory] + asset_types_in_requests)))

    inventory_display = []
    for item in inventory:
        available = get_available_inventory(item['asset_type'])
        inventory_display.append({
            'asset_type': item['asset_type'],
            'total': item['total'],
            'available': available,
            'allocated': item['total'] - available,
            'low_stock_threshold': item.get('low_stock_threshold', 5)
        })

    return render_template('manage_inventory.html', 
                         inventory=inventory_display, 
                         all_asset_types=all_asset_types, 
                         get_available_inventory=get_available_inventory)

@app.route('/return_management')
@login_required
def return_management():
    if not current_user.is_admin:
        return redirect(url_for('dashboard'))
    
    # Get all approved assets that haven't been returned
    approved_assets = list(mongo.db.asset_requests.find({
        'status': 'Approved',
        'returned': {'$ne': True}
    }).sort('created_at', -1))
    
    # Get return history
    returned_assets = list(mongo.db.asset_requests.find({
        'returned': True
    }).sort('return_date', -1).limit(20))
    
    return render_template('return_management.html',
                         approved_assets=approved_assets,
                         returned_assets=returned_assets)

@app.route('/mark_returned/<request_id>', methods=['POST'])
@login_required
def mark_returned(request_id):
    if not current_user.is_admin:
        return redirect(url_for('dashboard'))
    
    return_condition = request.form.get('return_condition', 'Good')
    return_notes = request.form.get('return_notes', '')
    
    mongo.db.asset_requests.update_one(
        {'_id': ObjectId(request_id)},
        {
            '$set': {
                'returned': True,
                'return_date': get_ist_time_naive(),
                'return_condition': return_condition,
                'return_notes': return_notes,
                'returned_by_admin': current_user.username
            }
        }
    )
    
    flash('Asset marked as returned successfully')
    return redirect(url_for('return_management'))

@app.route('/asset_booking')
@login_required
def asset_booking():
    available_asset_types = [item['asset_type'] for item in mongo.db.inventory.find({}, {'asset_type': 1})]
    available_asset_types.sort()
    
    # Get user's bookings
    user_bookings = list(mongo.db.asset_bookings.find({
        'user_id': current_user.id
    }).sort('created_at', -1))
    
    # Get all bookings if admin
    if current_user.is_admin:
        all_bookings = list(mongo.db.asset_bookings.find().sort('created_at', -1))
    else:
        all_bookings = []
    
    return render_template('asset_booking.html',
                         available_asset_types=available_asset_types,
                         user_bookings=user_bookings,
                         all_bookings=all_bookings)

@app.route('/create_booking', methods=['POST'])
@login_required
def create_booking():
    asset_type = request.form.get('asset_type')
    start_date_str = request.form.get('start_date')
    end_date_str = request.form.get('end_date')
    purpose = request.form.get('purpose')
    
    try:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        
        if start_date >= end_date:
            flash('End date must be after start date')
            return redirect(url_for('asset_booking'))
        
        if start_date < datetime.now().replace(hour=0, minute=0, second=0, microsecond=0):
            flash('Start date cannot be in the past')
            return redirect(url_for('asset_booking'))
        
        # Check availability for the requested period
        conflicting_bookings = mongo.db.asset_bookings.count_documents({
            'asset_type': asset_type,
            'status': 'Active',
            '$or': [
                {'start_date': {'$lte': end_date}, 'end_date': {'$gte': start_date}}
            ]
        })
        
        available_inventory = get_available_inventory(asset_type)
        if conflicting_bookings >= available_inventory:
            flash('Asset not available for the requested dates')
            return redirect(url_for('asset_booking'))
        
        booking = {
            'user_id': current_user.id,
            'username': current_user.username,
            'department': current_user.department,
            'asset_type': asset_type,
            'start_date': start_date,
            'end_date': end_date,
            'purpose': purpose,
            'status': 'Active',
            'created_at': get_ist_time_naive()
        }
        
        mongo.db.asset_bookings.insert_one(booking)
        flash('Booking created successfully')
        
    except ValueError:
        flash('Invalid date format')
    
    return redirect(url_for('asset_booking'))

@app.route('/cancel_booking/<booking_id>')
@login_required
def cancel_booking(booking_id):
    booking = mongo.db.asset_bookings.find_one({'_id': ObjectId(booking_id)})
    
    if not booking:
        flash('Booking not found')
        return redirect(url_for('asset_booking'))
    
    # Users can only cancel their own bookings, admins can cancel any
    if booking['user_id'] != current_user.id and not current_user.is_admin:
        flash('Unauthorized')
        return redirect(url_for('asset_booking'))
    
    mongo.db.asset_bookings.update_one(
        {'_id': ObjectId(booking_id)},
        {'$set': {'status': 'Cancelled', 'cancelled_at': get_ist_time_naive()}}
    )
    
    flash('Booking cancelled successfully')
    return redirect(url_for('asset_booking'))

@app.route('/resolve_alert/<alert_id>')
@login_required
def resolve_alert(alert_id):
    if not current_user.is_admin:
        return redirect(url_for('dashboard'))
    
    mongo.db.inventory_alerts.update_one(
        {'_id': ObjectId(alert_id)},
        {
            '$set': {
                'resolved': True,
                'resolved_at': get_ist_time_naive(),
                'resolved_by': current_user.username
            }
        }
    )
    
    flash('Alert resolved')
    return redirect(url_for('dashboard'))

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/generate_report')
@login_required
def generate_report():
    if not current_user.is_admin:
        flash('Unauthorized access', 'error')
        return redirect(url_for('dashboard'))

    requests_data = list(mongo.db.asset_requests.find({}))

    if not requests_data:
        flash('No asset requests found to generate report.', 'info')
        return redirect(url_for('dashboard'))

    processed_data = []
    for req in requests_data:
        processed_data.append({
            'Request ID': str(req.get('_id', '')),
            'User ID': req.get('user_id', ''),
            'Username': req.get('username', ''),
            'Department': req.get('department', ''),
            'Asset Type': req.get('asset_type', ''),
            'Justification': req.get('justification', ''),
            'Status': req.get('status', ''),
            'Admin Comment': req.get('admin_comment', ''),
            'Created At (IST)': req.get('created_at').strftime('%Y-%m-%d %H:%M:%S IST') if req.get('created_at') else '',
            'Updated At (IST)': req.get('updated_at').strftime('%Y-%m-%d %H:%M:%S IST') if req.get('updated_at') else '',
        })

    df = pd.DataFrame(processed_data)
    excel_file = 'asset_requests_report.xlsx'
    df.to_excel(excel_file, index=False)

    return send_file(excel_file, as_attachment=True)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        email = request.form.get('email')
        department = request.form.get('department')

        if not username or not password or not email or not department:
            flash('All fields are required', 'error')
            return render_template('login.html')

        if not validate_email(email):
            flash('Please enter a valid email address', 'error')
            return render_template('login.html')

        is_valid, message = validate_password(password)
        if not is_valid:
            flash(message, 'error')
            return render_template('login.html')

        if mongo.db.users.find_one({'username': username}):
            flash('Username already exists', 'error')
            return render_template('login.html')

        if mongo.db.users.find_one({'email': email}):
            flash('Email already registered', 'error')
            return render_template('login.html')

        mongo.db.users.insert_one({
            'username': username,
            'password': password,
            'email': email,
            'is_admin': False,
            'department': department
        })
        
        flash('Registration successful! Please log in.', 'success')
        return redirect(url_for('login'))
    
    return render_template('login.html')

@app.route('/return_asset/<request_id>', methods=['POST'])
@login_required
def return_asset(request_id):
    if not current_user.is_admin:
        return redirect(url_for('dashboard'))
    
    request_obj = mongo.db.asset_requests.find_one({'_id': ObjectId(request_id)})
    if not request_obj or request_obj['status'] != 'Approved':
        flash('Invalid request or request not approved')
        return redirect(url_for('dashboard'))
    
    if request_obj.get('returned'):
        flash('Asset already marked as returned')
        return redirect(url_for('dashboard'))
    
    return_condition = request.form.get('return_condition', 'Good')
    return_notes = request.form.get('return_notes', '')
    current_time = get_ist_time_naive()
    
    # Update the request to mark as returned
    mongo.db.asset_requests.update_one(
        {'_id': ObjectId(request_id)},
        {
            '$set': {
                'returned': True,
                'return_date': current_time,
                'return_condition': return_condition,
                'return_notes': return_notes,
                'returned_by_admin': current_user.username
            }
        }
    )
    
    return_record = {
        'request_id': request_id,
        'user_id': request_obj['user_id'],
        'username': request_obj['username'],
        'department': request_obj['department'],
        'asset_type': request_obj['asset_type'],
        'return_date': current_time,
        'return_condition': return_condition,
        'return_notes': return_notes,
        'returned_by_admin': current_user.username,
        'original_request_date': request_obj['created_at'],
        'approved_date': request_obj.get('updated_at')
    }
    
    mongo.db.returns.insert_one(return_record)
    
    flash('Asset marked as returned successfully')
    return redirect(url_for('dashboard'))

if __name__ == '__main__':
    print("\n=== CHECKING EXISTING USERS ===")
    existing_users = list(mongo.db.users.find({}))
    
    if existing_users:
        print("Found existing users:")
        for user in existing_users:
            print(f"Username: {user['username']}, Password: {user['password']}, Admin: {user.get('is_admin', False)}")
    else:
        print("No users found. Creating initial users...")
        mongo.db.users.insert_many([
            {
                'username': 'admin',
                'password': 'admin123',
                'email': 'admin@company.com',
                'is_admin': True,
                'department': 'IT'
            },
            {
                'username': 'employee',
                'password': 'employee123',
                'email': 'employee@company.com',
                'is_admin': False,
                'department': 'IT'
            }
        ])
        print("Initial users created:")
        print("Admin: admin / admin123")
        print("Employee: employee / employee123")
    
    print(f"\nCurrent IST Time: {get_ist_time().strftime('%Y-%m-%d %H:%M:%S IST')}")
    print(f"Existing data in MongoDB:")
    print(f"Users: {mongo.db.users.count_documents({})}")
    print(f"Asset Requests: {mongo.db.asset_requests.count_documents({})}")
    print(f"Inventory Items: {mongo.db.inventory.count_documents({})}")
    print(f"Returns: {mongo.db.returns.count_documents({})}")
    print(f"Inventory Alerts: {mongo.db.inventory_alerts.count_documents({})}")
    
    app.run(debug=True, port=5100)
