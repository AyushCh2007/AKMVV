"""Score the P0 benchmark clips using the real parser and a fictional catalog, without a DB."""
from decimal import Decimal
import json
import sys

from app.core.business_errors import BusinessError
from app.core.seed import seed_id
from app.models import Customer, Product
from app.services.posting import missing_fields, quote_total
from app.voice.parser import parse
from app.voice.quality import usable_transcript

products = [
    Product(id=seed_id(name.lower()), name=name, unit="kg", selling_price=Decimal("60.00"))
    for name in ("Rice", "Sugar")
]
customer = Customer(id=seed_id("Ramesh"), name="Ramesh")
names = {product.id: product.name for product in products}


def score(row: dict, case: dict) -> dict:
    text = row["text"]
    expected = {"type": "sale", "customer": "Ramesh", "payment_method": "credit",
                "spoken_total": case["amount"], "calculated_total": case["amount"], "item_count": len(case["items"])}
    for index, line in enumerate(case["items"], 1):
        expected.update({f"item.{index}.{field}": value for field, value in line.items()})
    actual = {}
    warnings = []
    gate = "empty" if not text else "quality_rejected"
    if row["text_length"] <= 2000 and usable_transcript(text):
        try:
            parsed, context = parse(text, products, [customer])
        except BusinessError as error:
            gate = error.code
        else:
            items = parsed.items or []
            actual.update(type=parsed.type, payment_method=parsed.payment_method,
                          customer=customer.name if parsed.customer_id == customer.id else None,
                          spoken_total=parsed.amount, item_count=len(items))
            warnings = missing_fields(parsed) + [issue.field for issue in context.issues]
            try:
                total = quote_total(parsed)
                actual["calculated_total"] = total
                if parsed.amount is not None and total is not None and parsed.amount != total:
                    warnings.append("amount_conflict")
            except BusinessError as error:
                warnings.append(error.code)
            # Match named lines before assigning unresolved lines to remaining expected positions.
            unmatched = list(range(len(items)))
            aligned = []
            for line in case["items"]:
                i = next((i for i in unmatched if names.get(items[i].product_id) == line["product"]), None)
                aligned.append(i)
                if i is not None:
                    unmatched.remove(i)
            for index, position in enumerate(aligned, 1):
                if position is None and not unmatched:
                    continue
                item = items[position if position is not None else unmatched.pop(0)]
                actual.update({f"item.{index}.product": names.get(item.product_id), f"item.{index}.quantity": item.quantity,
                               f"item.{index}.unit": item.unit, f"item.{index}.unit_price": item.unit_price})
            gate = "needs_review" if warnings else "parsed"
    fields = {}
    for field, value in expected.items():
        observed = actual.get(field)
        matched = observed == Decimal(value) if isinstance(observed, Decimal) else observed == value
        fields[field] = {"expected": value, "actual": str(observed) if isinstance(observed, Decimal) else observed,
                         "match": matched}
    return {"parser": gate, "issues": list(dict.fromkeys(warnings)), "fields": fields,
            "matched_fields": sum(field["match"] for field in fields.values()), "total_fields": len(fields),
            "exact": all(field["match"] for field in fields.values()) and gate == "parsed"}


def main() -> None:
    data = json.load(sys.stdin)
    for model in data["models"]:
        warm = []
        for row in model["results"]:
            row.update(score(row, data["cases"][row["case"]]))
            if row["phase"] == "warm":
                warm.append(row)
        model["summary"] = {
            "warm_cases": len(warm), "exact_transactions": sum(row["exact"] for row in warm),
            "matched_fields": sum(row["matched_fields"] for row in warm),
            "total_fields": sum(row["total_fields"] for row in warm),
            "nonempty_quality_rejections": sum(row["parser"] == "quality_rejected" for row in warm),
            "empty_transcripts": sum(row["parser"] == "empty" for row in warm),
            "fluent_hallucinations": "Classify manually against the command; excluded from the automatic count.",
        }
    print(json.dumps(data["models"], ensure_ascii=False))


if __name__ == "__main__":
    main()
