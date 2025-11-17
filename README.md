# Taxi Route Optimizer (VRPTW)

A Vehicle Routing Problem with Time Windows (VRPTW) solver for taxi/carpool route optimization in Mauritius. This program reads passenger data from Excel, geocodes addresses, and optimizes taxi routes with capacity constraints and pickup time windows.

## Features

- 📊 **Excel Input**: Reads passenger data from `.xlsx` or `.xls` files
- 🗺️ **Geocoding**: Converts addresses to coordinates using OpenRouteService API (with Nominatim fallback)
- 🚖 **Route Optimization**: Solves pickup & delivery VRP with:
  - Maximum capacity of 4 passengers per taxi
  - Pickup must occur before dropoff for each passenger
  - Soft pickup time windows (preferences with penalty for lateness)
- 🔄 **Auto-Relaxation**: Automatically relaxes constraints if no solution is found
- 🗺️ **Interactive Maps**: Exports route visualization to HTML using Folium

## Requirements

- Python 3.7 or higher
- Internet connection (for geocoding and routing APIs)
- OpenRouteService API key (free account available)

## Installation

### 1. Clone or Download the Repository

```bash
cd /Users/moses/VRPTW
```

### 2. Create a Virtual Environment (Recommended)

```bash
python3 -m venv .venv
```

### 3. Activate the Virtual Environment

**On macOS/Linux:**
```bash
source .venv/bin/activate
```

**On Windows:**
```bash
.venv\Scripts\activate
```

### 4. Install Dependencies

```bash
pip install -r requirements.txt
```

Or install individually:
```bash
pip install pandas openrouteservice openpyxl geopy xlrd ortools numpy folium
```

## Setup

### Get an OpenRouteService API Key

1. Visit [https://openrouteservice.org/dev/#/signup](https://openrouteservice.org/dev/#/signup)
2. Create a free account
3. Copy your API key

### Configure API Key

Edit `start.py` and replace the `ORS_API_KEY` on line 21:

```python
ORS_API_KEY = "YOUR_API_KEY_HERE"
```

## Excel File Format

Your Excel file must contain the following columns (case-sensitive):

| Column Name | Description | Example |
|------------|-------------|---------|
| `Name` | Passenger name | John Doe |
| `Pickup_Address` | Pickup location address | Port Louis, Mauritius |
| `Pickup_Time` | Desired pickup time (HH:MM or HH:MM:SS) | 08:30 or 08:30:00 |
| `Dropoff_Address` | Dropoff location address | Grand Baie, Mauritius |

### Example Excel File

```
Name        | Pickup_Address           | Pickup_Time | Dropoff_Address
------------|--------------------------|-------------|------------------
John Doe    | Port Louis, Mauritius    | 08:30       | Grand Baie, Mauritius
Jane Smith  | Curepipe, Mauritius      | 09:00       | Flic en Flac, Mauritius
Bob Wilson  | Rose Hill, Mauritius     | 08:45       | Port Louis, Mauritius
```

## Usage

### Basic Usage

1. Ensure your virtual environment is activated
2. Run the script:

```bash
python start.py
```

3. When prompted, enter:
   - **Excel file path**: Full path to your Excel file (e.g., `/Users/moses/VRPTW/address.xlsx`)
   - **Number of taxis**: The number of taxis available (e.g., `3`)

### Example Session

```bash
$ python start.py
Enter Excel file path: address.xlsx
Enter number of taxis available: 3

✅ Loaded and geocoded all passengers successfully.
John Doe: Port Louis, Mauritius → Grand Baie, Mauritius
Jane Smith: Curepipe, Mauritius → Flic en Flac, Mauritius

Total taxis: 3
Total locations (pickup + dropoff): 4

🚕 Solving with auto-relax and generating map on success...

🔎 Attempt with slack=±15m, horizon=12h, time=90s, disable_pickup_windows=False ...
🚖 Taxi 1 route:
  08:25 — DEPOT
  08:30 — John Doe (P)
  09:15 — John Doe (D)
  09:45 — DEPOT
🕒 Route duration: 80.0 min

✅ Total fleet travel time: 80.0 min
🗺️  Map exported: routes_map.html
```

## Output

### Console Output

The program prints:
- Geocoding status for each address
- Optimized routes for each taxi with arrival times
- Route durations and total fleet travel time

### Map Visualization

On successful optimization, the program generates `routes_map.html`:
- Interactive map centered on Mauritius
- Markers for depot, pickups, and dropoffs
- Color-coded routes for each taxi
- Click markers to see details and arrival times

Open the file in any web browser:
```bash
open routes_map.html  # macOS
# or double-click the file
```

## How It Works

1. **Data Loading**: Reads passenger data from Excel file
2. **Geocoding**: Converts addresses to coordinates using OpenRouteService (falls back to Nominatim if needed)
3. **Distance Matrix**: Calculates travel times between all locations using OpenRouteService routing
4. **Optimization**: Uses Google OR-Tools to solve the VRP with:
   - Capacity constraints (max 4 passengers per taxi)
   - Pickup & delivery precedence (pickup before dropoff)
   - Soft pickup time windows
5. **Auto-Relaxation**: If no solution found, automatically relaxes constraints:
   - Increases pickup time window slack
   - Extends planning horizon
   - Increases solver time limit
   - As last resort, removes pickup time windows
6. **Visualization**: Generates interactive map with routes

## Configuration

You can modify the following parameters in `start.py`:

### Auto-Relaxation Attempts

Edit the `attempts` list in `auto_solve_and_map()` function (line 316):

```python
attempts = [
    (pickup_slack_minutes, horizon_hours, search_seconds, disable_pickup_windows),
    (15, 12, 90, False),  # Try strict windows first
    ...
]
```

### Depot Location

Change the depot coordinates in `build_and_solve()` function (line 170):

```python
depot_lonlat = [57.5012, -20.1609]  # [longitude, latitude]
```

## Troubleshooting

### "ModuleNotFoundError: No module named 'X'"

Make sure you've installed all dependencies:
```bash
pip install -r requirements.txt
```

### "Could not geocode address"

- Check that addresses are correctly formatted
- Verify internet connection
- Check API key is valid and not expired
- Some addresses may need more specific location details (add street names, landmarks)

### "No solution found"

The program will automatically relax constraints. If it still fails:
- Increase the number of available taxis
- Check that pickup times are reasonable
- Verify all addresses were geocoded successfully
- Consider splitting passengers across multiple runs

### "Excel must have columns: ..."

Ensure your Excel file has exactly these column names (case-sensitive):
- `Name`
- `Pickup_Address`
- `Pickup_Time`
- `Dropoff_Address`

### API Rate Limits

The program includes 1-second delays between geocoding requests to respect API rate limits. For large datasets, this may take several minutes.

## Technical Details

- **Solver**: Google OR-Tools Constraint Programming
- **Geocoding**: OpenRouteService Pelias (primary), OpenStreetMap Nominatim (fallback)
- **Routing**: OpenRouteService Matrix API
- **Visualization**: Folium (Leaflet.js wrapper)
- **Capacity**: Fixed at 4 passengers per vehicle
- **Time Windows**: Soft constraints on pickups (penalty for lateness)

## License

This project is provided as-is for educational and practical use.

## Support

For issues with:
- **OpenRouteService API**: [https://openrouteservice.org/support/](https://openrouteservice.org/support/)
- **OR-Tools**: [https://developers.google.com/optimization](https://developers.google.com/optimization)

