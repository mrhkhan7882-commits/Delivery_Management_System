"""
validation.py
Validation helpers for task data, driver data and keyboard input.
"""

import math

from data import MAX_DISTANCE_KM, MAX_ORDER_AMOUNT, MAX_PRICING_OPTION

VALID_PRIORITIES = ("normal", "urgent")
VALID_STATUSES = ("pending", "assigned", "picked_up", "delivered", "failed", "cancelled")

# Statuses where a driver has accepted the task and has not finished it yet.
ACTIVE_STATUSES = ("assigned", "picked_up")


def normalize_zone(zone):
    """Zones compare ignoring case and all whitespace: ' a' matches 'A'."""
    return "".join(zone.split()).upper() if isinstance(zone, str) else zone


def is_number(value):
    """True for finite numeric values, excluding booleans.

    Python integers have arbitrary precision and are always finite. Passing an
    extremely large integer to math.isfinite() can raise OverflowError, so
    check integers separately and apply the configured business limits in the
    field-specific validators.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def validate_task(task):
    """Check all required task fields before business logic uses the task."""
    if not isinstance(task, dict):
        return False, "Task record must be a dictionary."

    required_fields = (
        "id", "customer", "zone", "distance",
        "order_amount", "priority", "status"
    )

    for field in required_fields:
        if field not in task:
            return False, "Task is missing: " + field

    if not isinstance(task["id"], str) or not task["id"].strip():
        return False, "Task ID must be a non-empty string."

    if not isinstance(task["customer"], str) or not task["customer"].strip():
        return False, "Customer name must be a non-empty string."

    if not isinstance(task["zone"], str) or not task["zone"].strip():
        return False, "Zone must be a non-empty string."

    if not is_number(task["distance"]) or not 0 <= task["distance"] <= MAX_DISTANCE_KM:
        return False, (
            "Distance must be a finite number from 0 to " + str(MAX_DISTANCE_KM) + " km."
        )

    if (not is_number(task["order_amount"])
            or not 0 <= task["order_amount"] <= MAX_ORDER_AMOUNT):
        return False, (
            "Order amount must be a finite number from 0 to " + str(MAX_ORDER_AMOUNT) + "."
        )

    if task["priority"] not in VALID_PRIORITIES:
        return False, "Priority must be 'normal' or 'urgent'."

    if task["status"] not in VALID_STATUSES:
        return False, "Task status is invalid."

    driver_id = task.get("driver_id")
    if driver_id is not None and (
        not isinstance(driver_id, str) or not driver_id.strip()
    ):
        return False, "Assigned driver ID must be a non-empty string or None."

    # Status and driver assignment must agree.
    if task["status"] == "pending" and driver_id is not None:
        return False, "A pending task cannot have an assigned driver."

    if task["status"] != "pending" and driver_id is None:
        return False, "A " + task["status"] + " task must have an assigned driver."

    return True, "Task data is valid."


def validate_task_driver_link(drivers, task):
    """
    Check that a task's driver exists, is valid, and that the driver's
    availability matches the task status (busy while the task is active).
    Pending tasks have no driver, so they always pass.
    """
    valid, message = validate_task(task)
    if not valid:
        return False, message

    if task["status"] == "pending":
        return True, "Task has no driver to check."

    # The task must use the driver's exact ID, so every report matches it.
    driver = drivers.get(task["driver_id"]) if isinstance(drivers, dict) else None
    if driver is None:
        return False, "The task's assigned driver was not found."

    valid_driver, driver_message = validate_driver(driver)
    if not valid_driver:
        return False, driver_message

    if task["status"] in ACTIVE_STATUSES and driver["available"] is not False:
        return False, "Task and driver availability are inconsistent."

    return True, "Task and driver data are consistent."


def validate_options(options, allowed_names):
    """Reject unknown option names and values that are not finite and >= 0."""
    for name, value in options.items():
        if name not in allowed_names:
            return False, "Unknown option: " + str(name)
        if not is_number(value) or not 0 <= value <= MAX_PRICING_OPTION:
            return False, (
                name + " must be a finite number from 0 to " + str(MAX_PRICING_OPTION) + "."
            )

    return True, "Options are valid."


def validate_driver(driver):
    """Check a driver's fields before allocation or reporting."""
    if not isinstance(driver, dict):
        return False, "Driver record must be a dictionary."

    if not isinstance(driver.get("name"), str) or not driver["name"].strip():
        return False, "Driver name is missing or invalid."

    if not isinstance(driver.get("zone"), str) or not driver["zone"].strip():
        return False, "Driver zone is missing or invalid."

    if not isinstance(driver.get("available"), bool):
        return False, "Driver availability must be True or False."

    if not is_number(driver.get("rating")) or not 0 <= driver["rating"] <= 5:
        return False, "Driver rating must be a number from 0 to 5."

    return True, "Driver data is valid."


def get_task_by_id(deliveries, task_id):
    """Find a task by ID, safely ignoring letter case."""
    if not isinstance(deliveries, list):
        return None
    if not isinstance(task_id, str) or not task_id.strip():
        return None

    wanted_id = task_id.strip().upper()

    for task in deliveries:
        if isinstance(task, dict):
            saved_id = task.get("id")
            if isinstance(saved_id, str) and saved_id.strip().upper() == wanted_id:
                return task

    return None


def get_driver_by_id(drivers, driver_id):
    """Find a driver by ID, safely ignoring letter case."""
    if not isinstance(drivers, dict):
        return None
    if not isinstance(driver_id, str) or not driver_id.strip():
        return None

    wanted_id = driver_id.strip().upper()

    for saved_id, driver in drivers.items():
        if isinstance(saved_id, str) and saved_id.strip().upper() == wanted_id:
            return driver

    return None


def read_non_negative_number(message, max_value=None):
    """Read a finite non-negative number from the user."""
    value = input(message).strip()

    # float() also accepts forms like "1_000" and full-width digits; refuse them.
    if not value.isascii() or "_" in value:
        print("Invalid input. Please enter a number.")
        return None

    try:
        number = float(value)
    except ValueError:
        print("Invalid input. Please enter a number.")
        return None

    if not math.isfinite(number):
        print("Please enter a finite number.")
        return None

    if number < 0:
        print("The value cannot be negative.")
        return None
    if max_value is not None and number > max_value:
        print("The value cannot be greater than " + str(max_value) + ".")
        return None

    return number


def read_menu_choice():
    """Read an integer menu choice without crashing on text input."""
    choice = input("Choose an option: ").strip()

    if not choice.isascii() or "_" in choice:
        print("Please enter a whole number from the menu.")
        return None

    try:
        return int(choice)
    except ValueError:
        print("Please enter a whole number from the menu.")
        return None
