# Delivery & Driver Allocation Management System

A console application that assigns delivery tasks to drivers, calculates
customer delivery charges and driver earnings, and prints operational reports.
The application uses Python dictionaries and lists for business logic, with SQLite persistence so driver and delivery changes survive restarts. It remains a local console application and does not include a web framework.

## Requirements

Python 3.8 or newer. No third-party packages are required; SQLite and password hashing use the Python standard library.

## Run

```
python main.py
```

On first launch, create the administrator account when prompted. On later launches, sign in with that account. Use menu option 10 to change the administrator password and option 11 to review recent security audit events; the current password is required and the new password must be different and at least 12 characters. The local database is created as `delivery_management.db` in the project folder. Do not delete it unless you intend to reset the application data.

## Database backup and recovery

Use the repository API from a Python maintenance script or trusted admin workflow:

```python
from storage import Repository

repository = Repository()
repository.backup_to("backups/delivery-backup.sqlite3")  # creates; never overwrites
# Restore only while the application is stopped:
repository.restore_from("backups/delivery-backup.sqlite3")
```

The backup directory must already exist. Restore checks SQLite integrity and required application tables, builds a temporary replacement beside the live database, then atomically replaces it. Stop the application before restoring and keep an additional copy of the database and backups. Backup files contain operational data and password hashes; restrict filesystem access and encrypt them at rest. This is a low-level maintenance API, not yet an interactive menu feature.

## Run the tests

```
python -m unittest -v
```

## Project files

| File | Purpose |
|------|---------|
| `main.py` | Menu and keyboard input |
| `data.py` | Starter drivers/tasks, settings, distance bands and rates |
| `storage.py` | SQLite persistence for drivers, deliveries and local accounts |
| `auth.py` | Salted password hashing and administrator authentication |
| `validation.py` | Task, driver, option and input validation |
| `delivery_services.py` | Allocation, pricing, earnings, status workflow |
| `reports.py` | Driver report, zone report, dashboard |
| `test_delivery.py` | Business-logic regression tests (standard-library `unittest`) |
| `test_persistence_auth.py` | Persistence and authentication tests |
| `SECURITY.md` | Security limitations and pre-production checklist |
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

Learning project: local SQLite persistence and administrator login are included. Driver/customer accounts, a web interface, production deployment hardening, and managed database migrations are not included.


## Security audit trail

The application records administrator login successes, login failures, lockout blocks, and successful password changes in SQLite. Menu option 11 displays the latest 50 events. Events contain timestamps, usernames, event types, outcomes and short details only; passwords and password hashes are never written to the audit table. Protect the database file because it contains both operational records and security metadata.
