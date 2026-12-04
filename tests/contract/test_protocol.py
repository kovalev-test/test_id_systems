from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

import allure
import pytest

from inn.model import Person
from inn.poll import until
from inn.soap import (
    COMMON,
    CUSTOMER,
    MATCH,
    SOAP,
    WSSE,
    Client,
    Reply,
    SoapContractError,
    SoapFault,
    decode,
    envelope,
)

pytestmark = pytest.mark.smoke

EXAMPLES = Path(__file__).parent / "examples"


@allure.title("Проверить структуру XML отправки и запроса статуса")
def test_submit_and_status_envelopes():
    with allure.step("Проверить UsernameToken и реквизиты запроса"):
        submit = ET.fromstring(envelope("example", "dummy", person=Person()))
        assert submit.findtext(f".//{{{WSSE}}}Username") == "example"
        assert submit.findtext(f".//{{{WSSE}}}Password") == "dummy"
        assert submit.findtext(f".//{{{COMMON}}}Surname") == Person().surname
        assert submit.findtext(f".//{{{CUSTOMER}}}INN") == Person().inn
    with allure.step("Проверить, что запрос статуса содержит queryID"):
        status = ET.fromstring(envelope("example", "dummy", query_id="123"))
        customer = status.find(f".//{{{CUSTOMER}}}Customer")
        assert [element.tag for element in customer] == [f"{{{CUSTOMER}}}queryID"]
        assert customer[0].text == "123"


@allure.title("Разобрать примеры XML-ответов сервиса")
def test_decode_examples():
    with allure.step("Проверить десериализацию очереди, итогового статуса и ошибки"):
        main = decode((EXAMPLES / "rs_main.xml").read_bytes())
        assert main.accepted_id() == "31005893618"
        assert decode((EXAMPLES / "rs_state.xml").read_bytes()).status == "INVALID"
        error = decode((EXAMPLES / "rs_error_3.xml").read_bytes())
        assert error.errors[0][0] == "106"
        assert "Фамилия" in error.errors[0][1]


@allure.title("Преобразовать SOAP Fault в исключение")
def test_soap_fault():
    raw = (
        f'<s:Envelope xmlns:s="{SOAP}"><s:Body><s:Fault>'
        '<faultcode>s:Client</faultcode><faultstring>Unauthorized</faultstring>'
        '</s:Fault></s:Body></s:Envelope>'
    )
    with allure.step("Проверить код и описание SOAP Fault"):
        with pytest.raises(SoapFault, match="Unauthorized"):
            decode(raw.encode())


@allure.title("Продолжить опрос до получения результата")
def test_polling_queue_to_match():
    api = Client("", "", "", 1)
    queued = decode((EXAMPLES / "rs_main.xml").read_bytes())
    final = Reply(None, "OK", MATCH, ())
    # Подставляем очередь и итоговый ответ, чтобы проверить опрос без сети.
    api.call = Mock(side_effect=[queued, final])
    with allure.step("Проверить переход из очереди к положительному результату"):
        assert api.final(queued.request_id, 1, 0.001) == final
        assert api.call.call_count == 2


@allure.title("Проверить сообщение о таймауте опроса")
def test_timeout_identifies_request():
    api = Client("", "", "", 1)
    # Имитируем запрос, который остаётся в очереди до истечения таймаута.
    api.call = Mock(return_value=decode((EXAMPLES / "rs_main.xml").read_bytes()))
    with allure.step("Убедиться, что таймаут содержит идентификатор запроса"):
        with pytest.raises(TimeoutError, match="queryID=123"):
            api.final("123", 0.02, 10)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (b"S:Envelope", b"S:Other", "Envelope"),
        (b'objectStatus="OK"', b'unknownStatus="OK"', "XSD"),
        (b"31005893618", b"not-a-number", "XSD"),
        (b"</S:Envelope>", b"", "Некорректный XML"),
    ],
    ids=["wrong-envelope", "missing-status", "invalid-request-id", "malformed-xml"],
)
def test_invalid_soap_response_is_rejected(old, new, message):
    raw = (EXAMPLES / "rs_main.xml").read_bytes()
    assert old in raw
    with (
        allure.step("Отклонить ответ с нарушением контракта"),
        pytest.raises(SoapContractError, match=message),
    ):
        decode(raw.replace(old, new))


def test_polling_discards_result_after_deadline():
    with (
        allure.step("Не принимать результат после дедлайна"),
        patch("inn.poll.monotonic", side_effect=[0, 0, 2]),
        pytest.raises(TimeoutError, match="late result"),
    ):
        until(lambda _: "late result", bool, 1, 0.1, "read")
