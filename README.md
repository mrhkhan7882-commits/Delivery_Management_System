# Delivery & Driver Allocation Management System

A console application that assigns delivery tasks to drivers, calculates
customer delivery charges and driver earnings, and prints operational reports.
All data lives in Python dictionaries and lists and resets when the program
restarts. There is no database, web framework or external package.

## Requirements

Python 3.8 or newer. No packages to install.

## Run

```
python main.py
```

## Run the tests

```
python -m unittest -v
```

## Project files

| File | Purpose |
|------|---------|
| `main.py` | Menu and keyboard input |
| `data.py` | Starter drivers/tasks, settings, distance bands and rates |
| `validation.py` | Task, driver, option and input validation |
| `delivery_services.py` | Allocation, pricing, earnings, status workflow |
| `reports.py` | Driver report, zone report, dashboard |
| `test_delivery.py` | Regression tests (standard-library `unittest`) |
| `Viva_Notes.txt` | Detailed rules and demo steps |

## Key rules

**Allocation.** A driver is eligible when the record is valid, the driver is
available, and the zone matches. Highest rating wins; ties go to the smaller
driver ID. Only `assign_driver()` can move a task from `pending` to `assigned`.

**Status workflow.** `pending -> assigned -> picked_up -> delivered | failed`; an assigned task may also become `failed` or `cancelled` before pickup.
Every status other than `pending` requires a real assigned driver. The driver is
busy while the task is active and released when it is delivered or failed.

**Revenue.**

| Task status | Estimated charge | Earned revenue | Driver earning |
|-------------|:---:|:---:|:---:|
| pending / assigned / picked_up | counted | no | no |
| delivered | no | counted | counted |
| failed / cancelled | no | no | no |

Zone totals and the "Highest Revenue Zone" ranking use earned revenue only. The dashboard and zone report show cancelled tasks separately (no revenue). An assigned task can be failed or cancelled before pickup, or reassigned to another available driver in the same zone.

**Validation.** Numbers must be finite (no NaN or infinity) and non-negative.
Distance is limited to 1000 km, order amount to 10,000,000 and pricing options
to 1,000,000 (see `data.py`), so huge finite values cannot overflow to infinity.
Pricing options are checked: unknown names, wrong types and negative values are
rejected. Zones match ignoring case and all whitespace (for example, "A 1" matches "A1"). Malformed driver records are skipped during allocation and reports.

## Scope

Learning project: in-memory data, no persistence, no authentication.
