from flask import render_template, jsonify
from flask_login import login_required, current_user
from datetime import datetime, timedelta

def add_analytics_routes(app, mongo):
    @app.route('/analytics')
    @login_required
    def analytics():
        if current_user.is_admin:
            # Admin sees all data
            total_requests = mongo.db.asset_requests.count_documents({})
            pending_requests = mongo.db.asset_requests.count_documents({'status': 'Pending'})
            approved_requests = mongo.db.asset_requests.count_documents({'status': 'Approved'})
            disapproved_requests = mongo.db.asset_requests.count_documents({'status': 'Disapproved'})
            
            # Get requests by department
            pipeline = [
                {'$group': {'_id': '$department', 'count': {'$sum': 1}}},
                {'$sort': {'count': -1}}
            ]
            dept_data = list(mongo.db.asset_requests.aggregate(pipeline))
            
            # Get requests by asset type
            pipeline = [
                {'$group': {'_id': '$asset_type', 'count': {'$sum': 1}}},
                {'$sort': {'count': -1}}
            ]
            asset_type_data = list(mongo.db.asset_requests.aggregate(pipeline))
            
            # Get monthly trends (last 6 months)
            six_months_ago = datetime.utcnow() - timedelta(days=180)
            pipeline = [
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
            monthly_data = list(mongo.db.asset_requests.aggregate(pipeline))
            
        else:
            # User sees only their data
            user_filter = {'user_id': current_user.id}
            total_requests = mongo.db.asset_requests.count_documents(user_filter)
            pending_requests = mongo.db.asset_requests.count_documents({**user_filter, 'status': 'Pending'})
            approved_requests = mongo.db.asset_requests.count_documents({**user_filter, 'status': 'Approved'})
            disapproved_requests = mongo.db.asset_requests.count_documents({**user_filter, 'status': 'Disapproved'})
            
            # Get user's requests by asset type
            pipeline = [
                {'$match': user_filter},
                {'$group': {'_id': '$asset_type', 'count': {'$sum': 1}}},
                {'$sort': {'count': -1}}
            ]
            asset_type_data = list(mongo.db.asset_requests.aggregate(pipeline))
            
            # Get user's monthly trends (last 6 months)
            six_months_ago = datetime.utcnow() - timedelta(days=180)
            pipeline = [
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
            monthly_data = list(mongo.db.asset_requests.aggregate(pipeline))
            dept_data = []  # Users don't see department data
        
        return render_template('analytics.html',
                             total_requests=total_requests,
                             pending_requests=pending_requests,
                             approved_requests=approved_requests,
                             disapproved_requests=disapproved_requests,
                             dept_data=dept_data,
                             asset_type_data=asset_type_data,
                             monthly_data=monthly_data)
