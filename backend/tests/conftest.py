import os

# data_store initializes its database during import, before fixtures can patch it.
# Never let test collection migrate or seed a configured application database.
os.environ["DATABASE_URL"] = "sqlite://"
