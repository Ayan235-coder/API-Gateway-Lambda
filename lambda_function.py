import json
import urllib.request
import urllib.parse
import urllib.error
import os
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read())


def describe_weather_code(code):
    descriptions = {
        0: "clear sky",
        1: "mainly clear",
        2: "partly cloudy",
        3: "overcast",
        45: "fog",
        48: "depositing rime fog",
        51: "light drizzle",
        53: "moderate drizzle",
        55: "dense drizzle",
        56: "light freezing drizzle",
        57: "dense freezing drizzle",
        61: "slight rain",
        63: "moderate rain",
        65: "heavy rain",
        66: "light freezing rain",
        67: "heavy freezing rain",
        71: "slight snow fall",
        73: "moderate snow fall",
        75: "heavy snow fall",
        77: "snow grains",
        80: "slight rain showers",
        81: "moderate rain showers",
        82: "violent rain showers",
        85: "slight snow showers",
        86: "heavy snow showers",
        95: "thunderstorm",
        96: "thunderstorm with slight hail",
        99: "thunderstorm with heavy hail"
    }
    return descriptions.get(code, "weather conditions")


def lambda_handler(event, context):

    try:
        # Accept either a city search or coordinates from browser geolocation.
        params = event.get("queryStringParameters") or {}
        city = params.get("city")

        api_key = os.environ.get("WEATHER_API_KEY")

        if not api_key:
            raise RuntimeError("API key not configured")

        latitude = params.get("lat")
        longitude = params.get("lon")
        if latitude is not None or longitude is not None:
            try:
                lat = float(latitude)
                lon = float(longitude)
            except (TypeError, ValueError):
                return {
                    "statusCode": 400,
                    "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({
                        "error": "Valid latitude and longitude are required"
                    })
                }

            if (
                not math.isfinite(lat)
                or not math.isfinite(lon)
                or not -90 <= lat <= 90
                or not -180 <= lon <= 180
            ):
                return {
                    "statusCode": 400,
                    "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({
                        "error": "Valid latitude and longitude are required"
                    })
                }
        else:
            if not city or not city.strip():
                return {
                    "statusCode": 400,
                    "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({
                        "error": "City name is required"
                    })
                }

            # Convert city name into latitude and longitude.
            geo_params = urllib.parse.urlencode({
                "q": city.strip(),
                "limit": 1,
                "appid": api_key
            })

            geo_url = (
                "https://api.openweathermap.org/geo/1.0/direct?"
                + geo_params
            )

            with urllib.request.urlopen(geo_url, timeout=10) as response:
                locations = json.loads(response.read())

            if not locations:
                return {
                    "statusCode": 404,
                    "headers": {"Content-Type": "application/json"},
                    "body": json.dumps({
                        "error": "City not found"
                    })
                }

            lat = locations[0]["lat"]
            lon = locations[0]["lon"]

        # Fetch current weather and forecast concurrently using coordinates.
        weather_params = urllib.parse.urlencode({
            "lat": lat,
            "lon": lon,
            "appid": api_key,
            "units": "metric"
        })
        weather_url = (
            "https://api.openweathermap.org/data/2.5/weather?"
            + weather_params
        )
        forecast_url = (
            "https://api.openweathermap.org/data/2.5/forecast?"
            + weather_params
        )
        daily_params = urllib.parse.urlencode({
            "latitude": lat,
            "longitude": lon,
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "relative_humidity_2m_mean,wind_speed_10m_max,"
                "precipitation_probability_max"
            ),
            "forecast_days": 10,
            "timezone": "auto",
            "wind_speed_unit": "ms"
        })
        daily_url = (
            "https://api.open-meteo.com/v1/forecast?"
            + daily_params
        )

        with ThreadPoolExecutor(max_workers=3) as executor:
            current_future = executor.submit(fetch_json, weather_url)
            forecast_future = executor.submit(fetch_json, forecast_url)
            daily_future = executor.submit(fetch_json, daily_url)
            current_data = current_future.result()
            forecast_data = forecast_future.result()
            daily_data = daily_future.result()["daily"]

        hourly_forecast = [
            {
                "dt": entry["dt"],
                "temp": entry["main"]["temp"],
                "pop": entry.get("pop", 0),
                "icon": entry["weather"][0]["icon"],
                "description": entry["weather"][0]["description"]
            }
            for entry in forecast_data["list"][:10]
        ]

        daily_forecast = []
        for index, forecast_date in enumerate(daily_data["time"]):
            daily_forecast.append({
                "date": forecast_date,
                "dayName": datetime.strptime(
                    forecast_date, "%Y-%m-%d"
                ).strftime("%A"),
                "description": describe_weather_code(
                    daily_data["weather_code"][index]
                ),
                "tempMin": daily_data["temperature_2m_min"][index],
                "tempMax": daily_data["temperature_2m_max"][index],
                "humidity": daily_data["relative_humidity_2m_mean"][index],
                "wind_speed": daily_data["wind_speed_10m_max"][index],
                "pop": daily_data["precipitation_probability_max"][index]
            })

        result = {
            "current": {
                "city": current_data["name"],
                "country": current_data["sys"]["country"],
                "temperature": current_data["main"]["temp"],
                "feels_like": current_data["main"]["feels_like"],
                "humidity": current_data["main"]["humidity"],
                "weather": current_data["weather"][0]["description"],
                "icon": current_data["weather"][0]["icon"],
                "wind_speed": current_data["wind"]["speed"],
                "visibility": current_data.get("visibility"),
                "pressure": current_data["main"]["pressure"],
                "sunrise": current_data["sys"].get("sunrise"),
                "sunset": current_data["sys"].get("sunset"),
                "timezone": current_data.get("timezone", 0),
                "dt": current_data.get("dt"),
                "latitude": lat,
                "longitude": lon
            },
            "hourly": hourly_forecast,
            "forecast": daily_forecast
        }

        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(result)
        }

    except urllib.error.HTTPError as error:

        status = 401 if error.code in (401, 403) else 502

        return {
            "statusCode": status,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "error": "Weather service request failed"
            })
        }

    except Exception:

        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "error": "Internal server error"
            })
        }