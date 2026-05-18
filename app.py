from flask import Flask, render_template, jsonify, request
import pandas as pd
import numpy as np
import os
import pyodbc
from datetime import datetime

app = Flask(__name__)

# Database configuration from your Node.js script
DB_CONFIG = {
    'server': '10.227.73.20\\SQLEXPRESS',
    'database': 'Automation',
    'username': 'NuwanSa',
    'password': 'nUw@2029'
}

def get_db_connection():
    conn_str = (
        f"DRIVER={{SQL Server}};"
        f"SERVER={DB_CONFIG['server']};"
        f"DATABASE={DB_CONFIG['database']};"
        f"UID={DB_CONFIG['username']};"
        f"PWD={DB_CONFIG['password']};"
        f"TrustServerCertificate=yes;"
    )
    return pyodbc.connect(conn_str)

def load_and_process_data():
    try:
        conn = get_db_connection()
        # Querying only what we need for the dashboard
        # Note: We use SearchName as Plant and No for machine identification
        # We also need RunTime if available, or we might need to calculate it if not in this table
        # Based on your CSV logic, we used 'RunTime'
        query = """
            SELECT 
                [No], 
                [PostingDate], 
                [RunTime], 
                [SearchName] AS [Plant]
            FROM [dbo].[ProdData]
        """
        df = pd.read_sql(query, conn)
        conn.close()
    except Exception as e:
        print(f"Database Error: {e}")
        return pd.DataFrame(), {}

    if df.empty:
        return pd.DataFrame(), {}
    
    df['Plant'] = df['Plant'].fillna('Unknown')
    
    # Filter out specific FCC machines
    exclude_fcc = ['FCC001', 'FCC002', 'FCC003', 'FCC004']
    df = df[~((df['Plant'] == 'FCC') & (df['No'].isin(exclude_fcc)))]
    
    df['PostingDate'] = pd.to_datetime(df['PostingDate'])
    
    # 1. Determine Total Machines per Plant (Capacity)
    plant_capacity = df.groupby('Plant')['No'].nunique().to_dict()
    
    # 2. Daily aggregation per Machine
    machine_daily = df.groupby(['Plant', 'No', df['PostingDate'].dt.date]).agg({
        'RunTime': 'sum'
    }).reset_index()
    
    # 3. Plant Daily Stats
    plant_daily = machine_daily.groupby(['Plant', 'PostingDate']).agg(
        active_machines=('RunTime', lambda x: (x > 0).sum()),
        high_util_machines=('RunTime', lambda x: (x > 1080).sum())
    ).reset_index()
    
    # Calculate Percentages
    plant_daily['capacity'] = plant_daily['Plant'].map(plant_capacity)
    plant_daily['active_rate'] = (plant_daily['active_machines'] / plant_daily['capacity'] * 100).round(2)
    plant_daily['efficiency_rate'] = (plant_daily['high_util_machines'] / plant_daily['active_machines'] * 100).fillna(0).round(2)
    
    return plant_daily, plant_capacity

# Cache the processed data (Initial Load)
data_cache, plant_capacity_map = load_and_process_data()

@app.route('/')
def index():
    # Re-fetch data on page load to ensure it's fresh, or use a refresh strategy
    global data_cache, plant_capacity_map
    data_cache, plant_capacity_map = load_and_process_data()
    
    if data_cache.empty:
        return "No data found in the database. Please check your SQL Server connection."
        
    data_cache['PostingDate'] = pd.to_datetime(data_cache['PostingDate'])
    months = data_cache['PostingDate'].dt.strftime('%Y-%m').unique().tolist()
    months.sort(reverse=True)
    
    plants = sorted(data_cache['Plant'].unique().tolist())
    
    return render_template('index.html', months=months, plants=plants)

@app.route('/api/data')
def get_data():
    selected_month = request.args.get('month')
    df = data_cache.copy()
    df['PostingDate'] = pd.to_datetime(df['PostingDate'])
    df['MonthStr'] = df['PostingDate'].dt.strftime('%Y-%m')
    
    filtered_df = df[df['MonthStr'] == selected_month]
    
    if filtered_df.empty:
        return jsonify({'heatmap1': {}, 'heatmap2': {}})
    
    # Pivot all required metrics
    pivot1_z = filtered_df.pivot(index='Plant', columns='PostingDate', values='active_rate').fillna(0)
    pivot1_count = filtered_df.pivot(index='Plant', columns='PostingDate', values='active_machines').fillna(0)
    pivot1_cap = filtered_df.pivot(index='Plant', columns='PostingDate', values='capacity').fillna(0)
    
    pivot2_z = filtered_df.pivot(index='Plant', columns='PostingDate', values='efficiency_rate').fillna(0)
    pivot2_count = filtered_df.pivot(index='Plant', columns='PostingDate', values='high_util_machines').fillna(0)
    pivot2_active = filtered_df.pivot(index='Plant', columns='PostingDate', values='active_machines').fillna(0)
    
    dates = [d.strftime('%Y-%m-%d') for d in pivot1_z.columns]
    plants = pivot1_z.index.tolist()
    
    return jsonify({
        'heatmap1': {
            'x': dates,
            'y': plants,
            'z': pivot1_z.values.tolist(),
            'counts': pivot1_count.values.tolist(),
            'capacity': pivot1_cap.values.tolist()
        },
        'heatmap2': {
            'x': dates,
            'y': plants,
            'z': pivot2_z.values.tolist(),
            'counts': pivot2_count.values.tolist(),
            'active': pivot2_active.values.tolist()
        }
    })

if __name__ == '__main__':
    # You can change the port here to run multiple apps
    # For example, use port 5001 for this instance
    port = int(os.environ.get('PORT', 5001))
    app.run(debug=True, host='0.0.0.0', port=port)
