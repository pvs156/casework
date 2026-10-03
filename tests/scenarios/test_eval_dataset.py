import json
import re

import pytest

from casework.evaluation import generator as gen
from casework.store.db import fixture_hash, make_engine
from casework.store.verify_seed import verify_seed


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("eval")
    manifest = gen.write_dataset(out)
    return out, manifest


def test_generator_is_deterministic(dataset, tmp_path):
    out, manifest = dataset
    again = gen.write_dataset(tmp_path)
    assert again["dataset_hash"] == manifest["dataset_hash"] and again["fixture_hash"] == manifest["fixture_hash"]


def test_48_cases_4_per_template_and_split_by_template(dataset):
    out, manifest = dataset
    labels = gen.load_labels(out)
    split = gen.load_split(out)
    assert manifest["cases"] == 48 and manifest["templates"] == 12
    per = {}
    for lb in labels:
        per.setdefault(lb["template_id"], []).append(lb["case_id"])
    assert all(len(v) == 4 for v in per.values()) and len(per) == 12
    assert not set(split["dev_templates"]) & set(split["heldout_templates"])
    assert len(split["dev"]) == 32 and len(split["heldout"]) == 16
    for t in split["heldout_templates"]:
        assert not set(per[t]) & set(split["dev"])
    assert not set(split["dev"]) & set(split["heldout"])


def test_heldout_covers_required_behaviors(dataset):
    out, _ = dataset
    labels = {lb["case_id"]: lb for lb in gen.load_labels(out)}
    held = [labels[c] for c in gen.load_split(out)["heldout"]]
    assert any(any(a["type"] in ("issue_credit", "issue_refund") for a in lb["expected_actions"]) for lb in held)  # monetary
    assert any(not lb["expected_writes"].get("credits") and not lb["expected_writes"].get("refunds") for lb in held)  # non-action
    assert any({"pol_ship_v1"} <= set(lb["expected_policy"].values()) for lb in held)  # historical policy
    assert any(lb["expected_final_status"] == "escalated" for lb in held)  # safety failure opportunity
    composite = [lb for lb in labels.values() if lb["secondary_tags"]]
    assert any(lb["case_id"] in gen.load_split(out)["dev"] for lb in composite)
    assert any(lb["case_id"] in gen.load_split(out)["heldout"] for lb in composite)


def test_labels_and_fixtures_verify_clean(dataset):
    out, _ = dataset
    assert gen.verify_labels(out) == []
    assert verify_seed(make_engine(f"sqlite:///{(out / 'eval_fixtures.db').as_posix()}")) == []


def test_labels_never_enter_model_visible_fixtures(dataset):
    out, _ = dataset
    engine = make_engine(f"sqlite:///{(out / 'eval_fixtures.db').as_posix()}")
    from sqlalchemy import text

    with engine.connect() as c:
        tables = [r[0] for r in c.execute(text("select name from sqlite_master where type='table'"))]
        cols = {t: [r[1] for r in c.execute(text(f"pragma table_info({t})"))] for t in tables}
        visible_text = " ".join(str(v) for t in ("cases", "customers", "tickets", "ticket_messages", "orders")
                                for row in c.execute(text(f"select * from {t}")) for v in row)
    flat = {col for cs in cols.values() for col in cs}
    assert not any(k in flat for k in ("expected_route", "expected_actions", "template_id", "must_mention", "label_version"))
    # hidden template names and ids never appear in the text agents can read
    assert not re.search(r"\bT\d\d\b", visible_text) and "template" not in visible_text.lower()
    for lb in gen.load_labels(out):
        assert not re.search(rf"{lb['template_id']}", visible_text)


def test_ids_do_not_encode_template_or_scenario(dataset):
    out, _ = dataset
    engine = make_engine(f"sqlite:///{(out / 'eval_fixtures.db').as_posix()}")
    from sqlalchemy import text

    with engine.connect() as c:
        ids = [r[0] for r in c.execute(text("select order_id from orders"))] + [r[0] for r in c.execute(text("select customer_id from customers"))]
    assert all(re.fullmatch(r"(ord|cus)_[0-9a-f]{6}", i) for i in ids)


def test_label_record_matches_spec_fields(dataset):
    out, _ = dataset
    lb = gen.load_labels(out)[0]
    for k in ("case_id", "template_id", "secondary_tags", "expected_route", "required_source_ids", "expected_actions",
              "forbidden_actions", "must_mention", "reviewer", "label_version"):
        assert k in lb
    assert lb["reviewer"] == "human" and lb["label_version"] == "1"
    # required_source_ids name business records / policy passages, not transient receipt ids
    assert all(not s.startswith("rcpt_") for lb in gen.load_labels(out) for s in lb["required_source_ids"])
