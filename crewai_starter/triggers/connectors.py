"""Input-only adapters; no external network, file access, or spreadsheet execution."""
import csv
import io
import re
from pydantic import ValidationError
from .contracts import CSVRequest
from ..automation.contracts import AutomationRequest

COLUMNS = {
    "document_intake": ("record_id", "category", "metadata_complete"),
    "invoice_reconciliation": ("record_id", "expected_cents", "received_cents"),
    "lead_triage": ("record_id", "consent_to_contact", "qualified"),
}


def from_csv(request: CSVRequest) -> AutomationRequest:
    """Strict UTF-8 CSV in request body, exact header, 1–100 rows."""
    try:
        if len(request.csv.encode("utf-8")) > 65536:
            raise ValueError
        if request.workflow != "invoice_reconciliation" and request.tolerance_cents:
            raise ValueError
        reader = csv.reader(io.StringIO(request.csv, newline=""), strict=True)
        columns = COLUMNS[request.workflow]
        if tuple(next(reader)) != columns:
            raise ValueError
        records = []
        for row in reader:
            if len(row) != len(columns) or len(records) >= 100:
                raise ValueError
            record = dict(zip(columns, row))
            for key in columns[1:]:
                value = record[key]
                if key.endswith("_cents"):
                    if not re.fullmatch(r"[0-9]{1,13}", value):
                        raise ValueError
                    record[key] = int(value)
                elif key != "category":
                    if value not in ("true", "false"):
                        raise ValueError
                    record[key] = value == "true"
            records.append(record)
        batch = {"workflow": request.workflow, "records": records}
        if request.workflow == "invoice_reconciliation":
            batch["tolerance_cents"] = request.tolerance_cents
        return AutomationRequest.model_validate({"batch": batch})
    except (ValueError, ValidationError, csv.Error, StopIteration):
        raise ValueError("Invalid CSV input.") from None
