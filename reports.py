"""
reports.py
Driver performance, zone reports, dashboard and additional business reports.
"""

from decimal import Decimal

from data import SETTINGS
from validation import (
    validate_task, validate_task_driver_link, validate_driver, normalize_zone
)
from delivery_services import (
    get_task_estimated_charge, get_task_revenue, get_task_earning,
    calculate_total, get_eligible_drivers, to_decimal
)


def sum_distances(distances):
    """Exact kilometre total (Decimal), not rounded to cents like money."""
    return float(sum((to_decimal(d) for d in distances), Decimal("0")))


def get_valid_tasks(deliveries, drivers=None):
    """
    Return valid task dictionaries and safely ignore malformed records.
    When drivers are given, tasks whose driver link is broken (unknown driver,
    delivered with no driver, ...) are skipped so they never count as money.
    """
    if not isinstance(deliveries, list):
        return []

    valid_tasks = []
    for task in deliveries:
        if drivers is None:
            valid, _ = validate_task(task)
        else:
            valid, _ = validate_task_driver_link(drivers, task)
        if valid:
            valid_tasks.append(task)

    return valid_tasks


def get_valid_drivers(drivers):
    """Return valid drivers with usable string IDs."""
    if not isinstance(drivers, dict):
        return []

    valid_drivers = []
    for driver_id, driver in drivers.items():
        valid, _ = validate_driver(driver)
        if isinstance(driver_id, str) and driver_id.strip() and valid:
            valid_drivers.append((driver_id, driver))

    return valid_drivers


def get_driver_report_summary(drivers, deliveries):
    """Return performance metrics for every valid driver."""
    valid_drivers = get_valid_drivers(drivers)
    valid_tasks = get_valid_tasks(deliveries, drivers)

    driver_summaries = []
    for driver_id, driver in valid_drivers:
        driver_tasks = [
            task for task in valid_tasks if task.get("driver_id") == driver_id
        ]
        delivered = [
            task for task in driver_tasks if task.get("status") == "delivered"
        ]
        failed = [
            task for task in driver_tasks if task.get("status") == "failed"
        ]

        # Distance is actual completed delivery distance, not estimates or failed work.
        total_distance = sum_distances(task["distance"] for task in delivered)
        total_earnings = calculate_total(
            *[get_task_earning(task) for task in delivered]
        )
        completed_outcomes = len(delivered) + len(failed)
        completion_rate = (
            len(delivered) / completed_outcomes * 100 if completed_outcomes else 0
        )

        driver_summaries.append({
            "driver_id": driver_id,
            "name": driver["name"],
            "zone": driver["zone"],
            "total_assigned_tasks": len(driver_tasks),
            "delivered_tasks": len(delivered),
            "failed_tasks": len(failed),
            "total_distance": total_distance,
            "total_earnings": total_earnings,
            "completion_rate": completion_rate,
        })

    return {
        "drivers": driver_summaries,
        "has_valid_drivers": bool(valid_drivers),
        "invalid_tasks_skipped": (
            isinstance(deliveries, list) and len(valid_tasks) != len(deliveries)
        ),
        "invalid_drivers_skipped": (
            isinstance(drivers, dict) and len(valid_drivers) != len(drivers)
        ),
    }


def generate_driver_report(drivers, deliveries):
    """Show the required performance information for every valid driver."""
    print("\n========== DRIVER PERFORMANCE ==========")
    summary = get_driver_report_summary(drivers, deliveries)

    if not summary["has_valid_drivers"]:
        print("No valid drivers are available.")
        if summary["invalid_tasks_skipped"]:
            print("Warning: Invalid or inconsistent task records were skipped.")
        if summary["invalid_drivers_skipped"]:
            print("Warning: Invalid driver records were skipped.")
        return

    for driver in summary["drivers"]:
        print("\nDriver:", driver["name"], "(" + driver["driver_id"] + ")")
        print("Zone:", driver["zone"])
        print("Total assigned tasks (all statuses, incl. open and cancelled):", driver["total_assigned_tasks"])
        print("Delivered tasks:", driver["delivered_tasks"])
        print("Failed tasks:", driver["failed_tasks"])
        print("Delivered-task distance:", format_distance(driver["total_distance"]), "km")
        print("Total earnings:", SETTINGS["currency"] + format(driver["total_earnings"], ".2f"))
        print("Completion rate (delivered / delivered + failed):", format(driver["completion_rate"], ".1f") + "%")

    if summary["invalid_tasks_skipped"]:
        print("\nWarning: Invalid or inconsistent task records were skipped.")
    if summary["invalid_drivers_skipped"]:
        print("Warning: Invalid driver records were skipped.")


def get_zone_report_summary(drivers, deliveries):
    """
    Return unique zones, task counts, estimated charges and earned revenue.
    Earned revenue = delivered tasks only. Estimated charges = open tasks
    (pending, assigned, picked up). Failed tasks count as neither.
    """
    valid_drivers = get_valid_drivers(drivers)
    valid_tasks = get_valid_tasks(deliveries, drivers)

    zones = sorted(
        {normalize_zone(task["zone"]) for task in valid_tasks}
        | {normalize_zone(driver["zone"]) for driver_id, driver in valid_drivers}
    )

    zone_revenue = {}
    zone_summaries = []
    for zone in zones:
        zone_tasks = [
            task for task in valid_tasks if normalize_zone(task["zone"]) == zone
        ]
        estimated = calculate_total(
            *[get_task_estimated_charge(task) for task in zone_tasks]
        )
        earned = calculate_total(
            *[get_task_revenue(task) for task in zone_tasks]
        )
        failed_count = len([t for t in zone_tasks if t["status"] == "failed"])
        cancelled_count = len([t for t in zone_tasks if t["status"] == "cancelled"])
        zone_revenue[zone] = earned
        zone_summaries.append({
            "zone": zone,
            "task_count": len(zone_tasks),
            "estimated_charges": estimated,
            "earned_revenue": earned,
            "failed_tasks": failed_count,
            "cancelled_tasks": cancelled_count,
        })

    if zone_revenue and max(zone_revenue.values()) > 0:
        best = sorted(zone_revenue.items(), key=lambda item: (-item[1], item[0]))[0][0]
    else:
        best = "No earned revenue yet"

    return {
        "zones": zones,
        "zone_summaries": zone_summaries,
        "highest_revenue_zone": best,
        "invalid_tasks_skipped": (
            isinstance(deliveries, list) and len(valid_tasks) != len(deliveries)
        ),
        "invalid_drivers_skipped": (
            isinstance(drivers, dict) and len(valid_drivers) != len(drivers)
        ),
    }


def generate_zone_report(drivers, deliveries):
    """
    Show unique zones, task counts, estimated charges and earned revenue.
    Earned revenue = delivered tasks only. Estimated charges = open tasks
    (pending, assigned, picked up). Failed tasks count as neither.
    """
    print("\n========== ZONE REPORT ==========")
    summary = get_zone_report_summary(drivers, deliveries)

    if not summary["zones"]:
        print("No zone data is available.")
        if summary["invalid_tasks_skipped"]:
            print("Warning: Invalid or inconsistent task records were skipped.")
        if summary["invalid_drivers_skipped"]:
            print("Warning: Invalid driver records were skipped.")
        return

    print("Unique delivery zones:", ", ".join(summary["zones"]))
    for zone in summary["zone_summaries"]:
        print("\nZone:", zone["zone"])
        print("Number of tasks:", zone["task_count"])
        print("Estimated charges (open tasks):", SETTINGS["currency"] + format(zone["estimated_charges"], ".2f"))
        print("Earned revenue (delivered):", SETTINGS["currency"] + format(zone["earned_revenue"], ".2f"))
        print("Failed tasks (no revenue):", zone["failed_tasks"])
        print("Cancelled tasks (no revenue):", zone["cancelled_tasks"])

    print("\nHighest Revenue Zone:", summary["highest_revenue_zone"])
    if summary["invalid_tasks_skipped"]:
        print("Warning: Invalid or inconsistent task records were skipped.")
    if summary["invalid_drivers_skipped"]:
        print("Warning: Invalid driver records were skipped.")


def get_delivery_dashboard_summary(drivers, deliveries):
    """Return all calculated dashboard metrics."""
    valid_tasks = get_valid_tasks(deliveries, drivers)
    valid_drivers = get_valid_drivers(drivers)
    statuses = ("pending", "assigned", "picked_up", "delivered", "failed", "cancelled")
    status_counts = {
        status: len([task for task in valid_tasks if task["status"] == status])
        for status in statuses
    }

    total_order_value = calculate_total(
        *[task["order_amount"] for task in valid_tasks]
    )
    total_charges = calculate_total(
        *[get_task_estimated_charge(task) for task in valid_tasks]
    )
    total_revenue = calculate_total(
        *[get_task_revenue(task) for task in valid_tasks]
    )
    total_earnings = calculate_total(
        *[get_task_earning(task) for task in valid_tasks]
    )

    driver_totals = []
    for driver_id, driver in valid_drivers:
        driver_tasks = [
            task for task in valid_tasks if task.get("driver_id") == driver_id
        ]
        delivered_count = len([
            task for task in driver_tasks if task["status"] == "delivered"
        ])
        earnings = calculate_total(
            *[get_task_earning(task) for task in driver_tasks]
        )
        driver_totals.append((driver_id, driver, delivered_count, earnings))
    driver_totals.sort(key=lambda item: (-item[2], -item[3], item[0]))
    top_driver = (
        driver_totals[0][1]["name"]
        if driver_totals and driver_totals[0][2] > 0
        else "No completed deliveries yet"
    )

    # Reuse the zone report's exact-decimal aggregation and tie-breaking.
    highest_zone = get_zone_report_summary(drivers, deliveries)["highest_revenue_zone"]

    average_distance = (
        sum_distances(task["distance"] for task in valid_tasks)
        / len(valid_tasks) if valid_tasks else 0
    )
    unassigned = [
        task for task in valid_tasks
        if task.get("driver_id") is None and task["status"] == "pending"
    ]
    available_count = len([
        driver for driver_id, driver in valid_drivers
        if driver["available"] is True
    ])
    # "Busy" means actively handling an assigned or picked-up task.
    # A driver marked unavailable without an active task (for example, off duty)
    # must not be counted as busy.
    active_driver_ids = {
        task.get("driver_id")
        for task in valid_tasks
        if task.get("driver_id") is not None
        and task.get("status") in ("assigned", "picked_up")
    }
    busy_count = sum(
        1 for driver_id, driver in valid_drivers
        if driver_id in active_driver_ids
    )
    urgent_count = len([
        task for task in valid_tasks if task["priority"] == "urgent"
    ])
    unassignable = [
        task for task in unassigned if not get_eligible_drivers(
            {driver_id: driver for driver_id, driver in valid_drivers}, task
        )
    ]
    average_order = total_order_value / len(valid_tasks) if valid_tasks else 0

    if valid_tasks:
        longest = max(valid_tasks, key=lambda task: task["distance"])
        highest_order = max(valid_tasks, key=lambda task: task["order_amount"])
        longest_delivery = {"id": longest["id"], "distance": longest["distance"]}
        highest_value_order = {
            "id": highest_order["id"],
            "order_amount": highest_order["order_amount"],
        }
    else:
        longest_delivery = None
        highest_value_order = None

    return {
        "total_tasks": len(valid_tasks),
        "status_counts": status_counts,
        "total_order_value": total_order_value,
        "estimated_charges": total_charges,
        "earned_revenue": total_revenue,
        "total_driver_earnings": total_earnings,
        "top_driver": top_driver,
        "highest_revenue_zone": highest_zone,
        "average_delivery_distance": average_distance,
        "unassigned_tasks": [task["id"] for task in unassigned],
        "available_drivers": available_count,
        "busy_drivers": busy_count,
        "urgent_deliveries": urgent_count,
        "unassigned_pending_tasks": len(unassigned),
        "pending_tasks_with_no_eligible_driver": len(unassignable),
        "average_order_amount": average_order,
        "longest_delivery": longest_delivery,
        "highest_value_order": highest_value_order,
        "invalid_tasks_skipped": (
            isinstance(deliveries, list) and len(valid_tasks) != len(deliveries)
        ),
        "invalid_drivers_skipped": (
            isinstance(drivers, dict) and len(valid_drivers) != len(drivers)
        ),
    }


def generate_delivery_dashboard(drivers, deliveries):
    """Display all required dashboard values and additional business metrics."""
    print("\n========== DELIVERY DASHBOARD ==========")
    summary = get_delivery_dashboard_summary(drivers, deliveries)
    status_counts = summary["status_counts"]

    print("Total Tasks:", summary["total_tasks"])
    print("Pending:", status_counts["pending"])
    print("Assigned:", status_counts["assigned"])
    print("Picked Up:", status_counts["picked_up"])
    print("Delivered:", status_counts["delivered"])
    print("Failed:", status_counts["failed"])
    print("Cancelled:", status_counts["cancelled"])
    print("Total Order Value:", SETTINGS["currency"] + format(summary["total_order_value"], ".2f"))
    print("Estimated Charges (Open Tasks):", SETTINGS["currency"] + format(summary["estimated_charges"], ".2f"))
    print("Earned Revenue (Delivered):", SETTINGS["currency"] + format(summary["earned_revenue"], ".2f"))
    print("Total Driver Earnings:", SETTINGS["currency"] + format(summary["total_driver_earnings"], ".2f"))
    print("Top Driver:", summary["top_driver"])
    print("Highest Revenue Zone:", summary["highest_revenue_zone"])
    print("Average Delivery Distance:", format_distance(summary["average_delivery_distance"]), "km")

    print("\nUnassigned Pending Tasks:", summary["unassigned_pending_tasks"])
    if summary["unassigned_tasks"]:
        for task_id in summary["unassigned_tasks"]:
            print("-", task_id)
    else:
        print("None")

    print("\nAvailable Drivers:", summary["available_drivers"])
    print("Busy Drivers:", summary["busy_drivers"])
    print("Urgent Deliveries:", summary["urgent_deliveries"])
    print(
        "Pending Tasks With No Eligible Driver Right Now:",
        summary["pending_tasks_with_no_eligible_driver"],
    )
    print("Average Order Amount:", SETTINGS["currency"] + format(summary["average_order_amount"], ".2f"))

    longest = summary["longest_delivery"]
    highest_order = summary["highest_value_order"]
    if longest is not None and highest_order is not None:
        print("Longest Delivery:", longest["id"], "-", format_distance(longest["distance"]), "km")
        print(
            "Highest-Value Order:", highest_order["id"], "-",
            SETTINGS["currency"] + format(highest_order["order_amount"], ".2f"),
        )
    else:
        print("Longest Delivery: No delivery data")
        print("Highest-Value Order: No delivery data")

    if summary["invalid_tasks_skipped"]:
        print("Warning: Invalid or inconsistent task records were skipped.")
    if summary["invalid_drivers_skipped"]:
        print("Warning: Invalid driver records were skipped.")

    print("=========================================")


def format_distance(distance):
    """Format whole kilometres compactly while retaining precision for fractions."""
    value = float(distance)
    return str(int(value)) if value.is_integer() else format(value, ".2f")


def list_all_tasks(deliveries):
    """Print valid tasks and skip malformed records."""
    print("\n========== ALL DELIVERY TASKS ==========")

    valid_tasks = get_valid_tasks(deliveries)
    if not valid_tasks:
        print("There are no valid delivery tasks.")
        return

    for task in valid_tasks:
        print(
            task["id"],
            "| Customer:", task["customer"],
            "| Zone:", task["zone"],
            "| Status:", task["status"],
            "| Driver:", task.get("driver_id") or "Not assigned",
            "| Distance:", format_distance(task["distance"]), "km",
            "| Priority:", task["priority"],
            "| Order:", SETTINGS["currency"] + format(task["order_amount"], ".2f"),
            "| Charge:", SETTINGS["currency"] + format(get_task_estimated_charge(task) or get_task_revenue(task), ".2f"),
        )

    if isinstance(deliveries, list) and len(valid_tasks) != len(deliveries):
        print("Warning: Invalid task records were skipped.")
