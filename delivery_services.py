"""
delivery_services.py
Business logic for allocation, progressive pricing, driver earnings and statuses.
"""

from decimal import Decimal, ROUND_HALF_UP

from data import (
    SETTINGS, MAX_DISTANCE_KM, MAX_ORDER_AMOUNT, MAX_PRICING_OPTION,
    FIRST_BAND_LIMIT_KM, SECOND_BAND_LIMIT_KM,
    CUSTOMER_RATES_PER_KM, DRIVER_RATES_PER_KM
)
from validation import (
    is_number, validate_task, validate_driver, validate_options,
    validate_task_driver_link, get_task_by_id, get_driver_by_id, normalize_zone,
    VALID_PRIORITIES
)

CHARGE_OPTIONS = ("base_charge", "urgent_surcharge")
EARNING_OPTIONS = ("base_earning", "bonus_rate", "bonus_limit")

# Revenue rules (one place, used by every report):
# - delivered: the charge is earned revenue.
# - pending / assigned / picked_up: the charge is only an estimate.
# - failed: the delivery was not completed, so nothing is earned or estimated.
ESTIMATED_STATUSES = ("pending", "assigned", "picked_up")
REVENUE_STATUSES = ("delivered",)


CENT = Decimal("0.01")


def to_decimal(value):
    """Convert a float/int to Decimal using its printed form (0.1 -> Decimal('0.1'))."""
    return Decimal(str(value))


def to_money(value):
    """Round to whole cents, halves going up (2.675 -> 2.68, 6.625 -> 6.63)."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_total(*amounts):
    """Add any number of valid numeric values (*args requirement)."""
    total = Decimal("0")

    for amount in amounts:
        if is_number(amount):
            total += to_decimal(amount)

    return float(to_money(total))


def calculate_progressive_distance_charge(distance, rate_0_to_5,
                                          rate_above_5_to_10, rate_above_10):
    """
    Apply each rate only to the kilometres inside its distance band.
    Example: 7 km = (5 * first rate) + (2 * second rate).
    Returns an exact Decimal (not yet rounded to cents).
    """
    distance = to_decimal(distance)
    first_limit = to_decimal(FIRST_BAND_LIMIT_KM)
    second_band_size = to_decimal(SECOND_BAND_LIMIT_KM - FIRST_BAND_LIMIT_KM)
    second_limit = to_decimal(SECOND_BAND_LIMIT_KM)

    first_band = min(distance, first_limit) * to_decimal(rate_0_to_5)
    second_band = (
        min(max(distance - first_limit, Decimal("0")), second_band_size)
        * to_decimal(rate_above_5_to_10)
    )
    third_band = max(distance - second_limit, Decimal("0")) * to_decimal(rate_above_10)

    return first_band + second_band + third_band


def calculate_delivery_charge(distance, priority="normal", **options):
    """
    Calculate customer delivery charge using progressive distance tiers.
    Every line is rounded to cents (halves up) and the total is the sum of the
    lines, so the printed breakdown always adds up to the printed total.

    Optional **kwargs (anything else is rejected):
    base_charge: replaces the configured base charge.
    urgent_surcharge: replaces the configured urgent surcharge rate.
    """
    if not is_number(distance) or not 0 <= distance <= MAX_DISTANCE_KM:
        return None

    if priority not in VALID_PRIORITIES:
        return None

    valid_options, _ = validate_options(options, CHARGE_OPTIONS)
    if not valid_options:
        return None

    base_charge = options.get(
        "base_charge", SETTINGS["base_delivery_charge"]
    )
    urgent_surcharge = options.get(
        "urgent_surcharge", SETTINGS["urgent_surcharge"]
    )

    if not is_number(base_charge) or not 0 <= base_charge <= MAX_PRICING_OPTION:
        return None

    if not is_number(urgent_surcharge) or not 0 <= urgent_surcharge <= MAX_PRICING_OPTION:
        return None

    base = to_money(base_charge)
    distance_charge = to_money(
        calculate_progressive_distance_charge(distance, *CUSTOMER_RATES_PER_KM)
    )
    subtotal = base + distance_charge
    if priority == "urgent":
        surcharge = to_money(subtotal * to_decimal(urgent_surcharge))
    else:
        surcharge = Decimal("0.00")
    total = subtotal + surcharge

    return {
        "base_charge": float(base),
        "distance_charge": float(distance_charge),
        "priority_surcharge": float(surcharge),
        "total": float(total),
    }


def calculate_driver_earning(distance, order_amount, **options):
    """
    Calculate driver earnings using progressive distance tiers.
    Lines are rounded to cents (halves up) and the total is their sum.

    Optional **kwargs (anything else is rejected):
    base_earning, bonus_rate and bonus_limit.
    """
    if not is_number(distance) or not 0 <= distance <= MAX_DISTANCE_KM:
        return None

    if not is_number(order_amount) or not 0 <= order_amount <= MAX_ORDER_AMOUNT:
        return None

    valid_options, _ = validate_options(options, EARNING_OPTIONS)
    if not valid_options:
        return None

    base_earning = options.get(
        "base_earning", SETTINGS["base_driver_earning"]
    )
    bonus_rate = options.get(
        "bonus_rate", SETTINGS["large_order_bonus"]
    )
    bonus_limit = options.get(
        "bonus_limit", SETTINGS["large_order_limit"]
    )

    if not is_number(base_earning) or not 0 <= base_earning <= MAX_PRICING_OPTION:
        return None

    if not is_number(bonus_rate) or not 0 <= bonus_rate <= MAX_PRICING_OPTION:
        return None

    if not is_number(bonus_limit) or not 0 <= bonus_limit <= MAX_PRICING_OPTION:
        return None

    base = to_money(base_earning)
    distance_earning = to_money(
        calculate_progressive_distance_charge(distance, *DRIVER_RATES_PER_KM)
    )
    subtotal = base + distance_earning
    if order_amount >= bonus_limit:
        bonus = to_money(subtotal * to_decimal(bonus_rate))
    else:
        bonus = Decimal("0.00")
    total = subtotal + bonus

    return {
        "base_earning": float(base),
        "distance_earning": float(distance_earning),
        "bonus": float(bonus),
        "total": float(total),
    }


def get_eligible_drivers(drivers, task):
    """Return valid available drivers in the same zone as the task."""
    eligible = []

    if not isinstance(drivers, dict) or not isinstance(task, dict):
        return eligible

    for driver_id, driver in drivers.items():
        # Driver IDs must be strings so sorting and task references stay consistent.
        if not isinstance(driver_id, str) or not driver_id.strip():
            continue

        valid, _ = validate_driver(driver)
        if not valid:
            continue

        same_zone = normalize_zone(driver["zone"]) == normalize_zone(task.get("zone"))
        if driver["available"] is True and same_zone:
            eligible.append((driver_id, driver))

    # Highest rating first; alphabetically smallest ID wins a rating tie.
    eligible.sort(key=lambda item: (-item[1]["rating"], item[0]))
    return eligible


def add_task(deliveries, task_id, customer, zone, distance, order_amount,
             priority="normal"):
    """Add a new task after validating fields and checking for duplicate IDs."""
    if not isinstance(deliveries, list):
        return False, "Delivery collection is invalid."

    task = {
        "id": task_id.strip().upper() if isinstance(task_id, str) else task_id,
        "customer": customer.strip() if isinstance(customer, str) else customer,
        "zone": zone.strip().upper() if isinstance(zone, str) else zone,
        "distance": distance,
        "order_amount": order_amount,
        "priority": priority.strip().lower() if isinstance(priority, str) else priority,
        "status": "pending",
        "driver_id": None,
    }

    valid, message = validate_task(task)
    if not valid:
        return False, message

    if get_task_by_id(deliveries, task["id"]) is not None:
        return False, "A task with this ID already exists."

    deliveries.append(task)
    return True, "Task " + task["id"] + " was added."


def assign_driver(drivers, deliveries, task_id, driver_id=None):
    """
    Assign a requested driver or automatically select the highest-rated eligible
    driver. No data is changed until all validation and calculations succeed.
    """
    if not isinstance(deliveries, list):
        return False, "Delivery collection is invalid."

    task = get_task_by_id(deliveries, task_id)
    if task is None:
        return False, "Task ID was not found."

    valid, message = validate_task(task)
    if not valid:
        return False, message

    if task["status"] != "pending" or task.get("driver_id") is not None:
        return False, "This task has already been assigned or processed."

    if "delivery_charge" in task or "driver_earning" in task:
        return False, "This task already has pricing data and cannot be assigned."

    if not isinstance(drivers, dict) or not drivers:
        return False, "No drivers are registered."

    if driver_id is not None:
        if not isinstance(driver_id, str) or not driver_id.strip():
            return False, "Driver ID is invalid."

        requested_id = driver_id.strip().upper()
        selected_driver = get_driver_by_id(drivers, requested_id)

        if selected_driver is None:
            return False, "Driver ID was not found."

        # Keep the exact dictionary key so reports can match the assigned task.
        selected_id = next(
            saved_id for saved_id in drivers
            if isinstance(saved_id, str) and saved_id.strip().upper() == requested_id
        )

        valid_driver, driver_message = validate_driver(selected_driver)
        if not valid_driver:
            return False, driver_message

        if selected_driver["available"] is not True:
            return False, "This driver is busy or unavailable."

        if normalize_zone(selected_driver["zone"]) != normalize_zone(task["zone"]):
            return False, "Driver zone does not match the task zone."
    else:
        eligible = get_eligible_drivers(drivers, task)
        if not eligible:
            return False, "No valid available driver in zone " + task["zone"] + "."
        selected_id, selected_driver = eligible[0]

    charge = calculate_delivery_charge(task["distance"], task["priority"])
    earning = calculate_driver_earning(task["distance"], task["order_amount"])

    if charge is None or earning is None:
        return False, "Could not calculate delivery charge or driver earning."

    # All checks have passed. Update the driver and task together.
    selected_driver["available"] = False
    task["driver_id"] = selected_id
    task["status"] = "assigned"
    task["delivery_charge"] = charge["total"]
    task["delivery_charge_details"] = charge
    task["driver_earning"] = earning["total"]
    task["driver_earning_details"] = earning

    return True, (
        "Task " + task["id"] + " assigned to "
        + selected_driver["name"] + " (" + selected_id + ")."
    )


def update_task_status(drivers, deliveries, task_id, new_status):
    """
    Valid workflow from the assignment:
    pending -> assigned -> picked_up -> delivered
                                      -> failed
    Assignment to 'assigned' must use assign_driver().
    """
    task = get_task_by_id(deliveries, task_id)
    if task is None:
        return False, "Task ID was not found."

    valid, message = validate_task(task)
    if not valid:
        return False, message

    new_status = new_status.strip().lower() if isinstance(new_status, str) else ""

    allowed_transitions = {
        "pending": ("assigned",),
        "assigned": ("picked_up", "failed", "cancelled"),
        "picked_up": ("delivered", "failed"),
        "delivered": (),
        "failed": (),
        "cancelled": (),
    }

    if new_status not in allowed_transitions:
        return False, "Invalid status name."

    if new_status == "assigned":
        return False, "Use the assignment option to assign a driver."

    current_status = task["status"]
    if new_status not in allowed_transitions[current_status]:
        return False, (
            "Cannot change status from " + current_status + " to " + new_status + "."
        )

    # Pickup, delivery and failure all need a real, consistent assigned driver.
    valid_link, link_message = validate_task_driver_link(drivers, task)
    if not valid_link:
        return False, link_message

    driver = drivers[task["driver_id"]]

    # Finished tasks release their driver; do this together with the status change.
    if new_status in ("delivered", "failed", "cancelled"):
        driver["available"] = True

    task["status"] = new_status
    return True, "Task " + task["id"] + " status updated to " + new_status + "."



def reassign_driver(drivers, deliveries, task_id, driver_id=None):
    """Move an assigned task to another eligible driver without losing pricing."""
    task = get_task_by_id(deliveries, task_id)
    if task is None:
        return False, "Task ID was not found."
    if task.get("status") != "assigned":
        return False, "Only an assigned task can be reassigned before pickup."
    valid_link, message = validate_task_driver_link(drivers, task)
    if not valid_link:
        return False, message

    candidates = get_eligible_drivers(drivers, task)
    candidates = [(key, driver) for key, driver in candidates
                  if key != task["driver_id"]]
    if driver_id is not None:
        if not isinstance(driver_id, str) or not driver_id.strip():
            return False, "Driver ID is invalid."
        requested = driver_id.strip().upper()
        requested_pair = next(
            ((key, driver) for key, driver in (drivers or {}).items()
             if isinstance(key, str) and key.strip().upper() == requested),
            None,
        )
        if requested_pair is None:
            return False, "Driver " + requested + " was not found."
        requested_key, requested_driver = requested_pair
        valid_driver, validation_message = validate_driver(requested_driver)
        if not valid_driver:
            return False, "Driver " + requested + " cannot be assigned: " + validation_message
        if requested_key == task["driver_id"]:
            return False, "Driver " + requested + " is already assigned to this task. Choose a different driver."
        if normalize_zone(requested_driver["zone"]) != normalize_zone(task.get("zone")):
            return False, "Driver " + requested + " is in zone " + str(requested_driver["zone"]) + "; task " + task["id"] + " is in zone " + str(task["zone"]) + "."
        if requested_driver["available"] is not True:
            return False, "Driver " + requested + " is not available. Choose an available driver."
        candidates = [(key, driver) for key, driver in candidates
                      if key.strip().upper() == requested]
        if not candidates:
            return False, "Driver " + requested + " is not eligible for reassignment."
    if not candidates:
        return False, "No other valid available driver in zone " + task["zone"] + "."

    new_id, new_driver = candidates[0]
    old_driver = drivers[task["driver_id"]]
    old_driver["available"] = True
    new_driver["available"] = False
    task["driver_id"] = new_id
    return True, "Task " + task["id"] + " reassigned to " + new_driver["name"] + " (" + new_id + ")."


def get_task_charge(task):
    """Return a saved delivery charge, or calculate it from task details."""
    if not isinstance(task, dict):
        return 0

    saved_charge = task.get("delivery_charge")
    if is_number(saved_charge) and saved_charge >= 0:
        return saved_charge

    result = calculate_delivery_charge(
        task.get("distance"), task.get("priority")
    )
    return result["total"] if result else 0


def get_task_estimated_charge(task):
    """Charge that may still be earned: only pending, assigned or picked-up tasks."""
    if not isinstance(task, dict) or task.get("status") not in ESTIMATED_STATUSES:
        return 0
    return get_task_charge(task)


def get_task_revenue(task):
    """Earned revenue: only the charge of delivered tasks. Failed tasks earn nothing."""
    if not isinstance(task, dict) or task.get("status") not in REVENUE_STATUSES:
        return 0
    return get_task_charge(task)


def get_task_earning(task):
    """Driver earnings are counted only after successful delivery."""
    if not isinstance(task, dict) or task.get("status") != "delivered":
        return 0

    saved_earning = task.get("driver_earning")
    if is_number(saved_earning) and saved_earning >= 0:
        return saved_earning

    result = calculate_driver_earning(
        task.get("distance"), task.get("order_amount")
    )
    return result["total"] if result else 0
