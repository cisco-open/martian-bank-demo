# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.

"""Exercise Flask routes with real protobuf messages and offline service boundaries."""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest


@pytest.fixture
def dashboard(monkeypatch):
    directory = Path(__file__).resolve().parent
    monkeypatch.syspath_prepend(str(directory))
    monkeypatch.setenv("DB_URL", "mongodb://unused.invalid/bank")
    monkeypatch.setenv("SERVICE_PROTOCOL", "http")
    for variable, host in (
        ("ACCOUNT_HOST", "accounts.test"),
        ("TRANSACTION_HOST", "transactions.test"),
        ("LOAN_HOST", "loans.test"),
        ("CUSTOMER_AUTH_HOST", "auth.test"),
        ("ATM_LOCATOR_HOST", "atm.test"),
    ):
        monkeypatch.setenv(variable, host)
    mongo = MagicMock()
    monkeypatch.setattr("pymongo.mongo_client.MongoClient", mongo)
    monkeypatch.setattr("dotenv.load_dotenv", Mock())
    spec = importlib.util.spec_from_file_location(
        "dashboard_under_test", directory / "dashboard.py"
    )
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    module.app.config.update(TESTING=True)
    # Replace every transport entry point, so no test can reach another service.
    module.flask_client_requests = SimpleNamespace(
        post=Mock(), get=Mock(), put=Mock()
    )
    module.grpc = SimpleNamespace(insecure_channel=Mock())
    for stub in ("AccountDetailsServiceStub", "TransactionServiceStub", "LoanServiceStub"):
        monkeypatch.setattr(module, stub, Mock())
    return module


ACCOUNT = dict(
    account_number="001", email_id="ada@example.test", account_type="Checking",
    address="1 Main St", govt_id_number="id-1", government_id_type="passport",
    name="Ada", currency="USD", balance=123.5,
)
CREATE = {key: value for key, value in ACCOUNT.items()
          if key not in ("account_number", "currency", "balance")}
DETAIL = {key: ACCOUNT[key] for key in ("account_number", "name", "balance", "currency")}
TRANSFER = dict(
    sender_account_number="001", receiver_account_number="002",
    sender_account_type="Checking", receiver_account_type="Savings",
    amount="12.5", reason="Lunch",
)
ZELLE = dict(sender_email="ada@example.test", receiver_email="bob@example.test",
             amount="12.5", reason="Lunch")
TRANSACTION = dict(account_number="001", amount=12.5, reason="Lunch",
                   time_stamp="2026-01-02", type="debit", transaction_id="txn-1")
LOAN = dict(
    name="Ada", email="ada@example.test", account_type="Checking",
    account_number="001", govt_id_type="passport", govt_id_number="id-1",
    loan_type="personal", loan_amount="1500.5", interest_rate="3.25", time_period="12",
)
LOAN_HISTORY = dict(LOAN, loan_amount=1500.5, interest_rate=3.25,
                    status="approved", timestamp="2026-01-02")
DECLINED = dict(approved=False, message="Request declined")

# route, service, HTTP endpoint, form, RPC method, request class,
# response class, response constructor fields, public JSON response
CASES = [
    ("/account/create", "account", "/create-account", CREATE, "createAccount",
     "CreateAccountRequest", "CreateAccountResponse", {"result": False}, {"status": False}),
    ("/account/allaccounts", "account", "/get-all-accounts", {"email_id": ACCOUNT["email_id"]},
     "getAccounts", "GetAccountsRequest", "GetAccountsResponse", {"accounts": [ACCOUNT]}, [ACCOUNT]),
    ("/account/detail", "account", "/account-detail", {"account_number": "001"},
     "getAccountDetails", "GetAccountDetailRequest", "AccountDetail", DETAIL, DETAIL),
    ("/transaction/", "transaction", "/transfer", TRANSFER, "sendMoney",
     "TransactionRequest", "TransactionResponse", DECLINED, DECLINED),
    ("/transaction/zelle/", "transaction", "/zelle", ZELLE, "Zelle",
     "ZelleRequest", "TransactionResponse", DECLINED, DECLINED),
    ("/transaction/history", "transaction", "/transaction-history", {"account_number": "001"},
     "getTransactionsHistory", "GetALLTransactionsRequest", "GetALLTransactionsResponse",
     {"transactions": [TRANSACTION]}, [TRANSACTION]),
    ("/transaction/transaction-with-id", "transaction", "/transaction-with-id",
     {"transaction_id": "txn-1"}, "getTransactionByID", "TransactionByIDRequest",
     "Transaction", TRANSACTION, TRANSACTION),
    ("/loan/", "loan", "/loan/request", LOAN, "ProcessLoanRequest", "LoanRequest",
     "LoanResponse", DECLINED, DECLINED),
    ("/loan/history", "loan", "/loan/history", {"email": LOAN["email"]},
     "getLoanHistory", "LoansHistoryRequest", "LoansHistoryResponse",
     {"loans": [LOAN_HISTORY]}, [LOAN_HISTORY]),
]
SERVICES = {
    "account": ("accounts.test:50051", "AccountDetailsServiceStub"),
    "transaction": ("transactions.test:50052", "TransactionServiceStub"),
    "loan": ("loans.test:50053", "LoanServiceStub"),
}


def decoded(response):
    assert response.status_code == 200
    return json.loads(response.data)


def numeric_form(form):
    return {key: float(value) if key in ("amount", "loan_amount", "interest_rate") else value
            for key, value in form.items()}


@pytest.mark.parametrize("case", CASES, ids=[case[0] for case in CASES])
@pytest.mark.parametrize("protocol", ["http", "grpc"])
def test_service_routes(dashboard, case, protocol):
    route, service, endpoint, form, method, request_type, response_type, fields, expected = case
    dashboard.protocol = protocol
    target, stub_name = SERVICES[service]
    stub = getattr(dashboard, stub_name)
    rpc = getattr(stub.return_value, method)
    rpc.return_value = getattr(dashboard, response_type)(**fields)
    http = dashboard.flask_client_requests.post
    http.return_value.json.return_value = expected

    result = dashboard.app.test_client().post(route, data=form)

    assert decoded(result) == {"response": expected}
    if protocol == "grpc":
        dashboard.grpc.insecure_channel.assert_called_once_with(target)
        stub.assert_called_once_with(dashboard.grpc.insecure_channel.return_value)
        rpc.assert_called_once_with(getattr(dashboard, request_type)(**numeric_form(form)))
        http.assert_not_called()
    else:
        # Transfer/account endpoints forward form strings, while Zelle/loan
        # endpoints explicitly convert numeric fields before forwarding.
        payload = numeric_form(form) if route in ("/transaction/zelle/", "/loan/") else form
        http.assert_called_once()
        assert http.call_args.args == (f"http://{target}{endpoint}",)
        assert set(http.call_args.kwargs) == {"json"}
        assert dict(http.call_args.kwargs["json"]) == payload
        dashboard.grpc.insecure_channel.assert_not_called()
        stub.assert_not_called()


@pytest.mark.parametrize("case", [CASES[1], CASES[5], CASES[8]], ids=["accounts", "transactions", "loans"])
def test_empty_grpc_histories(dashboard, case):
    route, service, _, form, method, _, response_type, _, _ = case
    dashboard.protocol = "grpc"
    stub = getattr(dashboard, SERVICES[service][1])
    getattr(stub.return_value, method).return_value = getattr(dashboard, response_type)()
    assert decoded(dashboard.app.test_client().post(route, data=form)) == {"response": []}


@pytest.mark.parametrize("protocol", ["http", "grpc"])
def test_get_routes_do_not_contact_services(dashboard, protocol):
    dashboard.protocol = protocol
    client = dashboard.app.test_client()
    assert client.get("/").get_data(as_text=True) == "Dashboard is running..."
    for route in ("/account/create", "/transaction/", "/transaction/zelle/", "/loan/"):
        response = client.get(route)
        assert response.status_code == 200
        assert b"<form" in response.data
    for route in ("/account/allaccounts", "/account/detail", "/transaction/history",
                  "/transaction/transaction-with-id", "/loan/history"):
        assert decoded(client.get(route)) == {"response": None}
    dashboard.grpc.insecure_channel.assert_not_called()
    dashboard.flask_client_requests.post.assert_not_called()


@pytest.mark.parametrize("route,method,target", [
    ("/api/users", "post", "auth.test:8000/api/users"),
    ("/api/users/auth", "post", "auth.test:8000/api/users/auth"),
    ("/api/users/logout", "post", "auth.test:8000/api/users/logout"),
    ("/api/users/profile", "get", "auth.test:8000/api/users/profile"),
    ("/api/users/profile", "put", "auth.test:8000/api/users/profile"),
    ("/api/atm/", "post", "atm.test:8001/api/atm"),
    ("/api/atm/atm-42", "get", "atm.test:8001/api/atm/atm-42"),
])
def test_json_proxies(dashboard, route, method, target):
    body = {"email": "ada@example.test", "location": {"latitude": 1.25}}
    downstream = {"ok": False, "items": [{"id": "atm-42"}], "message": "Not found"}
    transport = getattr(dashboard.flask_client_requests, method)
    transport.return_value.json.return_value = downstream
    kwargs = {} if route == "/api/atm/atm-42" else {"json": body}

    response = dashboard.app.test_client().open(route, method=method.upper(), **kwargs)

    assert decoded(response) == downstream
    transport.assert_called_once_with(f"http://{target}", **kwargs)
    for other in ("post", "get", "put"):
        if other != method:
            getattr(dashboard.flask_client_requests, other).assert_not_called()
    dashboard.grpc.insecure_channel.assert_not_called()
