import os

import allure
import pytest

from inn.model import Person
from inn.soap import MATCH


@pytest.mark.e2e
@allure.title("E2E-1 · Результат проверки через API отображается в журнале")
def test_e2e_1_api_to_ui(api, submit_document, timing, documents):
    person = Person()
    with allure.step("Создать документ через SOAP и получить его идентификатор"):
        query_id = submit_document(person)
    with allure.step("Дождаться положительного ответа ФНС"):
        reply = api.final(query_id, *timing)
        assert (reply.status, reply.name, reply.errors) == ("OK", MATCH, ())
    # Сужаем выдачу по реквизитам. Тот же документ находим по идентификатору из SOAP.
    documents.filters.apply(number=person.number, surname=person.surname)
    expected = os.getenv("UI_FINAL_STATUS", "Получен ответ")
    with allure.step("Найти тот же документ по идентификатору и проверить статус и ИНН"):
        result = documents.final_status(query_id, expected, *timing)
        assert result.get("Статус") == expected, result
        assert result.get("ИНН") == person.inn, result
