from musicrec.study.report import aa_gate, bot_users, decisive_lists, SCHEMA
from musicrec.study.simulate import power, simulate_tables

N_BOOT = 500


def test_tables_have_report_schema_and_shape():
    t = simulate_tables(6, 4, 0.65, seed=1)
    for name, schema in SCHEMA.items():
        assert dict(t[name].schema) == schema, name
    assert t["lists"].height == 24
    assert (t["slots"].group_by("list_id").len()["len"] == 20).all()
    team = t["slots"]["team"]
    assert (team == "A").sum() == 24 * 9 and (team == "B").sum() == 24 * 9 and team.is_null().sum() == 24 * 2
    assert set(t["lists"]["phase"]) == {"study"} and set(t["lists"]["path"]) == {"model"}
    assert set(t["slots"].filter(team.is_not_null())["source"]) == {"cooc", "als"}
    assert bot_users(t) == set()
    assert 0 < decisive_lists(t, "study").height < 24


def test_deterministic():
    assert simulate_tables(5, 3, 0.6, seed=7)["events"].equals(simulate_tables(5, 3, 0.6, seed=7)["events"])


def test_tables_pass_slot_balance_gate():
    t = simulate_tables(10, 5, 0.65, seed=2)
    t["lists"] = t["lists"].with_columns(phase=__import__("polars").lit("aa"))
    gate = aa_gate(t, "aa", n_boot=N_BOOT)
    assert gate["slot_balance"][0] and gate["impression_balance"][0] and gate["log_completeness"][0]


def test_null_effect_power_is_low():
    assert 0.0 <= power(20, 10, 0.5, sims=40, seed=3) <= 0.1


def test_power_grows_with_n():
    assert power(40, 20, 0.65, sims=30, seed=4) > power(5, 5, 0.65, sims=30, seed=4)
