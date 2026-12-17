# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.

import copy
import datetime
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import pytest
from bson import ObjectId
from google.protobuf.json_format import MessageToDict


@pytest.fixture
def service(monkeypatch):
    """Import the real service without opening a database client or loading local credentials."""
    directory = Path(__file__).parent
    monkeypatch.syspath_prepend(str(directory))
    monkeypatch.setenv('DB_URL', 'mongodb://unit-test.invalid')
    spec = importlib.util.spec_from_file_location('transactions_under_test', directory / 'transaction.py')
    module = importlib.util.module_from_spec(spec)
    with patch('pymongo.mongo_client.MongoClient') as mongo, patch('dotenv.load_dotenv'):
        spec.loader.exec_module(module)
    module.app.config['TESTING'] = True
    module.collection_accounts.reset_mock()
    module.collection_transactions.reset_mock()
    return module


@pytest.fixture(params=['generic', 'http', 'grpc'])
def invoke(service, request):
    """Exercise business logic and both public transport adapters with the same contract."""
    operations = {
        'transfer': ('SendMoney', '/transfer', 'sendMoney', 'TransactionRequest'),
        'zelle': ('Zelle', '/zelle', 'Zelle', 'ZelleRequest'),
        'lookup': ('GetTransactionByID', '/transaction-with-id', 'getTransactionByID', 'TransactionByIDRequest'),
        'history': ('GetTransactionsHistory', '/transaction-history', 'getTransactionsHistory', 'GetALLTransactionsRequest'),
    }

    def run(operation, payload):
        generic, route, rpc, message = operations[operation]
        if request.param == 'generic':
            return getattr(service.TransactionGeneric(), generic)(SimpleNamespace(**payload))
        if request.param == 'http':
            response = service.app.test_client().post(route, json=payload)
            assert response.status_code == 200
            return response.get_json()
        result = getattr(service.TransactionService(), rpc)(getattr(service, message)(**payload), None)
        data = MessageToDict(result, preserving_proto_field_name=True)
        if operation == 'history':
            return data.get('transactions', [])
        if operation in ('transfer', 'zelle'):
            data.setdefault('approved', False)
        return data

    return run


def configure_accounts(service, records):
    def matching(query=None):
        return [copy.deepcopy(record) for record in records
                if all(record.get(key) == value for key, value in (query or {}).items())]
    service.collection_accounts.find.side_effect = matching
    service.collection_accounts.count_documents.side_effect = lambda query: len(matching(query))


def account(number, balance=100, email='sender@example.invalid', kind='Checking'):
    return {'account_number': number, 'balance': balance, 'email_id': email, 'account_type': kind}


@pytest.mark.parametrize('operation', ['transfer', 'zelle'])
def test_success_updates_both_balances_and_records_payment(service, invoke, operation):
    configure_accounts(service, [account('sender'), account('receiver', 10, 'receiver@example.invalid')])
    payload = {'amount': 25, 'reason': 'Lunch'}
    payload.update({'sender_account_number': 'sender', 'receiver_account_number': 'receiver'}
                   if operation == 'transfer' else
                   {'sender_email': 'sender@example.invalid', 'receiver_email': 'receiver@example.invalid'})
    before = datetime.datetime.now()
    result = invoke(operation, payload)
    assert result['approved'] is True
    assert result['message'] == 'Transaction is Successful.'
    assert service.collection_accounts.update_one.call_args_list == [
        call({'account_number': 'sender'}, {'$set': {'balance': 75}}),
        call({'account_number': 'receiver'}, {'$set': {'balance': 35}}),
    ]
    service.collection_transactions.insert_one.assert_called_once()
    record = service.collection_transactions.insert_one.call_args.args[0]
    assert {key: value for key, value in record.items() if key != 'time_stamp'} == {
        'sender': 'sender', 'receiver': 'receiver', 'amount': 25, 'reason': 'Lunch',
    }
    assert before <= record['time_stamp'] <= datetime.datetime.now()


@pytest.mark.parametrize('operation', ['transfer', 'zelle'])
@pytest.mark.parametrize('failure', ['sender', 'receiver', 'insufficient'])
def test_rejected_payment_has_no_database_writes(service, invoke, operation, failure):
    records = [account('sender', 5 if failure == 'insufficient' else 100),
               account('receiver', 10, 'receiver@example.invalid')]
    if failure != 'insufficient':
        records = [record for record in records if record['account_number'] != failure]
    configure_accounts(service, records)
    payload = {'amount': 25, 'reason': 'Lunch'}
    payload.update({'sender_account_number': 'sender', 'receiver_account_number': 'receiver'}
                   if operation == 'transfer' else
                   {'sender_email': 'sender@example.invalid', 'receiver_email': 'receiver@example.invalid'})
    result = invoke(operation, payload)
    assert result['approved'] is False
    assert result['message'] == {
        'sender': 'Sender Account Not Found.', 'receiver': 'Receiver Account Not Found.',
        'insufficient': 'Insufficient Balance',
    }[failure]
    service.collection_accounts.update_one.assert_not_called()
    service.collection_transactions.insert_one.assert_not_called()


def test_zelle_prefers_checking_over_savings(service, invoke):
    configure_accounts(service, [account('savings', 1000, kind='Savings'), account('checking', 100),
                                 account('receiver', 10, 'receiver@example.invalid')])
    assert invoke('zelle', {'sender_email': 'sender@example.invalid',
                          'receiver_email': 'receiver@example.invalid', 'amount': 25, 'reason': 'Lunch'})['approved']
    assert service.collection_accounts.update_one.call_args_list[0] == call(
        {'account_number': 'checking'}, {'$set': {'balance': 75}})


def test_zelle_uses_savings_when_checking_is_absent(service, invoke):
    configure_accounts(service, [account('savings', 100, kind='Savings'),
                                 account('receiver', 10, 'receiver@example.invalid', 'Savings')])
    assert invoke('zelle', {'sender_email': 'sender@example.invalid',
                          'receiver_email': 'receiver@example.invalid', 'amount': 25, 'reason': 'Lunch'})['approved']
    assert service.collection_accounts.update_one.call_args_list[0] == call(
        {'account_number': 'savings'}, {'$set': {'balance': 75}})


@pytest.mark.parametrize('exists', [False, True])
def test_lookup_uses_object_id_and_returns_public_fields(service, invoke, exists):
    identifier = ObjectId('0123456789abcdef01234567')
    service.collection_transactions.count_documents.return_value = int(exists)
    service.collection_transactions.find_one.return_value = {
        '_id': identifier, 'sender': 'sender', 'receiver': 'receiver', 'amount': 25,
        'reason': 'Lunch', 'time_stamp': datetime.datetime(2026, 1, 1), 'internal': 'omit',
    }
    result = invoke('lookup', {'transaction_id': str(identifier)})
    service.collection_transactions.count_documents.assert_called_once_with({'_id': identifier})
    if not exists:
        assert result == {}
        service.collection_transactions.find_one.assert_not_called()
    else:
        assert result == {'account_number': 'receiver', 'amount': 25, 'reason': 'Lunch',
                          'time_stamp': '2026-01-01 00:00:00', 'type': 'credit', 'transaction_id': str(identifier)}
        service.collection_transactions.find_one.assert_called_once_with({'_id': identifier})


def test_empty_history_queries_both_directions(service, invoke):
    service.collection_transactions.find.return_value = []
    assert invoke('history', {'account_number': 'sender'}) == []
    assert service.collection_transactions.find.call_args_list == [call({'sender': 'sender'}),
                                                                  call({'receiver': 'sender'})]


def test_history_serializes_records_from_both_queries(service, invoke):
    identifiers = [ObjectId('0123456789abcdef01234567'), ObjectId('0123456789abcdef01234568')]
    records = [
        {'_id': identifiers[0], 'sender': 'account', 'receiver': 'other', 'amount': 25,
         'reason': 'Lunch', 'time_stamp': datetime.datetime(2026, 1, 1)},
        {'_id': identifiers[1], 'sender': 'other', 'receiver': 'account', 'amount': 50,
         'reason': 'Refund', 'time_stamp': datetime.datetime(2026, 1, 2)},
    ]
    service.collection_transactions.find.side_effect = [[records[0]], [records[1]]]
    result = invoke('history', {'account_number': 'account'})
    assert [entry['transaction_id'] for entry in result] == [str(value) for value in identifiers]
    assert [entry['amount'] for entry in result] == [25, 50]
    assert [entry['type'] for entry in result] == ['debit', 'credit']
    assert [entry['reason'] for entry in result] == ['Lunch', 'Refund']
    assert [entry['time_stamp'] for entry in result] == ['2026-01-01 00:00:00', '2026-01-02 00:00:00']
    assert all('_id' not in entry for entry in result)
