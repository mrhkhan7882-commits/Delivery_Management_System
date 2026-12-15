"""
data.py
Starter information and settings for the Delivery Management System.
The project stores all information in Python dictionaries and lists.
"""

drivers = {
    "D001": {"name": "Ali", "zone": "A", "available": True, "rating": 4.8},
    "D002": {"name": "Ahmed", "zone": "B", "available": True, "rating": 4.5},
    "D003": {"name": "Usman", "zone": "A", "available": False, "rating": 4.9},
    "D004": {"name": "Hamza", "zone": "A", "available": True, "rating": 4.2},
}

deliveries = [
    {
        "id": "TASK001",
        "customer": "Customer A",
        "zone": "A",
        "distance": 4,
        "order_amount": 120,
        "priority": "normal",
        "status": "pending",
        "driver_id": None,
    },
    {
        "id": "TASK002",
        "customer": "Customer B",
        "zone": "B",
        "distance": 12,
        "order_amount": 80,
        "priority": "urgent",
        "status": "pending",
        "driver_id": None,
    },
    {
        "id": "TASK003",
        "customer": "Customer C",
        "zone": "A",
        "distance": 7,
        "order_amount": 200,
        "priority": "normal",
        "status": "pending",
        "driver_id": None,
    },
]

# Configuration values are read by service functions.
SETTINGS = {
    "currency": "$",
    "base_delivery_charge": 5.00,
    "urgent_surcharge": 0.25,
    "base_driver_earning": 3.00,
    "large_order_bonus": 0.10,
    "large_order_limit": 150.00,
}

# Sanity limits. Without them, huge but finite values (e.g. 1e308) overflow
# to infinity during pricing and would corrupt totals.
MAX_DISTANCE_KM = 1000
MAX_ORDER_AMOUNT = 10_000_000
MAX_PRICING_OPTION = 1_000_000

# Distance bands (km) shared by customer charges and driver earnings.
# First band: 0-5 km, second band: above 5 up to 10 km, third band: above 10 km.
FIRST_BAND_LIMIT_KM = 5
SECOND_BAND_LIMIT_KM = 10

# Rates per km inside each band: (first band, second band, third band).
CUSTOMER_RATES_PER_KM = (1.00, 1.50, 2.00)
DRIVER_RATES_PER_KM = (0.80, 1.20, 1.50)
