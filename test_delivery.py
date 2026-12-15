"""
test_delivery.py
Regression tests. Run from this folder with:  python -m unittest -v
Uses only the standard library. Every test works on fresh copies of the data.
"""

import contextlib
import copy
import io
import unittest
from unittest.mock import patch

import data
from delivery_services import (
    add_task, assign_driver, update_task_status, reassign_driver, calculate_delivery_charge,
    calculate_driver_earning, get_eligible_drivers, get_task_revenue,
    get_task_estimated_charge, calculate_total,
)
from reports import (
    generate_delivery_dashboard, generate_zone_report,
    get_driver_report_summary, get_zone_report_summary,
    get_delivery_dashboard_summary, list_all_tasks,
)
from validation import validate_task, validate_driver, validate_task_driver_link, is_number


def fresh_data():
    return copy.deepcopy(data.drivers), copy.deepcopy(data.deliveries)


def capture(function, *args):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        function(*args)
    return buffer.getvalue()


def deliver(drivers, deliveries, task_id):
    """Run a task through the full legal workflow."""
    assert assign_driver(drivers, deliveries, task_id)[0]
    assert update_task_status(drivers, deliveries, task_id, "picked_up")[0]
    assert update_task_status(drivers, deliveries, task_id, "delivered")[0]


class AllocationTests(unittest.TestCase):
    def setUp(self):
        self.drivers, self.deliveries = fresh_data()

    def test_highest_rated_available_driver_in_zone_is_chosen(self):
        ok, _ = assign_driver(self.drivers, self.deliveries, "TASK001")
        self.assertTrue(ok)
        self.assertEqual(self.deliveries[0]["driver_id"], "D001")  # 4.8 beats 4.2
        self.assertFalse(self.drivers["D001"]["available"])

    def test_rating_tie_picks_smaller_driver_id(self):
        self.drivers["D004"]["rating"] = 4.8
        eligible = get_eligible_drivers(self.drivers, self.deliveries[0])
        self.assertEqual([d_id for d_id, _ in eligible], ["D001", "D004"])

    def test_unavailable_driver_is_skipped(self):
        # D003 has the best rating in zone A but is unavailable.
        eligible = get_eligible_drivers(self.drivers, self.deliveries[0])
        self.assertNotIn("D003", [d_id for d_id, _ in eligible])

    def test_wrong_zone_driver_is_rejected(self):
        ok, message = assign_driver(self.drivers, self.deliveries, "TASK001", "D002")
        self.assertFalse(ok)
        self.assertIn("zone", message)
        self.assertIsNone(self.deliveries[0]["driver_id"])

    def test_busy_driver_is_rejected_when_requested(self):
        ok, _ = assign_driver(self.drivers, self.deliveries, "TASK001", "D003")
        self.assertFalse(ok)

    def test_no_driver_in_zone(self):
        for driver in self.drivers.values():
            driver["available"] = False
        ok, _ = assign_driver(self.drivers, self.deliveries, "TASK001")
        self.assertFalse(ok)
        self.assertEqual(self.deliveries[0]["status"], "pending")

    def test_duplicate_assignment_is_rejected(self):
        self.assertTrue(assign_driver(self.drivers, self.deliveries, "TASK001")[0])
        ok, _ = assign_driver(self.drivers, self.deliveries, "TASK001")
        self.assertFalse(ok)

    def test_failed_assignment_changes_nothing(self):
        self.drivers["D001"]["rating"] = "high"
        before_drivers = copy.deepcopy(self.drivers)
        ok, _ = assign_driver(self.drivers, self.deliveries, "TASK001", "D001")
        self.assertFalse(ok)
        self.assertEqual(self.drivers, before_drivers)
        self.assertEqual(self.deliveries[0]["status"], "pending")

    def test_malformed_driver_is_skipped_in_automatic_allocation(self):
        self.drivers["D001"]["rating"] = "high"
        ok, _ = assign_driver(self.drivers, self.deliveries, "TASK001")
        self.assertTrue(ok)
        self.assertEqual(self.deliveries[0]["driver_id"], "D004")


class DriverValidationTests(unittest.TestCase):
    def test_bad_driver_fields_are_rejected(self):
        good = {"name": "A", "zone": "A", "available": True, "rating": 4}
        self.assertTrue(validate_driver(good)[0])
        for field, bad in (("name", ""), ("zone", 5), ("available", "yes"),
                           ("rating", "high"), ("rating", float("nan")),
                           ("rating", float("inf")), ("rating", 9),
                           ("rating", True)):
            driver = dict(good, **{field: bad})
            self.assertFalse(validate_driver(driver)[0], (field, bad))


class StatusTransitionTests(unittest.TestCase):
    def setUp(self):
        self.drivers, self.deliveries = fresh_data()

    def test_pending_cannot_be_set_to_assigned_by_status_update(self):
        ok, _ = update_task_status(self.drivers, self.deliveries, "TASK001", "assigned")
        self.assertFalse(ok)
        self.assertEqual(self.deliveries[0]["status"], "pending")
        self.assertIsNone(self.deliveries[0]["driver_id"])

    def test_forbidden_transitions(self):
        for status in ("picked_up", "delivered", "failed"):
            ok, _ = update_task_status(self.drivers, self.deliveries, "TASK001", status)
            self.assertFalse(ok, status)
        assign_driver(self.drivers, self.deliveries, "TASK001")
        for status in ("delivered", "pending"):
            ok, _ = update_task_status(self.drivers, self.deliveries, "TASK001", status)
            self.assertFalse(ok, status)

    def test_final_states_cannot_change(self):
        deliver(self.drivers, self.deliveries, "TASK001")
        for status in ("pending", "assigned", "picked_up", "delivered", "failed", "cancelled"):
            ok, _ = update_task_status(self.drivers, self.deliveries, "TASK001", status)
            self.assertFalse(ok, status)

    def test_invalid_status_name(self):
        ok, _ = update_task_status(self.drivers, self.deliveries, "TASK001", "teleported")
        self.assertFalse(ok)

    def test_driver_released_after_delivered(self):
        deliver(self.drivers, self.deliveries, "TASK001")
        self.assertTrue(self.drivers["D001"]["available"])

    def test_driver_released_after_failed(self):
        assign_driver(self.drivers, self.deliveries, "TASK001")
        update_task_status(self.drivers, self.deliveries, "TASK001", "picked_up")
        update_task_status(self.drivers, self.deliveries, "TASK001", "failed")
        self.assertTrue(self.drivers["D001"]["available"])

    def test_pickup_requires_a_real_driver(self):
        assign_driver(self.drivers, self.deliveries, "TASK001")
        self.deliveries[0]["driver_id"] = "D999"
        ok, _ = update_task_status(self.drivers, self.deliveries, "TASK001", "picked_up")
        self.assertFalse(ok)

    def test_driver_availability_mismatch_blocks_progress(self):
        assign_driver(self.drivers, self.deliveries, "TASK001")
        self.drivers["D001"]["available"] = True
        ok, _ = update_task_status(self.drivers, self.deliveries, "TASK001", "picked_up")
        self.assertFalse(ok)


class ConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.drivers, self.deliveries = fresh_data()

    def test_non_pending_task_without_driver_is_invalid(self):
        for status in ("assigned", "picked_up", "delivered", "failed"):
            task = dict(self.deliveries[0], status=status, driver_id=None)
            self.assertFalse(validate_task(task)[0], status)

    def test_pending_task_with_driver_is_invalid(self):
        task = dict(self.deliveries[0], driver_id="D001")
        self.assertFalse(validate_task(task)[0])

    def test_unknown_driver_link_is_invalid(self):
        task = dict(self.deliveries[0], status="delivered", driver_id="D999")
        self.assertFalse(validate_task_driver_link(self.drivers, task)[0])

    def test_driver_id_must_match_the_exact_key(self):
        task = dict(self.deliveries[0], status="delivered", driver_id="d001")
        self.assertFalse(validate_task_driver_link(self.drivers, task)[0])
        self.deliveries[0].update(status="delivered", driver_id="d001")
        output = capture(generate_delivery_dashboard, self.drivers, self.deliveries)
        self.assertIn("Total Driver Earnings: $0.00", output)

    def test_delivered_task_without_driver_earns_nothing_in_reports(self):
        self.deliveries[0].update(status="delivered", driver_id=None)
        output = capture(generate_delivery_dashboard, self.drivers, self.deliveries)
        self.assertIn("Total Driver Earnings: $0.00", output)
        self.assertIn("Earned Revenue (Delivered): $0.00", output)
        self.assertIn("Warning", output)


class FinancialReportTests(unittest.TestCase):
    def setUp(self):
        self.drivers, self.deliveries = fresh_data()

    def test_pending_tasks_are_estimates_not_revenue(self):
        zone_output = capture(generate_zone_report, self.drivers, self.deliveries)
        self.assertIn("Earned revenue (delivered): $0.00", zone_output)
        self.assertIn("Highest Revenue Zone: No earned revenue yet", zone_output)
        self.assertIn("Estimated charges (open tasks): $22.00", zone_output)  # zone A
        self.assertIn("Estimated charges (open tasks): $26.88", zone_output)  # zone B

    def test_dashboard_has_no_revenue_before_delivery(self):
        output = capture(generate_delivery_dashboard, self.drivers, self.deliveries)
        self.assertIn("Earned Revenue (Delivered): $0.00", output)
        self.assertIn("Highest Revenue Zone: No earned revenue yet", output)
        self.assertIn("Total Driver Earnings: $0.00", output)

    def test_delivered_task_becomes_revenue(self):
        deliver(self.drivers, self.deliveries, "TASK001")  # 4 km normal = $9.00
        task = self.deliveries[0]
        self.assertEqual(get_task_revenue(task), 9.0)
        self.assertEqual(get_task_estimated_charge(task), 0)
        output = capture(generate_zone_report, self.drivers, self.deliveries)
        self.assertIn("Earned revenue (delivered): $9.00", output)
        self.assertIn("Highest Revenue Zone: A", output)

    def test_failed_task_earns_and_estimates_nothing(self):
        assign_driver(self.drivers, self.deliveries, "TASK002")
        update_task_status(self.drivers, self.deliveries, "TASK002", "picked_up")
        update_task_status(self.drivers, self.deliveries, "TASK002", "failed")
        task = self.deliveries[1]
        self.assertEqual(get_task_revenue(task), 0)
        self.assertEqual(get_task_estimated_charge(task), 0)
        output = capture(generate_zone_report, self.drivers, self.deliveries)
        self.assertIn("Failed tasks (no revenue): 1", output)
        self.assertIn("Highest Revenue Zone: No earned revenue yet", output)

    def test_zone_ranking_uses_earned_revenue_only(self):
        # Zone B has the biggest estimate, but only zone A delivers.
        deliver(self.drivers, self.deliveries, "TASK001")
        output = capture(generate_delivery_dashboard, self.drivers, self.deliveries)
        self.assertIn("Highest Revenue Zone: A", output)

    def test_unassigned_pending_label(self):
        output = capture(generate_delivery_dashboard, self.drivers, self.deliveries)
        self.assertIn("Unassigned Pending Tasks: 3", output)
        self.assertNotIn("Could Not Be Assigned", output)


class ReportSummaryTests(unittest.TestCase):
    def setUp(self):
        self.drivers, self.deliveries = fresh_data()

    def test_driver_summary_reports_deliveries_failures_and_earnings(self):
        deliver(self.drivers, self.deliveries, "TASK001")
        self.assertTrue(assign_driver(self.drivers, self.deliveries, "TASK002")[0])
        update_task_status(self.drivers, self.deliveries, "TASK002", "picked_up")
        update_task_status(self.drivers, self.deliveries, "TASK002", "failed")

        summary = get_driver_report_summary(self.drivers, self.deliveries)
        drivers_by_id = {driver["driver_id"]: driver for driver in summary["drivers"]}

        self.assertEqual(drivers_by_id["D001"]["total_assigned_tasks"], 1)
        self.assertEqual(drivers_by_id["D001"]["delivered_tasks"], 1)
        self.assertEqual(drivers_by_id["D001"]["total_distance"], 4.0)
        self.assertEqual(drivers_by_id["D001"]["total_earnings"], 6.2)
        self.assertEqual(drivers_by_id["D001"]["completion_rate"], 100.0)
        self.assertEqual(drivers_by_id["D002"]["failed_tasks"], 1)
        self.assertEqual(drivers_by_id["D002"]["total_earnings"], 0.0)
        self.assertFalse(summary["invalid_tasks_skipped"])

    def test_zone_summary_separates_open_estimates_from_earned_revenue(self):
        deliver(self.drivers, self.deliveries, "TASK001")
        self.assertTrue(assign_driver(self.drivers, self.deliveries, "TASK002")[0])
        update_task_status(self.drivers, self.deliveries, "TASK002", "picked_up")
        update_task_status(self.drivers, self.deliveries, "TASK002", "failed")

        summary = get_zone_report_summary(self.drivers, self.deliveries)
        zones_by_name = {
            zone["zone"]: zone for zone in summary["zone_summaries"]
        }

        self.assertEqual(summary["zones"], ["A", "B"])
        self.assertEqual(zones_by_name["A"]["task_count"], 2)
        self.assertEqual(zones_by_name["A"]["estimated_charges"], 13.0)
        self.assertEqual(zones_by_name["A"]["earned_revenue"], 9.0)
        self.assertEqual(zones_by_name["B"]["failed_tasks"], 1)
        self.assertEqual(zones_by_name["B"]["estimated_charges"], 0.0)
        self.assertEqual(zones_by_name["B"]["earned_revenue"], 0.0)
        self.assertEqual(summary["highest_revenue_zone"], "A")

    def test_dashboard_summary_returns_metrics_and_excludes_invalid_links(self):
        deliver(self.drivers, self.deliveries, "TASK001")
        self.assertTrue(assign_driver(self.drivers, self.deliveries, "TASK002")[0])
        update_task_status(self.drivers, self.deliveries, "TASK002", "picked_up")
        update_task_status(self.drivers, self.deliveries, "TASK002", "failed")

        summary = get_delivery_dashboard_summary(self.drivers, self.deliveries)
        self.assertEqual(summary["total_tasks"], 3)
        self.assertEqual(summary["status_counts"]["delivered"], 1)
        self.assertEqual(summary["status_counts"]["failed"], 1)
        self.assertEqual(summary["status_counts"]["pending"], 1)
        self.assertEqual(summary["earned_revenue"], 9.0)
        self.assertEqual(summary["estimated_charges"], 13.0)
        self.assertEqual(summary["total_driver_earnings"], 6.2)
        self.assertEqual(summary["top_driver"], "Ali")
        self.assertEqual(summary["highest_revenue_zone"], "A")
        self.assertEqual(summary["unassigned_tasks"], ["TASK003"])
        self.assertEqual(summary["longest_delivery"], {
            "id": "TASK002",
            "distance": 12,
        })

        self.deliveries[0]["driver_id"] = "d001"
        invalid_link_summary = get_delivery_dashboard_summary(
            self.drivers, self.deliveries
        )
        self.assertEqual(invalid_link_summary["total_tasks"], 2)
        self.assertEqual(invalid_link_summary["earned_revenue"], 0.0)
        self.assertTrue(invalid_link_summary["invalid_tasks_skipped"])

    def test_summaries_handle_invalid_collections(self):
        driver_summary = get_driver_report_summary(None, None)
        zone_summary = get_zone_report_summary(None, None)
        dashboard_summary = get_delivery_dashboard_summary(None, None)

        self.assertEqual(driver_summary["drivers"], [])
        self.assertFalse(driver_summary["has_valid_drivers"])
        self.assertEqual(zone_summary["zones"], [])
        self.assertEqual(zone_summary["zone_summaries"], [])
        self.assertEqual(
            zone_summary["highest_revenue_zone"], "No earned revenue yet"
        )
        self.assertEqual(dashboard_summary["total_tasks"], 0)
        self.assertEqual(dashboard_summary["status_counts"]["pending"], 0)
        self.assertEqual(dashboard_summary["longest_delivery"], None)


class NumberAndOptionTests(unittest.TestCase):
    def test_non_finite_numbers_are_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            self.assertIsNone(calculate_delivery_charge(bad))
            self.assertIsNone(calculate_delivery_charge(5, base_charge=bad))
            self.assertIsNone(calculate_delivery_charge(5, urgent_surcharge=bad))
            self.assertIsNone(calculate_driver_earning(bad, 10))
            self.assertIsNone(calculate_driver_earning(5, bad))
            self.assertIsNone(calculate_driver_earning(5, 10, bonus_rate=bad))
            ok, _ = add_task([], "T1", "C", "A", bad, 10)
            self.assertFalse(ok)
            ok, _ = add_task([], "T1", "C", "A", 5, bad)
            self.assertFalse(ok)

    def test_unknown_negative_and_wrong_type_options_are_rejected(self):
        self.assertIsNone(calculate_delivery_charge(5, bogus=1))
        self.assertIsNone(calculate_delivery_charge(5, base_charge=-1))
        self.assertIsNone(calculate_delivery_charge(5, base_charge="5"))
        self.assertIsNone(calculate_delivery_charge(5, urgent_surcharge=True))
        self.assertIsNone(calculate_driver_earning(5, 10, bogus=1))
        self.assertIsNone(calculate_driver_earning(5, 10, base_earning=-1))
        self.assertIsNone(calculate_driver_earning(5, 10, bonus_limit="x"))

    def test_valid_options_still_work(self):
        result = calculate_delivery_charge(4, base_charge=10)
        self.assertEqual(result["total"], 14.0)

    def test_progressive_charge_examples_from_notes(self):
        self.assertEqual(calculate_delivery_charge(12)["total"], 21.5)
        self.assertEqual(calculate_delivery_charge(12, "urgent")["total"], 26.88)
        self.assertEqual(calculate_driver_earning(7, 200)["total"], 10.34)


class OverflowAndZoneTests(unittest.TestCase):
    def test_arbitrarily_large_integer_is_handled_without_overflow(self):
        huge_integer = 10 ** 1000
        # Integers are finite, but application-specific limits still reject them.
        self.assertTrue(is_number(huge_integer))
        self.assertFalse(is_number(True))
        self.assertIsNone(calculate_delivery_charge(huge_integer))
        self.assertIsNone(calculate_driver_earning(1, huge_integer))
        task = {
            "id": "HUGE", "customer": "Customer", "zone": "A",
            "distance": huge_integer, "order_amount": 1,
            "priority": "normal", "status": "pending", "driver_id": None,
        }
        self.assertFalse(validate_task(task)[0])

    def test_huge_finite_values_cannot_overflow_to_infinity(self):
        self.assertIsNone(calculate_delivery_charge(1e308))
        self.assertIsNone(calculate_delivery_charge(5, base_charge=1e308))
        self.assertIsNone(calculate_delivery_charge(5, "urgent", urgent_surcharge=1e308))
        self.assertIsNone(calculate_driver_earning(5, 1e308))
        self.assertIsNone(calculate_driver_earning(1e308, 5))
        ok, _ = add_task([], "T1", "C", "A", 1e308, 1)
        self.assertFalse(ok)
        ok, _ = add_task([], "T1", "C", "A", 1, 1e308)
        self.assertFalse(ok)

    def test_driver_zone_case_and_spaces_do_not_block_allocation(self):
        drivers, deliveries = fresh_data()
        drivers["D001"]["zone"] = " a "
        ok, _ = assign_driver(drivers, deliveries, "TASK001", "D001")
        self.assertTrue(ok)

    def test_zone_report_merges_zone_spellings(self):
        drivers, deliveries = fresh_data()
        drivers["D001"]["zone"] = "a"
        output = capture(generate_zone_report, drivers, deliveries)
        self.assertEqual(output.count("\nZone: A"), 1)
        self.assertNotIn("Zone: a", output)


class MoneyRoundingTests(unittest.TestCase):
    def test_halves_round_up(self):
        # 5.30 * 1.25 = 6.625 -> 6.63 (float round() gave 6.62)
        self.assertEqual(calculate_delivery_charge(0.3, "urgent")["total"], 6.63)
        self.assertEqual(calculate_delivery_charge(12, "urgent")["total"], 26.88)
        self.assertEqual(calculate_total(2.675), 2.68)

    def test_totals_are_exact_decimal_sums(self):
        self.assertEqual(calculate_total(0.1, 0.2), 0.3)
        self.assertEqual(calculate_total(), 0.0)

    def test_breakdown_always_adds_up_to_total(self):
        distances = [x / 10 for x in range(0, 1001)] + [x / 8 for x in range(0, 200)]
        for distance in distances:
            for priority in ("normal", "urgent"):
                c = calculate_delivery_charge(distance, priority)
                self.assertEqual(
                    calculate_total(c["base_charge"], c["distance_charge"],
                                    c["priority_surcharge"]), c["total"], (distance, priority))
            for order in (10, 200):
                e = calculate_driver_earning(distance, order)
                self.assertEqual(
                    calculate_total(e["base_earning"], e["distance_earning"],
                                    e["bonus"]), e["total"], (distance, order))


class AddTaskTests(unittest.TestCase):
    def test_duplicate_task_id_rejected(self):
        _, deliveries = fresh_data()
        ok, _ = add_task(deliveries, "task001", "X", "A", 1, 1)
        self.assertFalse(ok)

    def test_valid_task_added(self):
        _, deliveries = fresh_data()
        ok, _ = add_task(deliveries, "task004", "X", "a", 1, 1, "URGENT")
        self.assertTrue(ok)
        self.assertEqual(deliveries[-1]["zone"], "A")
        self.assertEqual(deliveries[-1]["priority"], "urgent")


class NewlyCoveredRegressionTests(unittest.TestCase):
    def test_dashboard_and_zone_report_use_same_exact_tie_break(self):
        drivers = {
            "D001": {"name": "A Driver", "zone": "A", "available": True, "rating": 4.5},
            "D002": {"name": "B Driver", "zone": "B", "available": True, "rating": 4.5},
        }
        deliveries = [
            {"id": "A1", "customer": "A1", "zone": "A", "distance": 1,
             "order_amount": 1, "priority": "normal", "status": "delivered",
             "driver_id": "D001", "delivery_charge": 6.88},
            {"id": "A2", "customer": "A2", "zone": "A", "distance": 1,
             "order_amount": 1, "priority": "normal", "status": "delivered",
             "driver_id": "D001", "delivery_charge": 7.50},
            {"id": "B1", "customer": "B1", "zone": "B", "distance": 1,
             "order_amount": 1, "priority": "normal", "status": "delivered",
             "driver_id": "D002", "delivery_charge": 14.38},
        ]
        zone = get_zone_report_summary(drivers, deliveries)
        dashboard = get_delivery_dashboard_summary(drivers, deliveries)
        self.assertEqual(zone["highest_revenue_zone"], "A")
        self.assertEqual(dashboard["highest_revenue_zone"], "A")

    def test_average_order_amount_has_currency_symbol(self):
        drivers, deliveries = fresh_data()
        output = capture(generate_delivery_dashboard, drivers, deliveries)
        self.assertIn("Average Order Amount: $133.33", output)

    def test_assigned_task_can_be_cancelled_and_driver_is_released(self):
        drivers, deliveries = fresh_data()
        self.assertTrue(assign_driver(drivers, deliveries, "TASK001")[0])
        self.assertTrue(update_task_status(drivers, deliveries, "TASK001", "cancelled")[0])
        self.assertEqual(deliveries[0]["status"], "cancelled")
        self.assertTrue(drivers["D001"]["available"])

    def test_assigned_task_can_be_failed_before_pickup(self):
        drivers, deliveries = fresh_data()
        self.assertTrue(assign_driver(drivers, deliveries, "TASK001")[0])
        self.assertTrue(update_task_status(drivers, deliveries, "TASK001", "failed")[0])
        self.assertTrue(drivers["D001"]["available"])

    def test_assigned_task_can_be_reassigned(self):
        drivers, deliveries = fresh_data()
        self.assertTrue(assign_driver(drivers, deliveries, "TASK001", "D001")[0])
        ok, _ = reassign_driver(drivers, deliveries, "TASK001", "D004")
        self.assertTrue(ok)
        self.assertEqual(deliveries[0]["driver_id"], "D004")
        self.assertTrue(drivers["D001"]["available"])
        self.assertFalse(drivers["D004"]["available"])

    def test_reassign_requires_assigned_task_and_preserves_pricing(self):
        drivers, deliveries = fresh_data()
        self.assertFalse(reassign_driver(drivers, deliveries, "TASK001")[0])
        self.assertTrue(assign_driver(drivers, deliveries, "TASK001")[0])
        original_charge = deliveries[0]["delivery_charge"]
        self.assertTrue(reassign_driver(drivers, deliveries, "TASK001", "D004")[0])
        self.assertEqual(deliveries[0]["delivery_charge"], original_charge)

    def test_task_list_includes_distance_priority_order_and_charge(self):
        _, deliveries = fresh_data()
        output = capture(list_all_tasks, deliveries)
        self.assertIn("Distance: 4 km", output)
        self.assertIn("Priority: normal", output)
        self.assertIn("Order: $120.00", output)
        self.assertIn("Charge: $9.00", output)

    def test_zone_normalization_removes_internal_whitespace(self):
        from validation import normalize_zone
        self.assertEqual(normalize_zone(" A  1 "), "A1")




class InputAndMainFlowTests(unittest.TestCase):
    def test_add_task_retries_bad_distance_without_reasking_other_fields(self):
        import main
        new_deliveries = []
        with patch.object(main, "deliveries", new_deliveries), \
             patch.object(main, "input", side_effect=[
                 "TASK900", "Customer Z", "A", "normal"
             ]), \
             patch.object(main, "read_non_negative_number",
                          side_effect=[None, 2.5, 125.0]):
            output = capture(main.handle_add_task)
        self.assertEqual(len(new_deliveries), 1)
        self.assertEqual(new_deliveries[0]["id"], "TASK900")
        self.assertEqual(new_deliveries[0]["distance"], 2.5)
        self.assertEqual(new_deliveries[0]["order_amount"], 125.0)
        self.assertIn("re-enter the distance", output)

    def test_read_number_enforces_upper_bound(self):
        from validation import read_non_negative_number
        with patch("builtins.input", return_value="1001"), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(read_non_negative_number("Distance: ", max_value=1000))


if __name__ == "__main__":
    unittest.main()


class RequestedIssueFixTests(unittest.TestCase):
    def test_dashboard_busy_count_excludes_off_duty_driver_without_active_task(self):
        drivers, deliveries = fresh_data()
        self.assertTrue(assign_driver(drivers, deliveries, "TASK001", "D001")[0])
        summary = get_delivery_dashboard_summary(drivers, deliveries)
        self.assertEqual(summary["busy_drivers"], 1)
        # D003 starts unavailable but has no active assignment; it is not busy.
        self.assertFalse(drivers["D003"]["available"])

    def test_duplicate_id_is_rejected_before_requesting_other_fields(self):
        import main
        original_deliveries = main.deliveries
        main.deliveries = copy.deepcopy(data.deliveries)
        try:
            with patch("builtins.input", side_effect=["task001"]) as mocked_input:
                output = capture(main.handle_add_task)
            self.assertEqual(mocked_input.call_count, 1)
            self.assertIn("already exists", output)
        finally:
            main.deliveries = original_deliveries

    def test_whole_distance_displays_without_decimal_zeros(self):
        _, deliveries = fresh_data()
        deliveries[0]["distance"] = 12
        output = capture(list_all_tasks, deliveries)
        self.assertIn("Distance: 12 km", output)
        self.assertNotIn("Distance: 12.00 km", output)

    def test_reassign_reports_unknown_requested_driver_clearly(self):
        drivers, deliveries = fresh_data()
        self.assertTrue(assign_driver(drivers, deliveries, "TASK001", "D001")[0])
        ok, message = reassign_driver(drivers, deliveries, "TASK001", "D999")
        self.assertFalse(ok)
        self.assertIn("D999 was not found", message)

    def test_reassign_reports_unavailable_requested_driver_clearly(self):
        drivers, deliveries = fresh_data()
        self.assertTrue(assign_driver(drivers, deliveries, "TASK001", "D001")[0])
        # D003 is unavailable from starter data and has no task.
        ok, message = reassign_driver(drivers, deliveries, "TASK001", "D003")
        self.assertFalse(ok)
        self.assertIn("D003 is not available", message)
