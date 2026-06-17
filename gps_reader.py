import matplotlib.pyplot as plt

# File with your raw $GNGGA lines
LOG_FILE = "log.txt"

# Store lat/lon points
lat_vals = []
lon_vals = []

def parse_gngga(line):
    if not line.startswith("$GNGGA"):
        return None

    parts = line.split(",")
    if len(parts) < 6:
        return None

    try:
        raw_lat = parts[2]
        lat_dir = parts[3]
        raw_lon = parts[4]
        lon_dir = parts[5]

        lat_deg = float(raw_lat[:2])
        lat_min = float(raw_lat[2:])
        lon_deg = float(raw_lon[:3])
        lon_min = float(raw_lon[3:])

        lat = lat_deg + (lat_min / 60)
        lon = lon_deg + (lon_min / 60)

        if lat_dir == "S":
            lat = -lat
        if lon_dir == "W":
            lon = -lon

        return lat, lon
    except:
        return None

# Read and parse file
with open(LOG_FILE, "r") as f:
    for line in f:
        coord = parse_gngga(line.strip())
        if coord:
            lat, lon = coord
            lat_vals.append(lat)
            lon_vals.append(lon)

# Plot the path
plt.plot(lon_vals, lat_vals, 'bo-', linewidth=1)
plt.xlabel("Longitude")
plt.ylabel("Latitude")
plt.title("GPS Path from Log File")
plt.grid(True)
plt.axis('equal')  # Keeps scaling consistent
plt.show()
