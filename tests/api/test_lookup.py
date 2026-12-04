from dataclasses import replace
from uuid import uuid4

import allure
import pytest

from inn.model import Person
from inn.soap import MATCH, Client, SoapFault

pytestmark = pytest.mark.api


@allure.title("API-1 · Сервис принимает документ")
def test_api_1_submit(submit_document):
    with allure.step("Отправить документ и проверить идентификатор и статус очереди"):
        submit_document(Person())


# Проверяем три исхода внешней проверки: совпадение, несовпадение и ошибка ведомства.
@pytest.mark.parametrize("surname,status,names", [
    ("ЧАХЛОВ", "OK", {MATCH}),
    ("НЕЧАХЛОВ", "INVALID", {"Сведения не соответствуют", "Сведения не соответствуют или отсутствуют"}),
    ("ТЕСТОВЫЙ", "ERROR", {"Ошибка"}),
])
@allure.title("API-2 · Сервис возвращает итоговый статус")
def test_api_2_final(api, submit_document, timing, surname, status, names):
    with allure.step("Отправить запрос для выбранного сценария"):
        query_id = submit_document(replace(Person(), surname=surname))
    # Используем идентификатор запроса, который только что приняли в очередь.
    with allure.step("Дождаться ответа ведомства"):
        reply = api.final(query_id, *timing)
    with allure.step("Проверить итоговый статус, описание и коды ошибок"):
        assert reply.status == status, reply
        assert reply.name in names, reply
        # Код 300 ожидаем при ошибке обращения к ведомству.
        if status == "ERROR":
            assert any(code == "300" for code, _ in reply.errors), reply
        else:
            assert not reply.errors, reply


@allure.title("API-3 · Сервис отклоняет запрос без фамилии")
def test_api_3_missing_surname(api):
    with allure.step("Отправить документ без фамилии"):
        reply = api.call(person=replace(Person(), surname=""))
    with allure.step("Проверить код 106 и указание на пропущенную фамилию"):
        assert not reply.request_id
        assert any(code == "106" and "фамил" in msg.lower() for code, msg in reply.errors), reply


@allure.title("API-4 · Сервис отклоняет неверные данные WS-Security")
def test_api_4_wrong_credentials(api):
    with allure.step("Проверить отказ в аутентификации с неверными данными WS-Security"):
        # Создаём отдельный клиент со случайными учётными данными для проверки отказа.
        invalid = Client(api.url, "qa-" + uuid4().hex, uuid4().hex, api.timeout)
        auth_error = (
            r"(?i)SQLState:28000|401|403|authenticat|unauthori|"
            r"failedsecurity|security token|аутентификац|авторизац"
        )
        with pytest.raises(SoapFault, match=auth_error):
            invalid.call(person=Person())
