from collections import defaultdict
from html import escape
import json
import math

EARTH_RADIUS_METERS = 6_371_008.8
METERS_PER_SECOND_TO_MPH = 2.2369362921
ASSUMED_SAMPLE_INTERVAL_SECONDS = 0.1
# High enough to keep normal GPS jitter, low enough to reject teleport spikes.
MAX_REASONABLE_IMPLIED_SPEED_MPH = 500

class GPSPoint:
    def __init__(self, lat, lon, speed, rpm, timestamp=None, lap=0):
        self.lat = lat
        self.lon = lon
        self.speed = speed
        self.rpm = rpm
        self.timestamp = timestamp
        self.lap = lap

def parse_gngga(line):
    parts = [part.strip() for part in line.split(",")]
    if len(parts) < 5 or parts[0] != "GPS":
        return None
    try:
        lat = float(parts[1])
        lon = float(parts[2])
        speed = float(parts[3])
        rpm = float(parts[4])
        timestamp = int(float(parts[5])) if len(parts) > 5 and parts[5] else None

        return GPSPoint(lat, lon, speed, rpm, timestamp)
    except (ValueError, IndexError):
        return None

def format_lap_time(seconds):
    if seconds is None:
        return "N/A"

    minutes, seconds = divmod(seconds, 60)
    if minutes:
        return f"{int(minutes)}:{seconds:05.2f}"
    return f"{seconds:.2f}s"

def lap_color(lap):
    colors = [
        "red",
        "yellow",
        "blue",
        "green",
        "purple",
        "orange",
        "black",
        "cadetblue",
        "darkred",
    ]
    return colors[lap % len(colors)]

def seconds_between(start_timestamp, end_timestamp):
    if start_timestamp is None or end_timestamp is None:
        return None
    if end_timestamp < start_timestamp:
        return None
    return (end_timestamp - start_timestamp) / 1_000_000

def point_average_speed(points):
    return sum(point.speed for point in points) / len(points)

def time_weighted_average_speed(points):
    weighted_speed = 0
    elapsed_time = 0

    for previous, current in zip(points, points[1:]):
        duration = seconds_between(previous.timestamp, current.timestamp)
        if not duration:
            continue

        weighted_speed += ((previous.speed + current.speed) / 2) * duration
        elapsed_time += duration

    if elapsed_time:
        return weighted_speed / elapsed_time
    return point_average_speed(points)

def is_valid_coordinate(point):
    return -90 <= point.lat <= 90 and -180 <= point.lon <= 180

def haversine_meters(first, second):
    lat1 = math.radians(first.lat)
    lat2 = math.radians(second.lat)
    delta_lat = math.radians(second.lat - first.lat)
    delta_lon = math.radians(second.lon - first.lon)

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    )
    a = min(1, max(0, a))
    return 2 * EARTH_RADIUS_METERS * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def elapsed_seconds_between_points(previous, current):
    elapsed = seconds_between(previous.timestamp, current.timestamp)
    if elapsed is not None:
        return elapsed

    if previous.timestamp is None or current.timestamp is None:
        return ASSUMED_SAMPLE_INTERVAL_SECONDS

    return None

def implied_speed_mph(previous, current, elapsed_seconds):
    distance_meters = haversine_meters(previous, current)
    return (distance_meters / elapsed_seconds) * METERS_PER_SECOND_TO_MPH

def is_plausible_next_point(previous, current):
    if not is_valid_coordinate(current):
        return False

    if previous is None:
        return True

    elapsed_seconds = elapsed_seconds_between_points(previous, current)
    if elapsed_seconds is None:
        return True

    if elapsed_seconds <= 0:
        return haversine_meters(previous, current) == 0

    return implied_speed_mph(previous, current, elapsed_seconds) <= MAX_REASONABLE_IMPLIED_SPEED_MPH

def filter_implausible_points(points):
    filtered_points = []
    rejected_points = []

    for point in points:
        previous = filtered_points[-1] if filtered_points else None
        if is_plausible_next_point(previous, point):
            filtered_points.append(point)
        else:
            rejected_points.append(point)

    return filtered_points, rejected_points

def lap_duration(lap, points, max_lap, crossing_timestamps):
    if lap == 0 and crossing_timestamps:
        return seconds_between(points[0].timestamp, crossing_timestamps[0])

    if 0 < lap < len(crossing_timestamps):
        return seconds_between(crossing_timestamps[lap - 1], crossing_timestamps[lap])

    if lap == max_lap and lap > 0 and lap - 1 < len(crossing_timestamps):
        return seconds_between(crossing_timestamps[lap - 1], points[-1].timestamp)

    return seconds_between(points[0].timestamp, points[-1].timestamp)

def lap_start_timestamp(lap, points, crossing_timestamps):
    if lap > 0 and lap - 1 < len(crossing_timestamps):
        return crossing_timestamps[lap - 1]
    return points[0].timestamp

def format_rpm(rpm):
    if rpm == int(rpm):
        return str(int(rpm))
    return f"{rpm:.1f}"

def lap_points_for_stats(points_by_lap, lap, max_lap):
    points = list(points_by_lap[lap])
    if lap < max_lap and points_by_lap.get(lap + 1):
        points.append(points_by_lap[lap + 1][0])
    return points

def build_lap_stats(gps_data, crossing_timestamps):
    points_by_lap = defaultdict(list)
    for point in gps_data:
        points_by_lap[point.lap].append(point)

    if not points_by_lap:
        return []

    max_lap = max(points_by_lap)
    stats = []
    for lap, points in sorted(points_by_lap.items()):
        stat_points = lap_points_for_stats(points_by_lap, lap, max_lap)
        duration = lap_duration(lap, stat_points, max_lap, crossing_timestamps)

        if lap == 0 and max_lap > 0:
            label = "Out lap"
            status = "before first crossing"
        else:
            label = f"Lap {lap}"
            status = "complete"

        if lap == max_lap and max_lap > 0:
            status = "incomplete"

        stats.append({
            "lap": lap,
            "label": label,
            "status": status,
            "duration": duration,
            "avg_speed": time_weighted_average_speed(stat_points),
            "color": lap_color(lap),
            "start_timestamp": lap_start_timestamp(lap, stat_points, crossing_timestamps),
            "points": stat_points,
        })

    return stats

def lap_header_html(stat):
    color = escape(stat["color"])
    label = escape(stat["label"])
    return (
        '<div style="display: inline-block; line-height: 1.2; min-width: 72px;">'
        f"<b>{label}</b>"
        '<span style="display: block; height: 4px; margin: 3px 0 5px; '
        f'border-radius: 999px; background: {color};"></span>'
        "</div><br>"
    )

def lap_popup_html(stat):
    return (
        f"{lap_header_html(stat)}"
        f"Status: {escape(stat['status'])}<br>"
        f"Lap time: {escape(format_lap_time(stat['duration']))}<br>"
        f"Avg speed: {stat['avg_speed']:.2f}"
    )

def point_popup_html(stat, point, elapsed):
    return (
        f"{lap_header_html(stat)}"
        f"Elapsed: {escape(format_lap_time(elapsed))}<br>"
        f"Speed: {point.speed:.2f}<br>"
        f"RPM: {escape(format_rpm(point.rpm))}"
    )

def lap_summary_html(lap_stats):
    rows = []
    for stat in lap_stats:
        rows.append(f"""
            <tr>
                <td>
                    <label class="lap-toggle">
                        <input class="lap-visibility" type="checkbox" data-lap="{stat['lap']}" checked />
                        <span class="lap-swatch" style="background: {escape(stat['color'])};"></span>
                        <span>{escape(stat['label'])}</span>
                    </label>
                    <span class="lap-status">{escape(stat['status'])}</span>
                </td>
                <td>{escape(format_lap_time(stat['duration']))}</td>
                <td>{stat['avg_speed']:.2f}</td>
            </tr>
        """)

    return f"""
        <style>
            .lap-summary {{
                position: fixed;
                top: 12px;
                right: 12px;
                z-index: 9999;
                width: 320px;
                max-width: calc(100% - 24px);
                background: rgba(255, 255, 255, 0.95);
                border: 1px solid rgba(0, 0, 0, 0.18);
                border-radius: 6px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.18);
                color: #202124;
                font-family: Arial, sans-serif;
                font-size: 13px;
                line-height: 1.3;
                padding: 10px 12px;
            }}
            .lap-summary h3 {{
                font-size: 16px;
                margin: 0 0 8px;
            }}
            .lap-summary table {{
                width: 100%;
                border-collapse: collapse;
            }}
            .lap-summary th {{
                color: #5f6368;
                font-size: 11px;
                font-weight: 700;
                padding: 0 0 5px;
                text-align: left;
                text-transform: uppercase;
            }}
            .lap-summary td {{
                border-top: 1px solid rgba(0, 0, 0, 0.1);
                padding: 6px 0;
                vertical-align: top;
            }}
            .lap-summary td:nth-child(2),
            .lap-summary td:nth-child(3),
            .lap-summary th:nth-child(2),
            .lap-summary th:nth-child(3) {{
                text-align: right;
                white-space: nowrap;
            }}
            .lap-swatch {{
                display: inline-block;
                flex: 0 0 auto;
                width: 10px;
                height: 10px;
                border: 1px solid rgba(0, 0, 0, 0.35);
            }}
            .lap-toggle {{
                align-items: center;
                cursor: pointer;
                display: inline-flex;
                gap: 6px;
                margin: 0;
            }}
            .lap-toggle input {{
                cursor: pointer;
                margin: 0;
                width: 14px;
                height: 14px;
            }}
            .lap-status {{
                color: #5f6368;
                display: block;
                font-size: 11px;
                margin-left: 36px;
            }}
        </style>
        <div class="lap-summary">
            <h3>Lap Summary</h3>
            <table>
                <thead>
                    <tr>
                        <th>Lap</th>
                        <th>Time</th>
                        <th>Avg Speed</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(rows)}
                </tbody>
            </table>
        </div>
    """

def map_html(gps_data, lap_stats, start_finish):
    start_lat, start_lon = gps_data[0].lat, gps_data[0].lon
    lap_layers = []

    for stat in lap_stats:
        coordinates = [[point.lat, point.lon] for point in stat["points"]]
        if len(coordinates) >= 2:
            points = []
            for point in stat["points"]:
                elapsed = seconds_between(stat["start_timestamp"], point.timestamp)
                points.append({
                    "location": [point.lat, point.lon],
                    "speed": f"{point.speed:.2f}",
                    "rpm": format_rpm(point.rpm),
                    "elapsed": format_lap_time(elapsed),
                    "tooltip": point_popup_html(stat, point, elapsed),
                })

            lap_layers.append({
                "lap": stat["lap"],
                "label": stat["label"],
                "time": format_lap_time(stat["duration"]),
                "avgSpeed": f"{stat['avg_speed']:.2f}",
                "color": stat["color"],
                "coordinates": coordinates,
                "points": points,
                "popup": lap_popup_html(stat),
            })

    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>GPS Lap Map</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css" />
    <script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
    <style>
        html,
        body,
        #map {{
            height: 100%;
            margin: 0;
            padding: 0;
            width: 100%;
        }}
        .leaflet-container {{
            font-size: 1rem;
        }}
    </style>
</head>
<body>
    {lap_summary_html(lap_stats)}
    <div id="map"></div>
    <script>
        const lapLayers = {json.dumps(lap_layers)};
        const startFinish = {json.dumps(start_finish)};

        const map = L.map("map").setView([{start_lat}, {start_lon}], 20);
        const satelliteLayer = L.tileLayer(
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}",
            {{
                maxNativeZoom: 19,
                maxZoom: 22,
                attribution: "Tiles &copy; Esri; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
            }}
        ).addTo(map);

        const streetLayer = L.tileLayer("https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{
            maxNativeZoom: 19,
            maxZoom: 22,
            attribution: "&copy; OpenStreetMap contributors",
        }});

        L.control.layers(
            {{
                "Satellite": satelliteLayer,
                "Street Map": streetLayer,
            }},
            null,
            {{
                position: "bottomleft",
            }}
        ).addTo(map);

        const panel = document.querySelector(".lap-summary");
        if (panel) {{
            L.DomEvent.disableClickPropagation(panel);
            L.DomEvent.disableScrollPropagation(panel);
        }}

        let activePointMarker = null;

        function resetPointMarker(marker) {{
            marker.setStyle({{
                fillOpacity: 0.65,
                radius: 2.5,
                weight: 2,
            }});
            marker.closeTooltip();
        }}

        function activatePointMarker(marker) {{
            if (activePointMarker && activePointMarker !== marker) {{
                resetPointMarker(activePointMarker);
            }}

            activePointMarker = marker;
            marker.setStyle({{
                fillOpacity: 1,
                radius: 6,
                weight: 4,
            }});
            marker.bringToFront();
            marker.openTooltip();
        }}

        function clearPointMarker(marker) {{
            if (!marker) {{
                return;
            }}

            resetPointMarker(marker);
            if (activePointMarker === marker) {{
                activePointMarker = null;
            }}
        }}

        map.on("mousemove", (event) => {{
            if (!activePointMarker) {{
                return;
            }}

            const markerPoint = map.latLngToContainerPoint(activePointMarker.getLatLng());
            const mousePoint = map.latLngToContainerPoint(event.latlng);
            if (markerPoint.distanceTo(mousePoint) > 14) {{
                clearPointMarker(activePointMarker);
            }}
        }});

        const lapGroups = {{}};
        lapLayers.forEach((lap) => {{
            const group = L.layerGroup().addTo(map);
            lapGroups[lap.lap] = group;

            L.polyline(lap.coordinates, {{
                color: lap.color,
                weight: 4,
                opacity: 1,
            }})
                .bindTooltip(`${{lap.label}}: ${{lap.time}}, avg ${{lap.avgSpeed}}`)
                .bindPopup(lap.popup)
                .addTo(group);

            lap.points.forEach((point) => {{
                const marker = L.circleMarker(point.location, {{
                    color: lap.color,
                    fill: true,
                    fillColor: lap.color,
                    fillOpacity: 0.65,
                    radius: 2.5,
                    weight: 2,
                    opacity: 1,
                }})
                    .bindTooltip(point.tooltip, {{
                        direction: "top",
                        opacity: 0.95,
                        sticky: true,
                    }})
                    .on("mouseover", function () {{
                        activatePointMarker(this);
                    }})
                    .on("mouseout", function () {{
                        clearPointMarker(this);
                    }});

                marker.addTo(group);
            }});
        }});

        document.querySelectorAll(".lap-visibility").forEach((checkbox) => {{
            checkbox.addEventListener("change", () => {{
                const group = lapGroups[checkbox.dataset.lap];
                if (!group) {{
                    return;
                }}

                if (checkbox.checked) {{
                    group.addTo(map);
                }} else {{
                    if (activePointMarker && group.hasLayer(activePointMarker)) {{
                        clearPointMarker(activePointMarker);
                    }}
                    group.remove();
                }}
            }});
        }});

        L.polyline(startFinish, {{
            color: "black",
            weight: 4,
            opacity: 1,
        }})
            .bindTooltip("Start/finish")
            .addTo(map);
    </script>
</body>
</html>
"""

startFinish = ((39.51132, -77.12506),(39.51122,-77.12504))
def segments_intersect(p1,p2,q1,q2):
    def ccw(a, b, c):
        return (c[1]-a[1]) * (b[0]-a[0]) > (b[1]-a[1]) * (c[0]-a[0])
    return (ccw(p1, q1, q2) != ccw(p2, q1, q2)) and (ccw(p1, p2, q1) != ccw(p1, p2, q2))

def read_gps_data(filename):
    gps_data = []
    with open(filename) as f:
        for line in f:
            gps_point = parse_gngga(line.strip())
            if gps_point:
                gps_data.append(gps_point)
    return gps_data

def assign_laps(gps_data, start_finish):
    lap = 0
    crossing_timestamps = []

    for i in range(1, len(gps_data)):
        coords_only = (gps_data[i].lat, gps_data[i].lon)
        last_point = (gps_data[i - 1].lat, gps_data[i - 1].lon)
        if segments_intersect(last_point, coords_only, *start_finish):
            lap += 1
            crossing_timestamps.append(gps_data[i].timestamp)
        gps_data[i].lap = lap

    return crossing_timestamps

def main():
    gps_data, rejected_points = filter_implausible_points(read_gps_data("log.txt"))
    if not gps_data:
        raise SystemExit("No usable GPS points found in log.txt")

    crossing_timestamps = assign_laps(gps_data, startFinish)
    lap_stats = build_lap_stats(gps_data, crossing_timestamps)
    with open("gps_map.html", "w", encoding="utf-8") as f:
        f.write(map_html(gps_data, lap_stats, startFinish))

    if rejected_points:
        print(f"Filtered {len(rejected_points)} implausible GPS point(s).")
    for stat in lap_stats:
        print(f"{stat['label']}: {format_lap_time(stat['duration'])}, avg speed {stat['avg_speed']:.2f} ({stat['status']})")
    print("Map saved to gps_map.html")

if __name__ == "__main__":
    main()
