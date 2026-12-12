"""Remove test/QA artefacts from the demo clinic.

Only touches documents whose names are clearly test fixtures (TESTMED_, TEST_, QA ).
Run: python tests/cleanup_test_data.py
"""
import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

NAME_PATTERNS = {"$regex": r"^(TESTMED_|TEST_|QA |QA_|TESTSUP_)", "$options": ""}


async def main():
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    report = {}

    meds = await db.clinic_medicines.find({"name": NAME_PATTERNS}, {"_id": 0, "medicine_id": 1}).to_list(5000)
    med_ids = [m["medicine_id"] for m in meds]

    patients = await db.patients.find({"name": NAME_PATTERNS}, {"_id": 0, "patient_id": 1}).to_list(5000)
    patient_ids = [p["patient_id"] for p in patients]

    disps = await db.pharmacy_dispensations.find(
        {"$or": [{"items.medicine_id": {"$in": med_ids}}, {"patient_id": {"$in": patient_ids}}]},
        {"_id": 0, "dispensation_id": 1},
    ).to_list(5000)
    disp_ids = [d["dispensation_id"] for d in disps]

    deletions = [
        ("clinic_medicines", {"medicine_id": {"$in": med_ids}}),
        ("medicine_batches", {"medicine_id": {"$in": med_ids}}),
        ("pharmacy_inventory_transactions", {"medicine_id": {"$in": med_ids}}),
        ("pharmacy_returns", {"dispensation_id": {"$in": disp_ids}}),
        ("pharmacy_dispensations", {"dispensation_id": {"$in": disp_ids}}),
        ("pharmacy_purchases", {"items.medicine_id": {"$in": med_ids}}),
        ("pharmacy_suppliers", {"name": NAME_PATTERNS}),
        ("prescriptions", {"patient_id": {"$in": patient_ids}}),
        ("invoices", {"patient_id": {"$in": patient_ids}}),
        ("payments", {"patient_id": {"$in": patient_ids}}),
        ("appointments", {"patient_id": {"$in": patient_ids}}),
        ("visits", {"patient_id": {"$in": patient_ids}}),
        ("patients", {"patient_id": {"$in": patient_ids}}),
    ]
    for coll, query in deletions:
        res = await db[coll].delete_many(query)
        if res.deleted_count:
            report[coll] = res.deleted_count

    print("Cleaned:", report or "nothing to clean")
    client.close()


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
