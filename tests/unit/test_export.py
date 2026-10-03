from casework.contracts.export import build, main


def test_ts_and_schema_contain_core_types(tmp_path):
    schemas, ts = build()
    assert "Decision" in schemas and "ProposedAction" in schemas
    assert "export interface Decision" in ts and "route: Route;" in ts
    assert 'export type Route = "answer" | "clarify" | "escalate";' in ts
    assert "export interface ProposedAction" in ts and "amount_cents" not in ts  # payload is a free-form record
    assert 'export type Confidence = "low" | "medium" | "high";' in ts
    main(tmp_path)
    assert (tmp_path / "types.ts").exists() and (tmp_path / "schemas.json").exists()
