from app.evals.ops_probe import derive_ops_database_url


def test_derive_ops_database_url_same_database() -> None:
    assert (
        derive_ops_database_url("postgresql://farther:farther@postgres:5432/farther")
        == "postgresql://farther:farther@postgres:5432/farther"
    )
