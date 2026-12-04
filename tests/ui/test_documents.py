import os
from dataclasses import replace
from datetime import date
from secrets import randbelow

import allure
import pytest

from inn.model import Person

pytestmark = pytest.mark.ui


def unique_person():
    # Случайный номер ДУЛ помогает отличить документ от записей предыдущих запусков.
    return replace(Person(), number=str(100000 + randbelow(900000)))


@allure.title("UI-1 · Реквизиты нового документа сохраняются")
def test_ui_1_create(documents, create_document):
    person = unique_person()
    document_id = create_document(person)
    with allure.step("Проверить статус и реквизиты сохранённого документа"):
        documents.wait_for_row(document_id, {
            "Статус": "Новый",
            "ИНН": person.inn,
            "Фамилия": person.surname,
            "Имя": person.first,
            "Отчество": person.middle,
            "Тип ДУЛ": "ПасРФ",
            "Серия ДУЛ": person.series,
            "Номер ДУЛ": person.number,
            "Наименование орг., выдавшей ДУЛ": person.issuer,
            "Код подразделения орг. выдавшей ДУЛ": person.dept,
            "Дата выдачи ДУЛ": date.fromisoformat(person.issued).strftime("%d.%m.%Y"),
        })


@allure.title("UI-2 · Форма сообщает о пропущенных полях")
def test_ui_2_required_fields(documents):
    form = documents.new()
    # Сохраняем пустую форму, чтобы проверить сообщения по обязательным полям.
    form.save()
    with allure.step("Проверить перечень обязательных полей и значение ИНН"):
        warning = form.validation_message()
        for field in ("Фамилия", "ИНН", "Номер ДУЛ", "Имя"):
            assert f'не заполнено поле "{field}"' in warning
        assert form.visible("#PERSON_INN").get_property("value") == ""


@allure.title("UI-3 · Фильтры журнала отбирают нужный документ")
def test_ui_3_filters(documents, create_document):
    person = unique_person()
    document_id = create_document(person)
    with allure.step("Проверить, что фильтр с другой фамилией исключает документ"):
        documents.filters.apply(number=person.number, surname="НЕЧАХЛОВ")
        documents.wait(lambda _: not documents.rows(), "Журнал должен быть пуст после фильтрации")
    # После исключения записи возвращаем исходные критерии и проверяем повторный поиск.
    with allure.step("Проверить, что точные критерии возвращают только созданный документ"):
        documents.filters.apply(number=person.number, surname=person.surname)
        documents.wait_for_row(document_id, {"Фамилия": person.surname})
        assert len(documents.rows()) == 1


@allure.title("UI-4 · Документ отправляется из контекстного меню")
def test_ui_4_send(documents, create_document, timing):
    person = unique_person()
    document_id = create_document(person)
    row, _ = documents.wait_for_row(document_id, {"Статус": "Новый"})
    documents.menu.send(row)
    with allure.step("Проверить переход в статус «Отправлен»"):
        documents.wait_for_row(document_id, {"Статус": "Отправлен"})
    # Привязываем ожидание к подписи итогового статуса на выбранном стенде.
    expected = os.getenv("UI_FINAL_STATUS", "Получен ответ")
    with allure.step("Дождаться итогового статуса и проверить его"):
        result = documents.final_status(document_id, expected, *timing)
        assert result.get("Статус") == expected, result
