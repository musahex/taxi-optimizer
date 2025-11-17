# taxi_route_optimizer_v4.py
# Mauritius Carpool VRPTW:
# - Excel -> geocode -> distance matrix -> pickup & delivery VRP
# - Capacity=4, pickup-before-dropoff
# - Soft pickup time windows (lateness penalized)
# - Auto-relax if infeasible
# - Folium map output (routes_map.html)

import os
import time
from datetime import datetime

import numpy as np
import pandas as pd
import openrouteservice
from geopy.geocoders import Nominatim
from ortools.constraint_solver import routing_enums_pb2, pywrapcp
import folium

# 🔐 Your ORS key (keep private)
ORS_API_KEY = "eyJvcmciOiI1YjNjZTM1OTc4NTExMTAwMDFjZjYyNDgiLCJpZCI6Ijk5ZGE5ZWQ4ZDc2NjQ5NzU4MzM5NTFiYmU3ODMwZGQ2IiwiaCI6Im11cm11cjY0In0="

# ------------ Data loading ------------

def load_passenger_data(file_path):
    """Load passengers from .xlsx/.xls. Required columns:
       Name | Pickup_Address | Pickup_Time (HH:MM or HH:MM:SS) | Dropoff_Address
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".xlsx":
        df = pd.read_excel(file_path, engine="openpyxl")
    elif ext == ".xls":
        df = pd.read_excel(file_path, engine="xlrd")
    else:
        raise ValueError("❌ Unsupported file type. Please use .xls or .xlsx")

    required = {"Name", "Pickup_Address", "Pickup_Time", "Dropoff_Address"}
    if not required.issubset(df.columns):
        raise ValueError(f"Excel must have columns: {required}")

    df["Pickup_Time"] = df["Pickup_Time"].astype(str).str.strip()
    return df.to_dict(orient="records")

# ------------ Geocoding ------------

def get_coordinates(client, address):
    """Geocode address to [lon, lat] using ORS; fallback to OSM Nominatim."""
    try:
        geo = client.pelias_search(text=address)
        coords = geo["features"][0]["geometry"]["coordinates"]
        return coords  # [lon, lat]
    except Exception:
        print(f"⚠️ ORS geocode failed for '{address}', trying Nominatim...")
        try:
            geolocator = Nominatim(user_agent="taxi_optimizer_mauritius")
            loc = geolocator.geocode(address)
            if loc:
                return [loc.longitude, loc.latitude]
            print(f"⚠️ Could not geocode '{address}' via Nominatim either.")
            return None
        except Exception as e2:
            print(f"⚠️ Nominatim error for '{address}': {e2}")
            return None

def prepare_locations(passengers):
    """Attach pickup/dropoff coords to each passenger. Returns (passengers, ok_count)."""
    client = openrouteservice.Client(key=ORS_API_KEY)
    ok = 0
    for p in passengers:
        p_up = get_coordinates(client, p["Pickup_Address"])
        p_do = get_coordinates(client, p["Dropoff_Address"])
        if p_up and p_do:
            p["pickup_coords"] = p_up
            p["dropoff_coords"] = p_do
            ok += 1
        time.sleep(1)  # be gentle with APIs
    return passengers, ok

# ------------ Matrix + helpers ------------

def build_distance_matrix(coords):
    """Return durations (seconds) between coords using OpenRouteService."""
    client = openrouteservice.Client(key=ORS_API_KEY)
    mat = client.distance_matrix(
        locations=coords,  # [[lon,lat], ...]
        profile="driving-car",
        metrics=["duration"],
        units="m",
    )
    M = np.array(mat["durations"], dtype=float)  # seconds
    # Guard against zero durations between distinct nodes (can confuse solver)
    for i in range(len(M)):
        for j in range(len(M)):
            if i != j and (np.isnan(M[i, j]) or M[i, j] <= 0):
                M[i, j] = 1.0
    return M

def time_to_seconds(tstr):
    """Convert HH:MM or HH:MM:SS to seconds since midnight."""
    tstr = str(tstr).strip()
    parts = tstr.split(":")
    if len(parts) == 2:
        h, m = parts; s = 0
    elif len(parts) == 3:
        h, m, s = parts
    else:
        raise ValueError(f"Invalid time format: {tstr}")
    return int(h) * 3600 + int(m) * 60 + int(s)

def sec_to_hhmm(s):
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    return f"{h:02d}:{m:02d}"

# ------------ Map export ------------

FOLIUM_COLORS = [
    "red","blue","green","purple","orange","darkred","lightred",
    "beige","darkblue","darkgreen","cadetblue","darkpurple","pink",
    "lightblue","lightgreen","gray","black","lightgray"
]

def export_map(routes, coords, names, outfile="routes_map.html"):
    """
    routes: list of dicts per taxi with keys:
      - 'nodes': [(node_index, "HH:MM"), ... in order]
    coords: list of [lon, lat] for each node index
    names: list of node labels (same indexing)
    """
    m = folium.Map(location=[-20.2, 57.5], zoom_start=10)

    # Depot marker
    depot_latlon = [coords[0][1], coords[0][0]]
    folium.Marker(
        depot_latlon, popup="DEPOT", tooltip="DEPOT",
        icon=folium.Icon(color="black", icon="home", prefix="fa")
    ).add_to(m)

    for i, route in enumerate(routes):
        color = FOLIUM_COLORS[i % len(FOLIUM_COLORS)]
        latlons = []
        for node, tstr in route["nodes"]:
            latlon = [coords[node][1], coords[node][0]]
            latlons.append(latlon)
            label = names[node] if node < len(names) else f"Node {node}"
            folium.Marker(
                latlon,
                popup=f"{tstr} — {label}",
                tooltip=f"{label}",
                icon=folium.Icon(color=color)
            ).add_to(m)
        if len(latlons) >= 2:
            folium.PolyLine(latlons, weight=4, color=color, opacity=0.8).add_to(m)

    m.save(outfile)
    print(f"🗺️  Map exported: {outfile}")

# ------------ Solver core (with soft pickup windows) ------------

def build_and_solve(passengers, num_taxis, pickup_slack_minutes, horizon_hours,
                    search_seconds, disable_pickup_windows=False, late_penalty_per_min=10):
    """
    Build & solve VRP with:
      - capacity=4
      - pickup-before-dropoff
      - soft pickup time windows (penalize lateness), unless disabled
    Returns (ok, routes, summary, coords, names)
    """
    # Depot in Port Louis
    depot_lonlat = [57.5012, -20.1609]

    # Node lists
    coords = [depot_lonlat]   # node 0 = depot
    names = ["DEPOT"]
    demands = [0]
    horizon = int(horizon_hours * 3600)
    pairs = []  # (pickup_node_index, dropoff_node_index)
    slack_sec = int(pickup_slack_minutes * 60)

    # Build nodes for each passenger
    pickup_nodes = set()
    for p in passengers:
        # pickup
        p_idx = len(coords)
        coords.append(p["pickup_coords"])
        names.append(f"{p['Name']} (P)")
        demands.append(+1)
        pickup_nodes.add(p_idx)

        # dropoff
        d_idx = len(coords)
        coords.append(p["dropoff_coords"])
        names.append(f"{p['Name']} (D)")
        demands.append(-1)

        pairs.append((p_idx, d_idx))

    # Distance/time matrix
    dist = build_distance_matrix(coords)
    n = len(coords)

    manager = pywrapcp.RoutingIndexManager(n, num_taxis, 0)  # shared depot (start & end = 0)
    routing = pywrapcp.RoutingModel(manager)

    # Transit (travel time in seconds)
    def transit_cb(from_idx, to_idx):
        f = manager.IndexToNode(from_idx)
        t = manager.IndexToNode(to_idx)
        return int(0 if f == t else dist[f][t])
    transit_idx = routing.RegisterTransitCallback(transit_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_idx)

    # Capacity dimension
    def demand_cb(from_idx):
        f = manager.IndexToNode(from_idx)
        return demands[f]
    demand_idx = routing.RegisterUnaryTransitCallback(demand_cb)
    routing.AddDimensionWithVehicleCapacity(
        demand_idx, 0, [4] * num_taxis, True, "Capacity"
    )

    # Time dimension
    routing.AddDimension(
        transit_idx,
        3600,      # allow waiting (1h)
        horizon,   # max route time
        True,      # start at 0
        "Time",
    )
    time_dim = routing.GetDimensionOrDie("Time")

    # Hard range for all nodes: [0, horizon]
    for node in range(n):
        index = manager.NodeToIndex(node)
        time_dim.CumulVar(index).SetRange(0, horizon)

    # Soft time windows on pickups (penalize arriving after latest)
    if not disable_pickup_windows:
        penalty_per_sec = float(late_penalty_per_min) / 60.0
        for p, d in pairs:
            # p is pickup node index
            # pickup time target window = [pt - slack, pt + slack]
            # We only penalize lateness beyond (pt + slack)
            # Early arrival is OK (vehicle waits).
            node_index = manager.NodeToIndex(p)
            # find passenger to read pickup time
            label = names[p]   # "<Name> (P)"
            name = label[:-4]  # strip " (P)"
            # locate passenger dict (small N, simple scan)
            pdata = next(x for x in passengers if x["Name"] == name)
            pt = time_to_seconds(pdata["Pickup_Time"])
            latest = min(horizon, max(0, pt + slack_sec))
            time_dim.SetCumulVarSoftUpperBound(node_index, latest, int(max(1, penalty_per_sec)))

    # Pickup & Delivery constraints (same vehicle + precedence)
    for (p_idx, d_idx) in pairs:
        p_i = manager.NodeToIndex(p_idx)
        d_i = manager.NodeToIndex(d_idx)
        routing.AddPickupAndDelivery(p_i, d_i)
        routing.solver().Add(routing.VehicleVar(p_i) == routing.VehicleVar(d_i))
        routing.solver().Add(time_dim.CumulVar(p_i) <= time_dim.CumulVar(d_i))

    # Encourage shorter overall schedules
    time_dim.SetGlobalSpanCostCoefficient(1)

    # Search config
    search = pywrapcp.DefaultRoutingSearchParameters()
    search.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search.time_limit.FromSeconds(int(search_seconds))

    solution = routing.SolveWithParameters(search)
    if not solution:
        return False, [], "No solution", coords, names

    # Extract routes
    routes = []
    total_time = 0
    out_lines = []
    for v in range(num_taxis):
        idx = routing.Start(v)
        nodes = []
        if routing.IsEnd(idx):
            out_lines.append(f"\n🚖 Taxi {v+1} route: (no assignments)")
            routes.append({"taxi": v + 1, "nodes": []})
            continue

        out_lines.append(f"\n🚖 Taxi {v+1} route:")
        while not routing.IsEnd(idx):
            node = manager.IndexToNode(idx)
            tval = solution.Value(time_dim.CumulVar(idx))
            out_lines.append(f"  {sec_to_hhmm(tval)} — {names[node]}")
            nodes.append((node, sec_to_hhmm(tval)))
            idx = solution.Value(routing.NextVar(idx))
        # End
        node = manager.IndexToNode(idx)
        tval = solution.Value(time_dim.CumulVar(idx))
        out_lines.append(f"  {sec_to_hhmm(tval)} — {names[node]}")
        nodes.append((node, sec_to_hhmm(tval)))

        route_time = solution.Value(time_dim.CumulVar(routing.End(v))) - solution.Value(time_dim.CumulVar(routing.Start(v)))
        total_time += route_time
        out_lines.append(f"🕒 Route duration: {route_time/60:.1f} min")
        routes.append({"taxi": v + 1, "nodes": nodes})

    out_lines.append(f"\n✅ Total fleet travel time: {total_time/60:.1f} min")
    return True, routes, "\n".join(out_lines), coords, names

# ------------ Auto-relax wrapper ------------

def auto_solve_and_map(passengers, num_taxis):
    """
    Try increasingly relaxed configurations until a solution is found.
    Exports routes_map.html on success.
    """
    attempts = [
        # (pickup_slack_minutes, horizon_hours, search_seconds, disable_pickup_windows)
        (15, 12,  90, False),
        (30, 14, 120, False),
        (45, 16, 180, False),
        (60, 18, 240, False),
        (90, 18, 300, False),
        (120, 20, 300, False),
        # Final fallback: remove pickup windows (still pickup-before-dropoff & capacity)
        (0,  20, 300, True),
    ]

    for (slack_min, horizon_h, search_s, disable_tw) in attempts:
        label = f"slack=±{slack_min}m, horizon={horizon_h}h, time={search_s}s, disable_pickup_windows={disable_tw}"
        print(f"\n🔎 Attempt with {label} ...")
        try:
            ok, routes, summary, coords, names = build_and_solve(
                passengers,
                num_taxis,
                pickup_slack_minutes=slack_min,
                horizon_hours=horizon_h,
                search_seconds=search_s,
                disable_pickup_windows=disable_tw,
                late_penalty_per_min=10
            )
        except Exception as e:
            print(f"⚠️ Solver exception at this setting: {e}")
            ok = False

        if ok:
            print(summary)
            export_map(routes, coords, names, outfile="routes_map.html")
            return
        else:
            print("❌ No solution. Relaxing constraints...")

    print("\n❌ Could not find a feasible plan even after relaxing constraints.")

# ------------ Main ------------

def main():
    path = input("Enter Excel file path: ").strip()
    num_taxis = int(input("Enter number of taxis available: "))

    passengers = load_passenger_data(path)
    passengers, ok = prepare_locations(passengers)

    print("\n✅ Loaded and geocoded all passengers successfully.")
    for p in passengers:
        print(f"{p['Name']}: {p['Pickup_Address']} → {p['Dropoff_Address']}")

    if ok * 2 != len(passengers) * 2:
        print(f"\n⚠️ Warning: {ok}/{len(passengers)} passengers fully geocoded. Filtering to valid ones.")
        passengers = [p for p in passengers if "pickup_coords" in p and "dropoff_coords" in p]

    print(f"\nTotal taxis: {num_taxis}")
    print(f"Total locations (pickup + dropoff): {len(passengers) * 2}")

    print("\n🚕 Solving with auto-relax and generating map on success...")
    auto_solve_and_map(passengers, num_taxis)

if __name__ == "__main__":
    main()
