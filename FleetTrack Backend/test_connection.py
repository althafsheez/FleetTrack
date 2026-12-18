
from app.db_connection.session import engine

try:
    with engine.connect() as connection:
        result = connection.exec_driver_sql("""
            SELECT
                DB_NAME() AS database_name,
                SUSER_SNAME() AS login_name,
                GETDATE() AS server_time
        """)

        row = result.fetchone()

        print("SUCCESS: Connected to Azure SQL!")
        print("Database:", row.database_name)
        print("Login:", row.login_name)
        print("Server time:", row.server_time)

except Exception as error:
    print("DATABASE CONNECTION FAILED")
    print(error)
