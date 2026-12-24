#!/usr/bin/env python3
"""
CLI Script for Timetable Segregation & Automated Processing.
Usage:
    python scripts/segregate_timetable.py --input "path/to/timetable.xlsx" --output "path/to/segregated.xlsx" --report
"""

import os
import sys
import argparse
import json

# Add backend directory to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app.services.timetable_segregator import run_full_segregation


def main():
    parser = argparse.ArgumentParser(description="University Timetable Segregation Engine")
    parser.add_argument("--input", "-i", required=True, help="Path to input Master Timetable Excel file")
    parser.add_argument("--output", "-o", default=None, help="Path to save updated segregated Excel file")
    parser.add_argument("--report", "-r", action="store_true", help="Print detailed segregation and clash report")
    parser.add_argument("--json", "-j", action="store_true", help="Output results as JSON")

    args = parser.parse_args()

    input_file = os.path.abspath(args.input)
    if not os.path.exists(input_file):
        print(f"Error: Input file '{input_file}' does not exist.", file=sys.stderr)
        sys.exit(1)

    output_file = os.path.abspath(args.output) if args.output else input_file.replace(".xlsx", "_segregated.xlsx")

    print(f"[*] Reading Timetable Workbook: {input_file}")
    print("[*] Running Segregation Engine...")

    results = run_full_segregation(input_file, output_file)

    if args.json:
        print(json.dumps(results, indent=2))
        return

    print("\n" + "=" * 60)
    print(" TIMETABLE SEGREGATION SUMMARY")
    print("=" * 60)
    print(f"Classes Parsed:           {results['total_classes_parsed']}")
    print(f"Faculties Identified:     {results['total_faculties_identified']}")
    print(f"Faculty Cards Updated:    {results['updated_faculty_cards_in_excel']}")
    print(f"Faculty Double-Bookings:  {len(results['faculty_clashes'])}")
    print(f"Lab Room Double-Bookings: {len(results['lab_clashes'])}")
    print(f"Output File:              {results['output_file']}")
    print("=" * 60)

    if results["faculty_clashes"]:
        print("\n[!] FACULTY SCHEDULE CLASHES DETECTED:")
        for clash in results["faculty_clashes"]:
            print(f"  - {clash['faculty']} on {clash['day']} {clash['period']}: {', '.join(clash['classes'])}")

    if results["lab_clashes"]:
        print("\n[!] LAB SCHEDULE CLASHES DETECTED:")
        for clash in results["lab_clashes"]:
            print(f"  - {clash['lab']} on {clash['day']} {clash['period']}: {', '.join(clash['classes'])}")

    if results["unassigned_slots"]:
        print(f"\n[?] UNASSIGNED SLOTS ({len(results['unassigned_slots'])}):")
        for u in results["unassigned_slots"][:10]:
            print(f"  - {u['class_name']} on {u['day']} {u['period']} ({u['token']})")
        if len(results["unassigned_slots"]) > 10:
            print(f"  ... and {len(results['unassigned_slots']) - 10} more unassigned slots.")

    print("\n[+] Faculty Workload Summary (Hours in parsed classes):")
    for fac, data in sorted(results["faculty_workloads"].items(), key=lambda x: -x[1]["hours"]):
        print(f"  - {fac:30s}: {data['hours']:2d} Hrs ({', '.join(data['classes'])})")

    print("\n[SUCCESS] Timetable segregation completed successfully!")


if __name__ == "__main__":
    main()
