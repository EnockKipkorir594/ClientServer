
from app import create_app
from app.extensions import db


def test_database_connection_and_foreign_keys():
    app = create_app("testing")

    with app.app_context():
        with db.engine.connect() as connection:

            result = connection.exec_driver_sql("SELECT 1")

            assert result.scalar() == 1

            foreign_keys = connection.exec_driver_sql(
                "PRAGMA foreign_keys"
            )

            assert foreign_keys.scalar() == 1
