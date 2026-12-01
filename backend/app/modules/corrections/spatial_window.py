"""Conservative spherical bounds before the exact great-circle distance check."""

import math
from typing import Any

from sqlalchemy import and_, or_


def spatial_window(
    latitude: Any, longitude: Any, lat: float, lon: float, radius: float
) -> Any:
    angle = radius / 6371000
    delta_lat = math.degrees(angle) + 1e-9
    bounds = latitude.between(lat - delta_lat, lat + delta_lat)
    if lat - delta_lat <= -90 or lat + delta_lat >= 90:
        return bounds
    delta_lon = (
        math.degrees(math.asin(min(1.0, math.sin(angle) / math.cos(math.radians(lat)))))
        + 1e-9
    )
    low, high = lon - delta_lon, lon + delta_lon
    if low < -180:
        longitude_bounds = or_(longitude >= low + 360, longitude <= high)
    elif high > 180:
        longitude_bounds = or_(longitude >= low, longitude <= high - 360)
    else:
        longitude_bounds = longitude.between(low, high)
    return and_(bounds, longitude_bounds)
