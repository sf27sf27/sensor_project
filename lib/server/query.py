"""
FastAPI application for querying sensor readings.
Handles GET requests for reading sensor data.

Entry point: api_server_query.py
"""
from fastapi import FastAPI, Depends, Query, HTTPException, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List
from datetime import datetime
import os

from lib.server.models import (
    get_db,
    ReadingORM,
    ReadingResponse,
    LatestReadingResponse,
    WeatherORM,
    LatestWeatherResponse
)

# Latest reading per device. A GROUP BY device_id scans every row (~10 s at
# 3M+ rows), so instead this walks idx_readings_device_ts one device at a time
# (a "loose index scan"), which takes ~100 ms no matter how big the table gets.
# Ordering by (device_id, ts_utc DESC) with a range condition on device_id means
# only that composite index can serve it; see sql/001_idx_readings_device_ts.sql.
LATEST_PER_DEVICE_SQL = text("""
    WITH RECURSIVE latest AS (
        (SELECT r.id, r.device_id
           FROM sensor_project.readings r
          ORDER BY r.device_id, r.ts_utc DESC
          LIMIT 1)
        UNION ALL
        SELECT n.id, n.device_id
          FROM latest l
         CROSS JOIN LATERAL (
               SELECT r.id, r.device_id
                 FROM sensor_project.readings r
                WHERE r.device_id > l.device_id
                ORDER BY r.device_id, r.ts_utc DESC
                LIMIT 1
         ) n
    )
    SELECT r.id, r.device_id, r.ts_local, r.ts_utc, r.payload
      FROM latest l
      JOIN sensor_project.readings r ON r.id = l.id
     ORDER BY r.device_id
""")


# API Key configuration
api_key_header = APIKeyHeader(name="X-API-Key", description="API Key for authentication")


def verify_api_key(api_key: str = Security(api_key_header)):
    """Verify the API key from the request header"""
    valid_api_key = os.getenv("API_KEY")
    if not valid_api_key:
        raise HTTPException(status_code=500, detail="API_KEY not configured on server")
    if api_key != valid_api_key:
        raise HTTPException(status_code=403, detail="Invalid API Key")
    return api_key


# FastAPI app for read operations
app = FastAPI(
    title="Sensor Readings API - Query",
    version="1.0.0",
    description="Query and retrieve sensor readings from the database",
    openapi_tags=[
        {"name": "Readings", "description": "Sensor reading operations"},
        {"name": "Weather", "description": "Weather data operations"}
    ]
)


@app.get("/readings", response_model=List[ReadingResponse], tags=["Readings"])
def fetch_readings(
    start_date: str = Query(..., description="Start date in format YYYY-MM-DD HH:MM:SS"),
    end_date: str = Query(..., description="End date in format YYYY-MM-DD HH:MM:SS"),
    db: Session = Depends(get_db),
    api_key: str = Depends(verify_api_key)
):
    """Fetch readings within a date range based on ts_utc"""
    try:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d %H:%M:%S")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Date format must be YYYY-MM-DD HH:MM:SS"
        )
    
    return db.query(ReadingORM).filter(
        ReadingORM.ts_utc >= start_dt,
        ReadingORM.ts_utc <= end_dt
    ).all()


@app.get("/readings/latest", response_model=List[LatestReadingResponse], tags=["Readings"])
def fetch_latest_reading(
    db: Session = Depends(get_db),
    api_key: str = Depends(verify_api_key)
):
    """Fetch the most recent reading per device_id based on ts_utc"""
    latest = db.execute(LATEST_PER_DEVICE_SQL).all()
    
    if not latest:
        raise HTTPException(
            status_code=404,
            detail="No readings found in the database"
        )
    
    return latest


@app.get("/weather/latest", response_model=LatestWeatherResponse, tags=["Weather"])
def fetch_latest_weather(
    db: Session = Depends(get_db),
    api_key: str = Depends(verify_api_key)
):
    """Fetch the most recent weather record based on date"""
    latest = db.query(WeatherORM).order_by(
        WeatherORM.date.desc()
    ).first()
    
    if not latest:
        raise HTTPException(
            status_code=404,
            detail="No weather data found in the database"
        )
    
    # Convert Celsius to Fahrenheit
    temperature_f = (latest.temperature_2m * 9/5) + 32
    
    return LatestWeatherResponse(
        id=latest.id,
        date=latest.date,
        temperature_2m=latest.temperature_2m,
        temperature_2m_f=round(temperature_f, 2),
        date_local=latest.date_local
    )
