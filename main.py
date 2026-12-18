"""
main.py
Program entry point. Run from this folder using: python main.py
"""

from data import (drivers as starter_drivers, deliveries as starter_deliveries, SETTINGS, MAX_DISTANCE_KM, MAX_ORDER_AMOUNT)
from storage import Repository
from auth import authenticate, change_admin_password, create_admin, require_role
from getpass import getpass
from validation import (
    read_menu_choice, read_non_negative_number,
    get_driver_by_id, get_task_by_id, validate_driver
)
from delivery_services import assign_driver, update_task_status, add_task, reassign_driver
from reports import (
    generate_driver_report, generate_zone_report,
    generate_delivery_dashboard, list_all_tasks
)

# Keep module-level collections for existing handlers and tests.
drivers = starter_drivers
deliveries = starter_deliveries


def money(amount):
    """Format a number as money."""
    return SETTINGS["currency"] + format(amount, ".2f")


def show_menu():
    """Display the main menu."""
    print("\n========== DELIVERY MANAGEMENT SYSTEM ==========")
    print("1. View all delivery tasks")
    print("2. Assign a driver to a task")
    print("3. Update a task status")
    print("4. View driver performance report")
    print("5. View zone report")
    print("6. View delivery dashboard")
    print("7. View driver details")
    print("8. Add a new delivery task")
    print("9. Reassign an assigned task")
    print("10. Change administrator password")
    print("11. View recent security audit events")
    print("0. Exit")
    print("=================================================")


def handle_assignment():
    task_id = input("Enter task ID: ").strip().upper()
    driver_id = input(
        "Enter driver ID (press Enter for automatic selection): "
    ).strip().upper()

    success, message = assign_driver(
        drivers, deliveries, task_id, driver_id or None
    )
    print(message)

    if success:
        task = get_task_by_id(deliveries, task_id)
        if task:
            details = task["delivery_charge_details"]
            print("\nDelivery charge breakdown:")
            print("Base charge:", money(details["base_charge"]))
            print("Progressive distance charge:", money(details["distance_charge"]))
            print("Urgent surcharge:", money(details["priority_surcharge"]))
            print("Final delivery charge:", money(details["total"]))
            print("Estimated driver earning:", money(task["driver_earning"]))


def handle_status_update():
    task_id = input("Enter task ID: ").strip().upper()
    new_status = input(
        "Enter new status (picked_up, delivered, failed, cancelled): "
    ).strip().lower()

    _, message = update_task_status(
        drivers, deliveries, task_id, new_status
    )
    print(message)


def handle_add_task():
    task_id = input("New task ID (example TASK004): ").strip().upper()
    if get_task_by_id(deliveries, task_id) is not None:
        print("A task with this ID already exists. Please choose a different ID.")
        return

    customer = input("Customer name: ").strip()
    zone = input("Zone: ").strip()

    while True:
        distance = read_non_negative_number(
            "Distance in km (max " + str(MAX_DISTANCE_KM) + "): ",
            max_value=MAX_DISTANCE_KM,
        )
        if distance is not None:
            break
        print("Please re-enter the distance; your other entries are saved.")

    while True:
        order_amount = read_non_negative_number(
            "Order amount (max " + str(MAX_ORDER_AMOUNT) + "): ",
            max_value=MAX_ORDER_AMOUNT,
        )
        if order_amount is not None:
            break
        print("Please re-enter the order amount; your other entries are saved.")

    while True:
        priority = input("Priority (normal/urgent): ").strip().lower()
        if priority in ("normal", "urgent"):
            break
        print("Priority must be normal or urgent.")

    _, message = add_task(
        deliveries, task_id, customer, zone,
        distance, order_amount, priority
    )
    print(message)


def handle_reassign_task():
    task_id = input("Enter assigned task ID: ").strip().upper()
    driver_id = input(
        "New driver ID (press Enter for best available driver): "
    ).strip().upper()
    _, message = reassign_driver(
        drivers, deliveries, task_id, driver_id or None
    )
    print(message)



def show_driver_details():
    driver_id = input("Enter driver ID: ").strip().upper()
    driver = get_driver_by_id(drivers, driver_id)

    if driver is None:
        print("Driver ID was not found.")
        return

    valid, message = validate_driver(driver)
    if not valid:
        print("Cannot display this driver:", message)
        return

    availability = "Available" if driver["available"] else "Busy"
    print("\nDriver ID:", driver_id)
    print("Name:", driver["name"])
    print("Zone:", driver["zone"])
    print("Rating:", driver["rating"])
    print("Availability:", availability)



def handle_change_admin_password(repository, session):
    """Prompt for current and new password without echoing secrets."""
    current_password = getpass("Current password: ")
    new_password = getpass("New password (12+ characters): ")
    confirmation = getpass("Confirm new password: ")
    if new_password != confirmation:
        print("New passwords do not match.")
        return
    try:
        change_admin_password(repository, session.username, current_password, new_password)
        print("Administrator password changed successfully.")
    except ValueError as error:
        print(str(error))


def handle_audit_events(repository):
    """Display a bounded list of security events without credential data."""
    for event in repository.list_audit_events(50):
        print("{occurred_at} | {username} | {event_type} | {outcome} | {details}".format(**event))


def main():
    """Keep displaying the menu and persist changes after every operation."""
    global drivers, deliveries
    repository = Repository()
    print("Welcome to the Delivery & Driver Allocation Management System.")
    print("Saved data is loaded from the local SQLite database.")

    # Bootstrap one administrator on first launch; subsequent runs require login.
    if repository.user_count() == 0:
        print("\nFirst-time setup: create the administrator account.")
        while True:
            username = input("Administrator username: ").strip()
            password = getpass("Administrator password (12+ characters): ")
            confirmation = getpass("Confirm password: ")
            if password != confirmation:
                print("Passwords do not match. Try again.")
                continue
            try:
                create_admin(repository, username, password)
                print("Administrator account created.")
                break
            except ValueError as error:
                print(str(error))
                return

    session = None
    for attempt in range(3):
        username = input("Username: ").strip()
        password = getpass("Password: ")
        session = authenticate(repository, username, password)
        if session is not None:
            break
        print("Invalid username or password.")
    if session is None:
        print("Too many failed login attempts. Exiting.")
        return
    try:
        require_role(session, "admin")
    except PermissionError as error:
        print(str(error))
        return

    # Operational records are not read into application memory until login succeeds.
    drivers, deliveries = repository.load_state(starter_drivers, starter_deliveries)

    while True:
        require_role(session, "admin")
        show_menu()
        choice = read_menu_choice()

        if choice == 1:
            list_all_tasks(deliveries)
        elif choice == 2:
            handle_assignment()
        elif choice == 3:
            handle_status_update()
        elif choice == 4:
            generate_driver_report(drivers, deliveries)
        elif choice == 5:
            generate_zone_report(drivers, deliveries)
        elif choice == 6:
            generate_delivery_dashboard(drivers, deliveries)
        elif choice == 7:
            show_driver_details()
        elif choice == 8:
            handle_add_task()
        elif choice == 9:
            handle_reassign_task()
        elif choice == 10:
            handle_change_admin_password(repository, session)
        elif choice == 11:
            handle_audit_events(repository)
        elif choice == 0:
            print("Thank you for using the Delivery Management System.")
            break
        elif choice is not None:
            print("Invalid menu option. Choose a number from 0 to 11.")

        # Persist after each menu operation, including read-only operations. This
        # keeps the save boundary simple and ensures mutations survive restarts.
        repository.save_state(drivers, deliveries)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("\nProgram closed.")
