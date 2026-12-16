# Transactions service tests

From the repository root, create a virtual environment and install the service dependencies:

```sh
python -m venv venv_bankapp
venv_bankapp/bin/python -m pip install -r transactions/requirements.txt
venv_bankapp/bin/python -m pytest transactions/test_transaction.py -q
```

On Windows, use `venv_bankapp\Scripts\python` in place of `venv_bankapp/bin/python`.

The tests exercise the transaction logic, Flask routes and gRPC adapters using the real request/response models. MongoDB access is mocked before the service is imported, and local `.env` loading is disabled. No database, running server, credentials or API calls are required.

Coverage includes successful transfers and Zelle payments, rejected payments without writes, checking/savings selection, transaction lookup and empty/populated history. The tests do not validate live MongoDB behavior, concurrent transfers, or network-level gRPC transport.
