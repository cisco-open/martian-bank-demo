# Dashboard unit tests

From the repository root, install the dashboard's existing requirements and run:

```sh
python -m venv venv_bankapp
. venv_bankapp/bin/activate
python -m pip install -r dashboard/requirements.txt
python -m pytest -q dashboard/test_dashboard.py
```

The tests exercise the Flask test client for account, transaction and loan routes
in both HTTP and gRPC modes, including request fields, numeric conversions,
service addresses, declined responses, populated and empty histories, and GET
forms. They also cover customer authentication/profile and ATM JSON proxies.
Real generated protobuf messages validate the gRPC request and response mapping.

MongoDB construction, dotenv loading and downstream HTTP/gRPC transports are
mocked. No database, running microservices, `.env` file or Kubernetes deployment
is needed. These tests cover dashboard routing and serialization; they do not
validate service implementations or communication with live services.
